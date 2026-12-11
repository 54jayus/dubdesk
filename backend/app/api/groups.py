"""项目：把相关文稿归在一起（同一部剧的各集、同一门课的各讲）。

网页上叫「项目」；代码里 Project 已经指文稿，所以这里叫 ProjectGroup / group。只有一层，不嵌套。
"""

from __future__ import annotations

import re
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.auth import require_auth
from app.core.config import get_settings
from app.core.db import get_session
from app.engines.registry import get_manager
from app.models import Job, Project, ProjectGroup, Segment, SegmentAudio, Voice
from app.schemas import (
    GroupDetail,
    GroupGenerateOut,
    GroupIn,
    GroupOrder,
    GroupOut,
    GroupPatch,
    GroupSkip,
    GroupSuggestion,
    JobOut,
    ProjectsMove,
)
from app.services import export as export_service
from app.services import groups as groups_service
from app.services.roles import rehome_roles, unshare_group_roles

router = APIRouter(tags=["groups"], dependencies=[Depends(require_auth)])

# 标题里常见的分隔符：「金丝猴乐乐·试配·果果」「物理-第3讲」「剧名｜第 2 集」
_PREFIX_RE = re.compile(r"^\s*(.+?)\s*[·・\-—_｜|：:/]")


def get_group(session: Session, group_id: int) -> ProjectGroup:
    g = session.get(ProjectGroup, group_id)
    if g is None:
        raise HTTPException(404, "项目不存在")
    return g


def _counts(session: Session) -> dict[int, dict]:
    """每个项目的汇总：篇数、最近修改、片段数、已生成数、已生成部分的总时长。"""
    stats: dict[int, dict] = defaultdict(lambda: {"project_count": 0, "segment_count": 0, "done_count": 0,
                                                  "duration": 0.0, "updated_at": None})
    for gid, n, latest in session.execute(
        select(Project.group_id, func.count(), func.max(Project.updated_at))
        .where(Project.group_id.is_not(None)).group_by(Project.group_id)
    ):
        stats[gid].update(project_count=n, updated_at=latest)
    for gid, total, done, dur in session.execute(
        select(Project.group_id, func.count(Segment.id), func.count(Segment.current_audio_id),
               func.coalesce(func.sum(SegmentAudio.duration), 0.0))
        .join(Segment, Segment.project_id == Project.id)
        .outerjoin(SegmentAudio, SegmentAudio.id == Segment.current_audio_id)
        .where(Project.group_id.is_not(None)).group_by(Project.group_id)
    ):
        stats[gid].update(segment_count=total, done_count=done, duration=round(float(dur), 3))
    return dict(stats)


def _out(g: ProjectGroup, counts: dict[int, dict]) -> GroupOut:
    out = GroupOut.model_validate(g)
    for k, v in counts.get(g.id, {}).items():
        setattr(out, k, v)
    return out


def _unique_name(session: Session, name: str, exclude: int | None = None) -> str:
    name = name.strip()
    if not name:
        raise HTTPException(400, "项目名不能为空")
    other = session.scalars(select(ProjectGroup).where(ProjectGroup.name == name)).first()
    if other is not None and other.id != exclude:
        raise HTTPException(409, f"已有同名项目「{name}」")
    return name


@router.get("/groups", response_model=list[GroupOut])
def list_groups(session: Session = Depends(get_session)) -> list[GroupOut]:
    counts = _counts(session)
    return [_out(g, counts) for g in session.scalars(select(ProjectGroup).order_by(ProjectGroup.name)).all()]


def create_group_named(session: Session, name: str) -> ProjectGroup:
    g = ProjectGroup(name=_unique_name(session, name))
    session.add(g)
    session.commit()
    session.refresh(g)
    return g


@router.post("/groups", response_model=GroupOut, status_code=201)
def create_group(body: GroupIn, session: Session = Depends(get_session)) -> GroupOut:
    return _out(create_group_named(session, body.name), {})


def title_prefix(title: str) -> str | None:
    m = _PREFIX_RE.match(title)
    return m.group(1).strip() if m and m.group(1).strip() else None


@router.get("/groups/suggestions", response_model=list[GroupSuggestion])
def suggestions(session: Session = Depends(get_session)) -> list[GroupSuggestion]:
    """按标题前缀给未分组的文稿建议项目：同一前缀至少 2 篇才建议；已有同名项目时建议直接归进去。"""
    by_prefix: dict[str, list[Project]] = defaultdict(list)
    for p in session.scalars(select(Project).where(Project.group_id.is_(None)).order_by(Project.title)).all():
        if prefix := title_prefix(p.title):
            by_prefix[prefix].append(p)
    existing = {g.name: g.id for g in session.scalars(select(ProjectGroup)).all()}
    out = [
        GroupSuggestion(name=name, group_id=existing.get(name), project_ids=[p.id for p in ps], titles=[p.title for p in ps])
        for name, ps in by_prefix.items()
        if len(ps) >= 2 or name in existing
    ]
    return sorted(out, key=lambda s: (-len(s.project_ids), s.name))


@router.get("/groups/{group_id}", response_model=GroupDetail)
def get_group_detail(group_id: int, session: Session = Depends(get_session)) -> GroupDetail:
    """项目工作台：项目信息、按项目里的顺序排的文稿（带进度）、汇总。"""
    from app.api.projects import _list_item  # 文稿 API 不依赖本模块，这里延迟导入避免循环

    g = get_group(session, group_id)
    out = GroupDetail(**_out(g, _counts(session)).model_dump())
    docs = session.scalars(select(Project).where(Project.group_id == g.id).order_by(*groups_service.ORDER)).all()
    out.projects = [_list_item(session, p) for p in docs]
    out.stale_count = sum(p.stale_count for p in out.projects)
    out.listen_count = sum(p.listen_count for p in out.projects)
    out.busy_project_ids = sorted(session.scalars(
        select(Job.project_id).where(Job.project_id.in_([p.id for p in docs]), Job.status.in_(("queued", "running")))
    ).unique().all())
    return out


def _ordered_docs(session: Session, group_id: int) -> list[Project]:
    return list(session.scalars(select(Project).where(Project.group_id == group_id).order_by(*groups_service.ORDER)).all())


@router.post("/groups/{group_id}/generate", response_model=GroupGenerateOut, status_code=202)
def generate_group(group_id: int, session: Session = Depends(get_session)) -> GroupGenerateOut:
    """项目一键生成：按项目里的顺序，每篇只生成还没生成和改过待重新生成的片段，各建一个任务排队。
    没法生成的文稿跳过并说明原因，不影响其他篇。"""
    from app.api.projects import _segment_out, _submit  # 延迟导入避免循环

    get_group(session, group_id)
    out = GroupGenerateOut()
    for p in _ordered_docs(session, group_id):
        if not p.segments:
            out.skipped.append(GroupSkip(project_id=p.id, title=p.title, reason="还没分段"))
            continue
        todo = [s.id for s in p.segments if not s.current_audio_id or _segment_out(session, s).audio_stale]
        if not todo:
            out.up_to_date += 1
            continue
        try:
            out.jobs.append(JobOut.model_validate(_submit(session, p, todo, False)))
        except HTTPException as e:
            session.rollback()
            out.skipped.append(GroupSkip(project_id=p.id, title=p.title, reason=str(e.detail)))
    return out


@router.patch("/groups/{group_id}", response_model=GroupOut)
def update_group(group_id: int, body: GroupPatch, session: Session = Depends(get_session)) -> GroupOut:
    """改项目名、简介、默认设置；只改传了的项。"""
    g = get_group(session, group_id)
    data = body.model_dump(exclude_unset=True)
    if "name" in data:
        if data["name"] is None:
            raise HTTPException(400, "项目名不能为空")
        data["name"] = _unique_name(session, data["name"], exclude=g.id)
    if data.get("default_voice_id") is not None and session.get(Voice, data["default_voice_id"]) is None:
        raise HTTPException(400, "音色不存在")
    if data.get("default_engine_id") is not None and data["default_engine_id"] not in get_manager().ids():
        raise HTTPException(400, f"引擎未启用：{data['default_engine_id']}")
    if "description" in data:
        data["description"] = (data["description"] or "").strip()
    for k, v in data.items():
        setattr(g, k, v)
    session.commit()
    session.refresh(g)
    return _out(g, _counts(session))


def group_export_docs(session: Session, group_id: int) -> tuple[ProjectGroup, list[export_service.GroupDoc]]:
    """项目交付包要打包的文稿（按项目里的顺序）。有没生成完的文稿时拒绝并列出是哪几篇。"""
    from app.api.projects import _export_parts  # 延迟导入避免循环

    g = get_group(session, group_id)
    docs = _ordered_docs(session, group_id)
    if not docs:
        raise HTTPException(400, "项目里还没有文稿")
    unfinished = [p.title for p in docs if not p.segments or any(not s.current_audio_id for s in p.segments)]
    if unfinished:
        shown = "、".join(f"「{t}」" for t in unfinished[:10]) + (f" 等 {len(unfinished)} 篇" if len(unfinished) > 10 else "")
        raise HTTPException(400, f"以下文稿还没全部生成：{shown}")
    out = []
    for p in docs:
        voice = session.get(Voice, p.voice_id) if p.voice_id else None
        out.append(export_service.GroupDoc(p, _export_parts(session, p), voice.name if voice else None))
    return g, out


def group_package_name(g: ProjectGroup) -> str:
    return f"{export_service.safe_name(g.name, f'group{g.id}')}_项目交付包"


@router.post("/groups/{group_id}/export")
def export_group(
    group_id: int,
    background: BackgroundTasks,
    gap_ms: int = Query(1000, ge=0, le=10000, description="整片音频里篇与篇之间的空白（毫秒）"),
    session: Session = Depends(get_session),
) -> FileResponse:
    """项目交付包：按项目里的顺序，每篇一个交付包目录，外加整片音频、整片字幕和 project.json。
    须每篇都已全部生成；有没生成完的文稿时拒绝并列出是哪几篇。"""
    from app.api.projects import mark_exported  # 延迟导入避免循环

    g, docs = group_export_docs(session, group_id)
    workdir = Path(tempfile.mkdtemp(dir=get_settings().storage_dir / "tmp"))
    background.add_task(shutil.rmtree, workdir, True)
    zpath = export_service.write_group_package(g, docs, workdir, group_package_name(g), gap_ms)
    for d in docs:
        mark_exported(session, d.project)
    return FileResponse(zpath, media_type="application/zip", filename=zpath.name)


@router.put("/groups/{group_id}/order", response_model=GroupDetail)
def reorder(group_id: int, body: GroupOrder, session: Session = Depends(get_session)) -> GroupDetail:
    """调整项目里文稿的顺序。只是整理，不算修改文稿：updated_at 不变。"""
    get_group(session, group_id)
    have = {pid for pid, _t in groups_service.ordered_ids(session, group_id)}
    if len(body.project_ids) != len(set(body.project_ids)) or set(body.project_ids) != have:
        raise HTTPException(409, "文稿列表已变化，请刷新后再调整顺序")
    for n, pid in enumerate(body.project_ids, 1):
        session.execute(update(Project).where(Project.id == pid).values(position=n, updated_at=Project.updated_at))
    session.commit()
    return get_group_detail(group_id, session)


@router.delete("/groups/{group_id}", status_code=204)
def delete_group(group_id: int, session: Session = Depends(get_session)) -> None:
    """删除项目，里面的文稿保留，变为未分组。"""
    g = get_group(session, group_id)
    unshare_group_roles(session, g.id)  # 项目上的角色复制到各篇文稿上，说话人和音色不丢
    move_projects(session, [p.id for p in session.scalars(select(Project).where(Project.group_id == g.id))], None)
    session.delete(g)
    session.commit()


def move_projects(session: Session, project_ids: list[int], group_id: int | None) -> int:
    """把文稿移进项目（group_id 为空则移出）。只是整理，不算修改文稿：updated_at 不变，列表顺序也不变。"""
    if group_id is not None:
        get_group(session, group_id)
    ids = set(project_ids)
    found = set(session.scalars(select(Project.id).where(Project.id.in_(ids))).all())
    if missing := sorted(ids - found):
        raise HTTPException(404, f"文稿不存在：{', '.join(map(str, missing[:20]))}")
    pos = groups_service.next_position(session, group_id)
    for p in session.scalars(select(Project).where(Project.id.in_(ids)).order_by(*groups_service.ORDER)).all():
        if p.group_id == group_id:
            continue  # 已经在这个项目里：位置不变
        rehome_roles(session, p, group_id)  # 角色跟着挪，和新项目里的同名角色合并
        # 移进来的排在最后，保持它们原来的先后
        session.execute(update(Project).where(Project.id == p.id).values(
            group_id=group_id, position=pos if group_id is not None else 0, updated_at=Project.updated_at))
        pos += 1
    session.commit()
    return len(ids)


@router.post("/projects/move", response_model=list[GroupOut])
def move(body: ProjectsMove, session: Session = Depends(get_session)) -> list[GroupOut]:
    """批量移动文稿到项目（group_id 为 null 移出项目）。返回移动后的项目列表（篇数已更新）。"""
    move_projects(session, body.project_ids, body.group_id)
    return list_groups(session)
