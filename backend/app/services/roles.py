"""情景剧角色：每篇文稿能用哪些角色、按名字找角色、给片段选音色。

角色建在项目上（同一部剧各集共用）或文稿上（没归项目的文稿）。文稿能用的角色 = 所在项目的角色 + 自己的角色
+ 片段已经在用的角色（兜底：正常情况下换项目时 rehome_roles 已把角色挪到新位置并合并同名角色）。
"""

from __future__ import annotations

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.models import Project, Role, Segment, Voice


def available_roles(session: Session, project: Project) -> list[Role]:
    cond = [Role.project_id == project.id]
    if project.group_id:
        cond.append(Role.group_id == project.group_id)
    used = {s.role_id for s in project.segments if s.role_id}
    if used:
        cond.append(Role.id.in_(used))
    return list(session.scalars(select(Role).where(or_(*cond)).order_by(Role.id)).all())


def normalize_name(name: str) -> str:
    return " ".join(name.split())


def find_role(session: Session, project: Project, name: str) -> Role | None:
    key = normalize_name(name)
    return next((r for r in available_roles(session, project) if r.name == key), None)


def create_role(session: Session, project: Project, name: str, voice_id: int | None = None, shared: bool = True) -> Role:
    """在文稿的范围里新建角色：文稿在项目里且 shared 时建在项目上，否则建在文稿上。不提交。"""
    role = Role(
        name=normalize_name(name), voice_id=voice_id,
        group_id=project.group_id if shared and project.group_id else None,
        project_id=None if shared and project.group_id else project.id,
    )
    session.add(role)
    session.flush()
    return role


def resolve_role(session: Session, project: Project, name: str | None, created: list[Role] | None = None) -> int | None:
    """按名字找角色，没有就新建（不带音色，由用户在网页上选）。空名字 = 旁白。"""
    if not name or not normalize_name(name):
        return None
    role = find_role(session, project, name)
    if role is None:
        role = create_role(session, project, name)
        if created is not None:
            created.append(role)
    return role.id


def voice_for(session: Session, project: Project, segment: Segment) -> Voice | None:
    """片段用的音色：角色设了音色就用角色的，否则（旁白、角色还没选音色）用文稿音色。"""
    if segment.role_id:
        role = session.get(Role, segment.role_id)
        if role is not None and role.voice_id:
            return session.get(Voice, role.voice_id)
    return session.get(Voice, project.voice_id) if project.voice_id else None


def missing_voices(session: Session, project: Project, segments: list[Segment]) -> list[str]:
    """生成前检查：哪些说话人还没有音色（旁白 = 文稿没选音色）。

    角色没选音色不算有：否则会悄悄用旁白的声音念台词，听起来像串了角色。
    """
    out: list[str] = []
    for seg in segments:
        role = session.get(Role, seg.role_id) if seg.role_id else None
        if role is not None:
            if role.voice_id:
                continue
            label = f"角色「{role.name}」"
        elif project.voice_id:
            continue
        else:
            label = "旁白（文稿音色）" if project.kind == "drama" else "文稿"
        if label not in out:
            out.append(label)
    return out


def detach_role(session: Session, role: Role) -> None:
    """删除角色前把用到它的片段改为旁白（旧库加列时没有外键约束，不能指望 ON DELETE SET NULL）。"""
    session.execute(update(Segment).where(Segment.role_id == role.id).values(role_id=None))


def unshare_group_roles(session: Session, group_id: int) -> None:
    """删除项目前：项目上的角色复制到每篇在用它的文稿上，片段改指向副本，说话人和音色都不丢。"""
    for role in session.scalars(select(Role).where(Role.group_id == group_id)).all():
        project_ids = set(session.scalars(select(Segment.project_id).where(Segment.role_id == role.id)).all())
        for pid in project_ids:
            copy = Role(name=role.name, voice_id=role.voice_id, project_id=pid)
            session.add(copy)
            session.flush()
            session.execute(
                update(Segment).where(Segment.project_id == pid, Segment.role_id == role.id).values(role_id=copy.id)
            )
        session.delete(role)


def rehome_roles(session: Session, project: Project, group_id: int | None) -> None:
    """文稿换项目（移进、移出、换到别的项目）前，把它的角色挪到新位置，按名字合并同名角色。

    - 新位置已有同名角色：片段改指向它；它还没选音色时沿用原来的音色，已选的以它为准（同一部剧同一个角色一个声音）。
    - 没有同名的：文稿自己的角色直接挪过去；原项目共用的角色复制一份（原项目其他各集照常用原来的）。
    用不上的文稿自有角色也一起挪，挪完文稿里不会再出现两个同名角色。不提交。
    """
    if group_id == project.group_id:
        return
    target_cond = Role.group_id == group_id if group_id else Role.project_id == project.id
    targets = {r.name: r for r in session.scalars(select(Role).where(target_cond).order_by(Role.id)).all()}
    used = {s.role_id for s in project.segments if s.role_id}
    cond = [Role.project_id == project.id]
    if used:
        cond.append(Role.id.in_(used))
    for role in session.scalars(select(Role).where(or_(*cond)).order_by(Role.id)).all():
        if targets.get(role.name) is role:
            continue  # 已经在新位置（移出项目时文稿自己的角色）
        own = role.project_id == project.id
        target = targets.get(role.name)
        if target is None:
            if own and group_id:
                role.project_id, role.group_id = None, group_id
                targets[role.name] = role
                continue
            if own:  # 移出项目：自己的角色留在原处
                targets[role.name] = role
                continue
            target = Role(name=role.name, voice_id=role.voice_id,
                          group_id=group_id, project_id=None if group_id else project.id)
            session.add(target)
            session.flush()
            targets[role.name] = target
        elif target.voice_id is None and role.voice_id:
            target.voice_id = role.voice_id
        session.execute(
            update(Segment).where(Segment.project_id == project.id, Segment.role_id == role.id).values(role_id=target.id)
        )
        if own:
            session.delete(role)
    session.flush()
