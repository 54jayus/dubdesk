"""项目里共用的资源：项目专用读音、项目共用的角色（情景剧）。

读音：只在本项目的文稿里生效，同一个词整条替换全局词典的；新加的词条在预处理、编辑片段时生效，
也可以「用到已有片段」一次性重新标注。角色：建在项目上（Role.group_id），各篇共用。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.groups import get_group
from app.core.auth import require_auth
from app.core.db import get_session
from app.models import GroupPronunciation, Project, PronunciationEntry, Role, Segment, Voice
from app.schemas import (
    GroupDictApplyOut,
    GroupDictEntryIn,
    GroupDictEntryOut,
    GroupDictEntryPatch,
    RoleIn,
    RoleOut,
    RolePatch,
)
from app.services import roles as roles_service
from app.services.dictionary import check_entry, group_words, load_dictionary
from app.services.text.pipeline import finalize

router = APIRouter(tags=["groups"], dependencies=[Depends(require_auth)])

# 重新标注时保留的提醒：AI 写的提示、AI 锁定了系统没提示的读音（与 projects.update_segment 一致）
_KEEP_WARNINGS = ("AI 提示", "试听：")


# ---- 项目专用读音 ---------------------------------------------------------------
def _segments(session: Session, group_id: int) -> list[Segment]:
    return list(session.scalars(
        select(Segment).join(Project, Segment.project_id == Project.id).where(Project.group_id == group_id)
    ).all())


def _entry_out(e: GroupPronunciation, segs: list[Segment], globals_: dict[str, PronunciationEntry]) -> GroupDictEntryOut:
    out = GroupDictEntryOut.model_validate(e)
    g = globals_.get(e.word)
    if g is not None:
        out.global_entry = g.reading if g.kind == "reading" else g.pinyin
    out.segment_count = sum(1 for s in segs if e.word in s.source_text or e.word in s.text)
    return out


def _entries_out(session: Session, group_id: int, rows: list[GroupPronunciation]) -> list[GroupDictEntryOut]:
    segs = _segments(session, group_id)
    words = [r.word for r in rows]
    globals_ = {g.word: g for g in session.scalars(select(PronunciationEntry).where(PronunciationEntry.word.in_(words)))}
    return [_entry_out(r, segs, globals_) for r in rows]


def _get_entry(session: Session, group_id: int, entry_id: int) -> GroupPronunciation:
    e = session.get(GroupPronunciation, entry_id)
    if e is None or e.group_id != group_id:
        raise HTTPException(404, "词条不存在")
    return e


def _check(word: str, kind: str, pinyin: str, reading: str) -> tuple[str, str]:
    err, pinyin, reading = check_entry(word, kind, pinyin, reading)
    if err:
        raise HTTPException(400, err)
    return pinyin, reading


def _ensure_unique(session: Session, group_id: int, word: str, exclude: int | None = None) -> None:
    other = session.scalars(select(GroupPronunciation).where(
        GroupPronunciation.group_id == group_id, GroupPronunciation.word == word)).first()
    if other is not None and other.id != exclude:
        raise HTTPException(409, f"本项目已有词条：{word}")


@router.get("/groups/{group_id}/dictionary", response_model=list[GroupDictEntryOut])
def list_group_dictionary(group_id: int, session: Session = Depends(get_session)) -> list[GroupDictEntryOut]:
    get_group(session, group_id)
    rows = list(session.scalars(select(GroupPronunciation).where(GroupPronunciation.group_id == group_id)
                                .order_by(GroupPronunciation.word)).all())
    return _entries_out(session, group_id, rows)


@router.post("/groups/{group_id}/dictionary", response_model=GroupDictEntryOut, status_code=201)
def create_group_entry(group_id: int, body: GroupDictEntryIn, session: Session = Depends(get_session)) -> GroupDictEntryOut:
    get_group(session, group_id)
    word = body.word.strip()
    pinyin, reading = _check(word, body.kind, body.pinyin, body.reading)
    _ensure_unique(session, group_id, word)
    e = GroupPronunciation(group_id=group_id, word=word, kind=body.kind, pinyin=pinyin, reading=reading,
                           note=body.note.strip(), enabled=body.enabled)
    session.add(e)
    session.commit()
    session.refresh(e)
    return _entries_out(session, group_id, [e])[0]


@router.patch("/groups/{group_id}/dictionary/{entry_id}", response_model=GroupDictEntryOut)
def update_group_entry(
    group_id: int, entry_id: int, body: GroupDictEntryPatch, session: Session = Depends(get_session),
) -> GroupDictEntryOut:
    e = _get_entry(session, group_id, entry_id)
    data = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None}
    word = data.get("word", e.word).strip()
    if data.keys() & {"word", "kind", "pinyin", "reading"}:
        data["pinyin"], data["reading"] = _check(
            word, data.get("kind", e.kind), data.get("pinyin", e.pinyin), data.get("reading", e.reading))
        data["word"] = word
    if word != e.word:
        _ensure_unique(session, group_id, word, exclude=e.id)
    if "note" in data:
        data["note"] = data["note"].strip()
    for k, v in data.items():
        setattr(e, k, v)
    session.commit()
    session.refresh(e)
    return _entries_out(session, group_id, [e])[0]


@router.delete("/groups/{group_id}/dictionary/{entry_id}", status_code=204)
def delete_group_entry(group_id: int, entry_id: int, session: Session = Depends(get_session)) -> None:
    session.delete(_get_entry(session, group_id, entry_id))
    session.commit()


def apply_group_dictionary(session: Session, group_id: int) -> GroupDictApplyOut:
    """按原文重新规范化本项目里含项目词条的片段：朗读文本、读音标注按现在的词典（项目优先）重算，
    片段自己的读法替换和 AI、人工的提醒保留；这些词上原来的读音标注换成项目词条的。变了的片段会显示待重新生成。"""
    get_group(session, group_id)
    words = set(group_words(session, group_id, enabled_only=True))
    out = GroupDictApplyOut()
    if not words:
        return out
    dictionary = load_dictionary(session, group_id)
    changed: set[int] = set()
    for seg in _segments(session, group_id):
        if not any(w in seg.source_text or w in seg.text for w in words):
            continue
        out.checked += 1
        text, prons, warns = finalize(seg.source_text, dictionary, seg.project.subject, seg.readings)
        kept = [p for p in seg.pronunciations if p["word"] in text and p["word"] not in words]
        have = {p["word"] for p in kept}
        new_prons = kept + [p for p in prons if p["word"] not in have]
        if text == seg.text and new_prons == list(seg.pronunciations):
            continue
        seg.text = text
        seg.pronunciations = new_prons
        seg.warnings = [w for w in seg.warnings if w.startswith(_KEEP_WARNINGS)] + warns
        out.updated += 1
        changed.add(seg.project_id)
    session.commit()
    out.project_ids = sorted(changed)
    return out


@router.post("/groups/{group_id}/dictionary/apply", response_model=GroupDictApplyOut)
def apply_dictionary(group_id: int, session: Session = Depends(get_session)) -> GroupDictApplyOut:
    return apply_group_dictionary(session, group_id)


# ---- 项目共用的角色 -------------------------------------------------------------
def _group_roles(session: Session, group_id: int) -> list[RoleOut]:
    roles = session.scalars(select(Role).where(Role.group_id == group_id).order_by(Role.id)).all()
    counts = dict(session.execute(
        select(Segment.role_id, func.count()).join(Project, Segment.project_id == Project.id)
        .where(Project.group_id == group_id, Segment.role_id.is_not(None)).group_by(Segment.role_id)
    ).all())
    return [RoleOut(id=r.id, name=r.name, voice_id=r.voice_id, shared=True, segment_count=counts.get(r.id, 0))
            for r in roles]


def _get_role(session: Session, group_id: int, role_id: int) -> Role:
    r = session.get(Role, role_id)
    if r is None or r.group_id != group_id:
        raise HTTPException(404, "角色不存在")
    return r


def _check_voice(session: Session, voice_id: int | None) -> None:
    if voice_id is not None and session.get(Voice, voice_id) is None:
        raise HTTPException(400, "音色不存在")


def _name_free(session: Session, group_id: int, name: str, exclude: int | None = None) -> str:
    name = roles_service.normalize_name(name)
    if not name:
        raise HTTPException(400, "角色名不能为空")
    other = session.scalars(select(Role).where(Role.group_id == group_id, Role.name == name)).first()
    if other is not None and other.id != exclude:
        raise HTTPException(409, f"已有角色「{name}」")
    return name


@router.get("/groups/{group_id}/roles", response_model=list[RoleOut])
def list_group_roles(group_id: int, session: Session = Depends(get_session)) -> list[RoleOut]:
    """项目共用的角色，segment_count 是本项目各篇里由它说的段数。"""
    get_group(session, group_id)
    return _group_roles(session, group_id)


@router.post("/groups/{group_id}/roles", response_model=RoleOut, status_code=201)
def create_group_role(group_id: int, body: RoleIn, session: Session = Depends(get_session)) -> RoleOut:
    get_group(session, group_id)
    _check_voice(session, body.voice_id)
    role = Role(group_id=group_id, name=_name_free(session, group_id, body.name), voice_id=body.voice_id)
    session.add(role)
    session.commit()
    return next(r for r in _group_roles(session, group_id) if r.id == role.id)


@router.patch("/groups/{group_id}/roles/{role_id}", response_model=RoleOut)
def update_group_role(group_id: int, role_id: int, body: RolePatch, session: Session = Depends(get_session)) -> RoleOut:
    """改名、换音色：本项目各篇都跟着变（已生成的音频会显示待重新生成）。"""
    role = _get_role(session, group_id, role_id)
    data = body.model_dump(exclude_unset=True)
    if data.get("name") is not None:
        role.name = _name_free(session, group_id, data["name"], exclude=role.id)
    if "voice_id" in data:
        _check_voice(session, data["voice_id"])
        role.voice_id = data["voice_id"]
    session.commit()
    return next(r for r in _group_roles(session, group_id) if r.id == role.id)


@router.delete("/groups/{group_id}/roles/{role_id}", status_code=204)
def delete_group_role(group_id: int, role_id: int, session: Session = Depends(get_session)) -> None:
    """删除角色，本项目各篇里用到它的片段改为旁白。"""
    role = _get_role(session, group_id, role_id)
    roles_service.detach_role(session, role)
    session.delete(role)
    session.commit()
