"""项目：把相关文稿归在一起（同一部剧的各集、同一门课的各讲）。

网页上叫「项目」；代码里 Project 已经指文稿，所以这里叫 ProjectGroup / group。只有一层，不嵌套。
"""

from __future__ import annotations

import re
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.auth import require_auth
from app.core.db import get_session
from app.models import Project, ProjectGroup
from app.schemas import GroupIn, GroupOut, GroupSuggestion, ProjectsMove
from app.services.roles import rehome_roles, unshare_group_roles

router = APIRouter(tags=["groups"], dependencies=[Depends(require_auth)])

# 标题里常见的分隔符：「金丝猴乐乐·试配·果果」「物理-第3讲」「剧名｜第 2 集」
_PREFIX_RE = re.compile(r"^\s*(.+?)\s*[·・\-—_｜|：:/]")


def get_group(session: Session, group_id: int) -> ProjectGroup:
    g = session.get(ProjectGroup, group_id)
    if g is None:
        raise HTTPException(404, "项目不存在")
    return g


def _counts(session: Session) -> dict[int, int]:
    rows = session.execute(
        select(Project.group_id, func.count()).where(Project.group_id.is_not(None)).group_by(Project.group_id)
    ).all()
    return {gid: n for gid, n in rows}


def _out(g: ProjectGroup, counts: dict[int, int]) -> GroupOut:
    out = GroupOut.model_validate(g)
    out.project_count = counts.get(g.id, 0)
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


@router.patch("/groups/{group_id}", response_model=GroupOut)
def rename_group(group_id: int, body: GroupIn, session: Session = Depends(get_session)) -> GroupOut:
    g = get_group(session, group_id)
    g.name = _unique_name(session, body.name, exclude=g.id)
    session.commit()
    session.refresh(g)
    return _out(g, _counts(session))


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
    for p in session.scalars(select(Project).where(Project.id.in_(ids))).all():
        rehome_roles(session, p, group_id)  # 角色跟着挪，和新项目里的同名角色合并
    session.execute(
        update(Project).where(Project.id.in_(ids)).values(group_id=group_id, updated_at=Project.updated_at)
    )
    session.commit()
    return len(ids)


@router.post("/projects/move", response_model=list[GroupOut])
def move(body: ProjectsMove, session: Session = Depends(get_session)) -> list[GroupOut]:
    """批量移动文稿到项目（group_id 为 null 移出项目）。返回移动后的项目列表（篇数已更新）。"""
    move_projects(session, body.project_ids, body.group_id)
    return list_groups(session)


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
