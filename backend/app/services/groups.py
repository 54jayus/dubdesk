"""项目（文稿分组）里文稿的顺序。

顺序存在 Project.position：小的在前，相同时按创建先后（旧库里的文稿 position 都是 0，就按创建先后排）。
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Project, ProjectGroup
from app.schemas import DocNeighbors, DocRef

ORDER = (Project.position, Project.created_at, Project.id)


def ordered_ids(session: Session, group_id: int) -> list[tuple[int, str]]:
    """项目里的文稿（编号, 标题），按项目里的顺序。"""
    rows = session.execute(select(Project.id, Project.title).where(Project.group_id == group_id).order_by(*ORDER))
    return [(i, t) for i, t in rows]


def next_position(session: Session, group_id: int | None) -> int:
    """移进或新建到项目里的文稿排在最后。"""
    if group_id is None:
        return 0
    cur = session.scalar(select(func.max(Project.position)).where(Project.group_id == group_id))
    # 旧库里同一项目的文稿 position 都是 0：排在它们后面也要大于 0
    return (cur or 0) + 1


def neighbors(session: Session, project: Project) -> tuple[str | None, DocNeighbors | None]:
    """文稿所属项目的名字，以及它在项目里的位置。不在项目里时两者都为空。"""
    if project.group_id is None:
        return None, None
    g = session.get(ProjectGroup, project.group_id)
    docs = ordered_ids(session, project.group_id)
    i = next((n for n, (pid, _t) in enumerate(docs) if pid == project.id), 0)
    ref = lambda n: DocRef(id=docs[n][0], title=docs[n][1]) if 0 <= n < len(docs) else None  # noqa: E731
    return (g.name if g else None), DocNeighbors(index=i + 1, total=len(docs), prev=ref(i - 1), next=ref(i + 1))
