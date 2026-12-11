from __future__ import annotations

import re
import shutil
import tempfile
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.auth import require_auth
from app.core.config import get_settings
from app.core.db import get_session
from app.engines.registry import get_manager
from app.models import Job, Project, ProjectGroup, Role, Segment, SegmentAudio, Voice
from app.schemas import (
    ExportFormat,
    GenerateIn,
    JobOut,
    ProjectIn,
    ProjectListItem,
    ProjectOut,
    ProjectPatch,
    ProjectSection,
    ProjectSummary,
    QCSummary,
    RiskHint,
    RoleIn,
    RoleOut,
    RolePatch,
    SegmentAudioOut,
    SegmentDraft,
    SegmentOut,
    SegmentPatch,
    SegmentsReplace,
    SnapshotInfo,
    SourceCheck,
    emotion_error,
)
from app.services import export as export_service
from app.services import groups as groups_service
from app.services import roles as roles_service
from app.services.audio import ffmpeg, processing
from app.services.dictionary import load_dictionary
from app.services.generation.service import GenerationError, audio_stale, create_job
from app.services.qc.risk import risk_hints
from app.services.text.pipeline import finalize
from app.services.text.pronunciation import reading_error
from app.services.text.sections import group_sections, source_check
from app.services.text.speakers import parse_script
from app.workers.generation import get_worker

router = APIRouter(tags=["projects"], dependencies=[Depends(require_auth)])


# ---- 工具函数 -------------------------------------------------------------
def _get_project(session: Session, project_id: int) -> Project:
    p = session.get(Project, project_id)
    if p is None:
        raise HTTPException(404, "文稿不存在")
    return p


def _get_segment(session: Session, segment_id: int) -> Segment:
    s = session.get(Segment, segment_id)
    if s is None:
        raise HTTPException(404, "片段不存在")
    return s


def _qc_state(seg: Segment, audio: SegmentAudio | None) -> str | None:
    if audio is None:
        return None
    qc = audio.qc or {}
    status = qc.get("status", "unchecked")
    if status in ("fail", "minor"):  # minor 是单字多读、漏读或读错，同音字已被过滤，不放行
        return "confirmed" if seg.qc_ack else "review"
    if status == "unchecked":
        return "confirmed" if seg.qc_ack else "unchecked"
    return "retried" if qc.get("retried") else "pass"


def _segment_out(session: Session, seg: Segment) -> SegmentOut:
    out = SegmentOut.model_validate(seg)
    audio = session.get(SegmentAudio, seg.current_audio_id) if seg.current_audio_id else None
    if audio:
        out.current_audio = SegmentAudioOut.model_validate(audio)
    out.qc_state = _qc_state(seg, audio)
    out.audio_stale = audio_stale(session, get_settings(), seg, audio)
    out.hints = [RiskHint(**h) for h in risk_hints(seg.text, seg.pronunciations)]
    return out


def _summary(p: Project) -> ProjectSummary:
    s = ProjectSummary.model_validate(p)
    s.segment_count = len(p.segments)
    s.done_count = sum(1 for x in p.segments if x.current_audio_id)
    return s


# AI 锁定了系统没有提示的读音时写下的提醒，以此开头的片段算「需要试听」
UNHINTED_LOCK_PREFIX = "试听："


def needs_listening(seg: SegmentOut) -> bool:
    """与网页「需要试听」一致（frontend/src/api/client.ts needsListening）。"""
    return bool(seg.current_audio_id) and not seg.qc_ack and not seg.audio_stale and (
        seg.qc_state in ("review", "unchecked") or bool(seg.hints)
        or any(w.startswith(UNHINTED_LOCK_PREFIX) for w in seg.warnings)
        or any(w.startswith(UNHINTED_LOCK_PREFIX) for w in (seg.current_audio.warnings if seg.current_audio else [])))


def _list_item(session: Session, p: Project) -> ProjectListItem:
    item = ProjectListItem(**_summary(p).model_dump())
    for seg in p.segments:
        out = _segment_out(session, seg)
        item.stale_count += out.audio_stale
        item.listen_count += needs_listening(out)
        if out.current_audio:
            item.duration += out.current_audio.duration
    item.duration = round(item.duration, 3)
    return item


def mark_exported(session: Session, p: Project) -> None:
    """记下导出时间；不算对文稿的修改，updated_at 不变。"""
    session.execute(
        update(Project).where(Project.id == p.id).values(exported_at=datetime.now(UTC), updated_at=Project.updated_at)
    )
    session.commit()


def _project_out(session: Session, p: Project) -> ProjectOut:
    base = _summary(p).model_dump()
    segments = [_segment_out(session, s) for s in p.segments]
    qc = QCSummary(total=len(segments))
    for s in segments:
        key = {None: "pending", "pass": "passed"}.get(s.qc_state, s.qc_state)
        setattr(qc, key, getattr(qc, key) + 1)
    snapshots = [
        SnapshotInfo(created_at=x["created_at"], source=x["source"], segment_count=len(x["segments"]))
        for x in (p.segment_snapshots or [])
    ]
    sections = [
        ProjectSection(index=sec.index, label=sec.label, segment_ids=[p.segments[i].id for i in idxs])
        for sec, idxs in group_sections(p.original_text or "", [s.source_text for s in p.segments])
    ]
    checked = p.original_text or ""
    if p.kind == "drama":  # 「张三：」和（舞台说明）不朗读，不算没覆盖到的原文
        checked = "\n".join(line.text for line in parse_script(checked).lines)
    pages, coverage, inline = source_check(checked, tuple(s.source_text for s in p.segments))
    group_name, neighbors = groups_service.neighbors(session, p)
    return ProjectOut(
        **base, original_text=p.original_text, group_name=group_name, neighbors=neighbors, segments=segments, qc_summary=qc, snapshots=snapshots, sections=sections,
        roles=_roles_out(session, p),
        source_check=SourceCheck(pages=pages, coverage=coverage, inline_markers=list(inline)),
    )


def _roles_out(session: Session, p: Project) -> list[RoleOut]:
    counts: dict[int, int] = {}
    for s in p.segments:
        if s.role_id:
            counts[s.role_id] = counts.get(s.role_id, 0) + 1
    return [RoleOut(id=r.id, name=r.name, voice_id=r.voice_id, shared=r.group_id is not None,
                    segment_count=counts.get(r.id, 0)) for r in roles_service.available_roles(session, p)]


def _validate_refs(session: Session, voice_id: int | None, engine_id: str | None, group_id: int | None = None) -> None:
    if voice_id is not None and session.get(Voice, voice_id) is None:
        raise HTTPException(400, "音色不存在")
    if group_id is not None and session.get(ProjectGroup, group_id) is None:
        raise HTTPException(400, "项目不存在")
    if engine_id is not None and engine_id not in get_manager().ids():
        raise HTTPException(400, f"引擎未启用：{engine_id}")


def _draft_role(session: Session, p: Project, d: SegmentDraft, created: list[Role] | None) -> int | None:
    """片段的说话人：role_id 有效就用它（快照里的角色可能已删，删了就当旁白）；否则按 role_name 找或新建。"""
    if d.role_id is not None:
        return d.role_id if session.get(Role, d.role_id) is not None else None
    return roles_service.resolve_role(session, p, d.role_name, created)


def _make_segments(
    session: Session, p: Project, drafts: list[SegmentDraft], created: list[Role] | None = None,
) -> list[Segment]:
    """把草稿变成片段。按名字指定的说话人没有对应角色时新建（不带音色），新建的记进 created。"""
    return [
        Segment(
            idx=i, text=d.text, source_text=d.source_text or d.text, role_id=_draft_role(session, p, d, created),
            style=d.style, emotion=d.emotion,
            emo_mode=d.emo_mode, emo_weight=d.emo_weight, emo_vector=d.emo_vector, emo_text=d.emo_text.strip(),
            speed=d.speed, pause_after_ms=d.pause_after_ms,
            pronunciations=[p.model_dump() for p in d.pronunciations],
            readings=[r.model_dump() for r in d.readings], warnings=d.warnings,
        )
        for i, d in enumerate(drafts)
    ]


# ---- 文稿 -----------------------------------------------------------------
@router.get("/projects", response_model=list[ProjectListItem])
def list_projects(
    group_id: int | None = None, ungrouped: bool = False, session: Session = Depends(get_session),
) -> list[ProjectListItem]:
    """全部文稿（最近修改的在前）；group_id 只列这个项目的，ungrouped=true 只列未分组的。"""
    stmt = select(Project).order_by(Project.updated_at.desc())
    if group_id is not None:
        stmt = stmt.where(Project.group_id == group_id)
    elif ungrouped:
        stmt = stmt.where(Project.group_id.is_(None))
    return [_list_item(session, p) for p in session.scalars(stmt).all()]


@router.post("/projects", response_model=ProjectOut, status_code=201)
def create_project(body: ProjectIn, session: Session = Depends(get_session)) -> ProjectOut:
    _validate_refs(session, body.voice_id, body.engine_id, body.group_id)
    fields = {"kind": body.kind, "voice_id": body.voice_id, "engine_id": body.engine_id, "subject": body.subject}
    if body.group_id is not None:  # 没指定的项用项目的默认设置
        g = session.get(ProjectGroup, body.group_id)
        for k in fields:
            default = getattr(g, f"default_{k}", None)
            if k not in body.model_fields_set and default is not None:
                fields[k] = default
        if fields["engine_id"] is not None and fields["engine_id"] not in get_manager().ids():
            fields["engine_id"] = None  # 项目默认的引擎后来停用了：用系统默认引擎
    p = Project(
        title=body.title, original_text=body.original_text, mode=body.mode, group_id=body.group_id,
        position=groups_service.next_position(session, body.group_id), **fields,
    )
    session.add(p)
    session.flush()  # 按名字新建角色要用到文稿编号
    p.segments = _make_segments(session, p, body.segments)
    session.commit()
    session.refresh(p)
    return _project_out(session, p)


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: int, session: Session = Depends(get_session)) -> ProjectOut:
    return _project_out(session, _get_project(session, project_id))


@router.patch("/projects/{project_id}", response_model=ProjectOut)
def update_project(project_id: int, body: ProjectPatch, session: Session = Depends(get_session)) -> ProjectOut:
    p = _get_project(session, project_id)
    data = body.model_dump(exclude_unset=True)
    _validate_refs(session, data.get("voice_id"), data.get("engine_id"), data.get("group_id"))
    if "group_id" in data and data["group_id"] != p.group_id:
        roles_service.rehome_roles(session, p, data["group_id"])
        data["position"] = groups_service.next_position(session, data["group_id"])
    for k, v in data.items():
        setattr(p, k, v)
    session.commit()
    session.refresh(p)
    return _project_out(session, p)


# ---- 角色（情景剧） ---------------------------------------------------------
def _role_in_scope(session: Session, p: Project, role_id: int) -> Role:
    role = next((r for r in roles_service.available_roles(session, p) if r.id == role_id), None)
    if role is None:
        raise HTTPException(404, "角色不存在")
    return role


@router.get("/projects/{project_id}/roles", response_model=list[RoleOut])
def list_roles(project_id: int, session: Session = Depends(get_session)) -> list[RoleOut]:
    """文稿能用的角色：所在项目的角色（各篇共用）+ 文稿自己的角色。"""
    return _roles_out(session, _get_project(session, project_id))


@router.post("/projects/{project_id}/roles", response_model=RoleOut, status_code=201)
def create_role(project_id: int, body: RoleIn, session: Session = Depends(get_session)) -> RoleOut:
    p = _get_project(session, project_id)
    _validate_refs(session, body.voice_id, None)
    if roles_service.find_role(session, p, body.name):
        raise HTTPException(409, f"已有角色「{roles_service.normalize_name(body.name)}」")
    role = roles_service.create_role(session, p, body.name, body.voice_id, body.shared)
    session.commit()
    return next(r for r in _roles_out(session, p) if r.id == role.id)


@router.patch("/projects/{project_id}/roles/{role_id}", response_model=RoleOut)
def update_role(project_id: int, role_id: int, body: RolePatch, session: Session = Depends(get_session)) -> RoleOut:
    """改名、换音色。项目共用的角色改了，同项目各篇都跟着变（已生成的音频会显示待重新生成）。"""
    p = _get_project(session, project_id)
    role = _role_in_scope(session, p, role_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("name") is not None:
        name = roles_service.normalize_name(data["name"])
        other = roles_service.find_role(session, p, name)
        if other is not None and other.id != role.id:
            raise HTTPException(409, f"已有角色「{name}」")
        role.name = name
    if "voice_id" in data:
        _validate_refs(session, data["voice_id"], None)
        role.voice_id = data["voice_id"]
    session.commit()
    return next(r for r in _roles_out(session, p) if r.id == role.id)


@router.delete("/projects/{project_id}/roles/{role_id}", status_code=204)
def delete_role(project_id: int, role_id: int, session: Session = Depends(get_session)) -> None:
    """删除角色，用到它的片段改为旁白（项目共用的角色对同项目各篇都生效）。"""
    p = _get_project(session, project_id)
    role = _role_in_scope(session, p, role_id)
    roles_service.detach_role(session, role)
    session.delete(role)
    session.commit()


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: int, session: Session = Depends(get_session)) -> None:
    p = _get_project(session, project_id)
    _ensure_idle(session, p)
    session.delete(p)
    session.commit()
    shutil.rmtree(get_settings().storage_dir / "audio" / f"p{project_id}", ignore_errors=True)


MAX_SNAPSHOTS = 5
_SNAPSHOT_FIELDS = ("text", "source_text", "role_id", "style", "emotion", "emo_mode", "emo_weight", "emo_vector", "emo_text",
                    "speed", "pause_after_ms", "pronunciations", "readings", "warnings")


def _snapshot(p: Project, source: str) -> dict:
    return {
        "created_at": datetime.now(UTC).isoformat(),
        "source": source,
        "segments": [{f: getattr(seg, f) for f in _SNAPSHOT_FIELDS if getattr(seg, f) is not None} for seg in p.segments],
    }


def replace_project_segments(
    session: Session, p: Project, drafts: list[SegmentDraft], source: str, created: list[Role] | None = None,
) -> None:
    """整体替换片段。替换前把旧分段存为快照（可撤销）；旧片段的音频版本会被删除。

    source：谁做的替换（web / ai / restore），显示在撤销提示里。
    """
    _ensure_idle(session, p)
    if p.segments:
        p.segment_snapshots = [*(p.segment_snapshots or []), _snapshot(p, source)][-MAX_SNAPSHOTS:]
    p.segments.clear()
    session.flush()
    p.segments = _make_segments(session, p, drafts, created)
    p.updated_at = datetime.now(UTC)
    session.commit()
    shutil.rmtree(get_settings().storage_dir / "audio" / f"p{p.id}", ignore_errors=True)
    session.refresh(p)


@router.put("/projects/{project_id}/segments", response_model=ProjectOut)
def replace_segments(
    project_id: int, body: SegmentsReplace, session: Session = Depends(get_session)
) -> ProjectOut:
    """整体替换片段（例如重新预处理后）。旧分段存为快照，可用 restore 撤销；旧音频版本会被删除。"""
    p = _get_project(session, project_id)
    replace_project_segments(session, p, body.segments, "web")
    return _project_out(session, p)


@router.post("/projects/{project_id}/segments/restore", response_model=ProjectOut)
def restore_segments(project_id: int, session: Session = Depends(get_session)) -> ProjectOut:
    """撤销上一次整体替换：恢复最近一次快照（当前分段也会存为快照，可以再撤销回来）。"""
    p = _get_project(session, project_id)
    snapshots = list(p.segment_snapshots or [])
    if not snapshots:
        raise HTTPException(400, "没有可以恢复的分段")
    last = snapshots.pop()
    p.segment_snapshots = snapshots
    session.flush()
    replace_project_segments(session, p, [SegmentDraft(**seg) for seg in last["segments"]], "restore")
    return _project_out(session, p)


# ---- 片段 -----------------------------------------------------------------
_UNHINTED_WARNING_RE = re.compile(r"^试听：AI 锁定了系统没有提示的读音「([^」]+)」")


@router.patch("/segments/{segment_id}", response_model=SegmentOut)
def update_segment(segment_id: int, body: SegmentPatch, session: Session = Depends(get_session)) -> SegmentOut:
    seg = _get_segment(session, segment_id)
    data = body.model_dump(exclude_unset=True, exclude={"renormalize"})
    if "pronunciations" in data:
        data["pronunciations"] = [dict(p) for p in data["pronunciations"]]
    if "readings" in data:
        data["readings"] = [dict(r) for r in data["readings"]]
        source = body.text if body.text is not None else seg.source_text
        for r in data["readings"]:
            if err := reading_error(r["word"], r["reading"], source):
                raise HTTPException(400, err)
    if data.get("role_id") is not None and session.get(Role, data["role_id"]) is None:
        raise HTTPException(400, "角色不存在")
    for k in ("emo_mode", "emo_text"):
        if k in data and data[k] is None:
            del data[k]  # 这两项不能为空，null 视为不改
    if "emo_text" in data:
        data["emo_text"] = data["emo_text"].strip()
    mode = data.get("emo_mode", seg.emo_mode)
    if err := emotion_error(mode, data.get("emo_vector", seg.emo_vector)):
        raise HTTPException(400, err)
    for k, v in data.items():
        setattr(seg, k, v)
    if "pronunciations" in data and not body.renormalize:
        # 锁定去掉了，对应的「试听：AI 锁定了…「词」…」提醒也一起去掉，否则片段一直算待听
        words = {p["word"] for p in seg.pronunciations}
        seg.warnings = [w for w in seg.warnings if not ((m := _UNHINTED_WARNING_RE.match(w)) and m.group(1) not in words)]
    if body.renormalize and body.text is not None:
        seg.source_text = body.text
        text, prons, warns = finalize(body.text, load_dictionary(session, seg.project.group_id), seg.project.subject, seg.readings)
        seg.text = text
        if body.pronunciations is None:
            seg.pronunciations = prons
        seg.warnings = warns
    elif "readings" in data:
        # 只改读法：按原文重新规范化；保留 AI 和人工的提醒、仍在朗读文本里的读音标注
        text, prons, warns = finalize(seg.source_text, load_dictionary(session, seg.project.group_id), seg.project.subject, seg.readings)
        seg.text = text
        if body.pronunciations is None:
            kept = [p for p in seg.pronunciations if p["word"] in text]
            words = {p["word"] for p in kept}
            seg.pronunciations = kept + [p for p in prons if p["word"] not in words]
        seg.warnings = [w for w in seg.warnings if w.startswith(("AI 提示", UNHINTED_LOCK_PREFIX))] + warns
    session.commit()
    session.refresh(seg)
    return _segment_out(session, seg)


@router.get("/segments/{segment_id}/versions", response_model=list[SegmentAudioOut])
def list_versions(segment_id: int, session: Session = Depends(get_session)) -> list[SegmentAudio]:
    seg = _get_segment(session, segment_id)
    return list(reversed(seg.audios))


@router.post("/segments/{segment_id}/versions/{audio_id}/select", response_model=SegmentOut)
def select_version(segment_id: int, audio_id: int, session: Session = Depends(get_session)) -> SegmentOut:
    seg = _get_segment(session, segment_id)
    if not any(a.id == audio_id for a in seg.audios):
        raise HTTPException(404, "版本不存在")
    if seg.current_audio_id != audio_id:
        seg.qc_ack = False
    seg.current_audio_id = audio_id
    seg.status = "done"
    session.commit()
    session.refresh(seg)
    return _segment_out(session, seg)


# ---- 生成任务 -------------------------------------------------------------
def _active_jobs(session: Session, project: Project) -> list[Job]:
    return list(session.scalars(
        select(Job).where(Job.project_id == project.id, Job.status.in_(("queued", "running")))
    ).all())


def _ensure_idle(session: Session, project: Project) -> None:
    active = _active_jobs(session, project)
    if active:
        raise HTTPException(409, f"该文稿已有进行中的任务（#{active[0].id}），请等待完成或取消")


def _ensure_free(session: Session, project: Project, segment_ids: list[int] | None) -> None:
    """只拒绝和进行中任务重叠的片段：改完一段重新生成时，不必等别的段生成完。
    segment_ids 为 None 表示整篇，和任何进行中任务都重叠。"""
    wanted = None if segment_ids is None else set(segment_ids)
    for job in _active_jobs(session, project):
        busy = {i.segment_id for i in job.items if i.status in ("queued", "running")}
        if wanted is None or wanted & busy:
            raise HTTPException(409, f"有片段正在生成（任务 #{job.id}），请等它完成或取消")


def _submit(session: Session, project: Project, segment_ids: list[int] | None, force: bool) -> Job:
    _ensure_free(session, project, segment_ids)
    try:
        job = create_job(session, project, segment_ids, force)
    except GenerationError as e:
        raise HTTPException(400, str(e)) from e
    get_worker().submit(job.id)
    session.refresh(job)
    return job


@router.post("/projects/{project_id}/generate", response_model=JobOut, status_code=202)
def generate(project_id: int, body: GenerateIn, session: Session = Depends(get_session)) -> Job:
    return _submit(session, _get_project(session, project_id), body.segment_ids, body.force)


@router.post("/segments/{segment_id}/regenerate", response_model=JobOut, status_code=202)
def regenerate(segment_id: int, session: Session = Depends(get_session)) -> Job:
    seg = _get_segment(session, segment_id)
    return _submit(session, seg.project, [seg.id], force=True)


@router.get("/projects/{project_id}/jobs", response_model=list[JobOut])
def list_jobs(project_id: int, limit: int = Query(10, le=100), session: Session = Depends(get_session)) -> list[Job]:
    _get_project(session, project_id)
    return list(session.scalars(
        select(Job).where(Job.project_id == project_id).order_by(Job.id.desc()).limit(limit)
    ).all())


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: int, session: Session = Depends(get_session)) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "任务不存在")
    return job


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(job_id: int, session: Session = Depends(get_session)) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise HTTPException(404, "任务不存在")
    if job.status in ("queued", "running"):
        was_queued = job.status == "queued"
        job.status = "cancelled"
        if was_queued:
            for item in job.items:
                if item.status == "queued":
                    item.status = "cancelled"
                    seg = session.get(Segment, item.segment_id)
                    if seg and seg.status == "queued":
                        seg.status = "done" if seg.current_audio_id else "pending"
        session.commit()
        session.refresh(job)
    return job


# ---- 导出 -----------------------------------------------------------------
def _export_parts(session: Session, p: Project) -> list[export_service.Part]:
    settings = get_settings()
    parts: list[export_service.Part] = []
    missing = []
    for seg in p.segments:
        audio = session.get(SegmentAudio, seg.current_audio_id) if seg.current_audio_id else None
        if audio is None:
            missing.append(seg.idx + 1)
            continue
        part = export_service.Part(seg, settings.storage_dir / audio.processed_path, _qc_state(seg, audio),
                                   qc_detail=export_service.qc_detail(seg, audio),
                                   times=export_service.word_times(audio))
        if seg.role_id and (role := session.get(Role, seg.role_id)):
            voice = session.get(Voice, role.voice_id) if role.voice_id else None
            part.speaker = role.name
            part.speaker_voice = {"id": voice.id, "name": voice.name} if voice else None
        parts.append(part)
    if missing:
        raise HTTPException(400, f"以下片段尚未生成：{', '.join(map(str, missing[:20]))}")
    if not parts:
        raise HTTPException(400, "文稿没有片段")
    return parts


@router.get("/projects/{project_id}/timeline")
def project_timeline(project_id: int, session: Session = Depends(get_session)) -> dict[str, Any]:
    """交付包里的 manifest.json（不写音频文件，只计算时间）。格式见 docs/export-format.md。"""
    p = _get_project(session, project_id)
    voice = session.get(Voice, p.voice_id) if p.voice_id else None
    return export_service.build_manifest(p, _export_parts(session, p), voice.name if voice else None, None)


@router.post("/projects/{project_id}/export")
def export_project(
    project_id: int,
    background: BackgroundTasks,
    format: ExportFormat = Query("wav"),  # noqa: A002
    session: Session = Depends(get_session),
) -> FileResponse:
    settings = get_settings()
    p = _get_project(session, project_id)
    export_parts = _export_parts(session, p)
    parts = [(x.path, x.segment.pause_after_ms, x.segment) for x in export_parts]

    workdir = Path(tempfile.mkdtemp(dir=settings.storage_dir / "tmp"))
    background.add_task(shutil.rmtree, workdir, True)
    safe_title = "".join(c for c in p.title if c not in '\\/:*?"<>|').strip() or f"project{p.id}"

    if format == "package":
        voice = session.get(Voice, p.voice_id) if p.voice_id else None
        zpath = export_service.write_package(p, export_parts, voice.name if voice else None, workdir, safe_title)
        mark_exported(session, p)
        return FileResponse(zpath, media_type="application/zip", filename=zpath.name)

    if format == "zip":
        buf = workdir / f"{safe_title}.zip"
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for path, _pause, seg in parts:
                zf.write(path, f"{seg.idx + 1:03d}.wav")
            zf.writestr("segments.txt", "\n".join(f"{s.idx + 1:03d}\t{s.source_text}" for _, _, s in parts))
        return FileResponse(buf, media_type="application/zip", filename=buf.name)

    wav = workdir / f"{safe_title}.wav"
    processing.concat([(path, pause) for path, pause, _ in parts], wav)
    mark_exported(session, p)
    if format == "mp3":
        mp3 = workdir / f"{safe_title}.mp3"
        try:
            ffmpeg.to_mp3(wav, mp3)
        except ffmpeg.FFmpegError as e:
            raise HTTPException(500, f"MP3 转换失败：{e}") from e
        return FileResponse(mp3, media_type="audio/mpeg", filename=mp3.name)
    return FileResponse(wav, media_type="audio/wav", filename=wav.name)


