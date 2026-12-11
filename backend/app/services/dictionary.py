"""发音词典的数据库读写；数据库是唯一数据源，种子 JSON 只用于首次导入。"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import GroupPronunciation, PronunciationEntry
from app.services.text.pronunciation import (
    PronunciationDict,
    normalize_pinyin,
    validate_pinyin,
    validate_reading,
)

log = logging.getLogger(__name__)


def load_dictionary(session: Session, group_id: int | None = None) -> PronunciationDict:
    """全局词典；给了项目时再叠加项目专用读音：项目里有的词整条替换全局的（不管是拼音标注还是读法替换）。"""
    entries: dict[str, str] = {}
    readings: dict[str, str] = {}
    own = group_words(session, group_id, enabled_only=True)
    for w, (kind, pinyin, reading) in own.items():
        if kind == "reading":
            readings[w] = reading
        else:
            entries[w] = pinyin
    rows = session.scalars(
        select(PronunciationEntry)
        .where(PronunciationEntry.enabled.is_(True))
        .order_by(PronunciationEntry.priority.desc())
    ).all()
    for r in rows:
        if r.word in own:
            continue
        if r.kind == "reading":
            readings.setdefault(r.word, r.reading)
        else:
            entries.setdefault(r.word, r.pinyin)
    return PronunciationDict(entries, readings)


def group_words(session: Session, group_id: int | None, enabled_only: bool = False) -> dict[str, tuple[str, str, str]]:
    """项目专用读音 {词: (类型, 拼音, 读法)}。"""
    if group_id is None:
        return {}
    stmt = select(GroupPronunciation).where(GroupPronunciation.group_id == group_id)
    if enabled_only:
        stmt = stmt.where(GroupPronunciation.enabled.is_(True))
    return {r.word: (r.kind, r.pinyin, r.reading) for r in session.scalars(stmt).all()}


def check_entry(word: str, kind: str, pinyin: str, reading: str) -> tuple[str | None, str, str]:
    """按类型校验，返回 (错误, 规范化后的拼音, 读法)。"""
    if kind == "reading":
        return validate_reading(word, reading), "", reading.strip()
    if kind != "pinyin":
        return f"未知类型：{kind}", "", ""
    return validate_pinyin(word, pinyin), normalize_pinyin(pinyin), ""


def import_entries(session: Session, items: list[dict], overwrite: bool = False) -> tuple[int, list[str]]:
    """导入词条，返回 (导入数量, 错误列表)。"""
    errors: list[str] = []
    count = 0
    existing = {e.word: e for e in session.scalars(select(PronunciationEntry)).all()}
    for item in items:
        word = str(item.get("word", "")).strip()
        kind = str(item.get("kind") or "pinyin")
        err, pinyin, reading = check_entry(
            word, kind, str(item.get("pinyin") or ""), str(item.get("reading") or "")
        )
        if not word:
            err = "词语为空"
        if err:
            errors.append(f"{word or '?'}：{err}")
            continue
        entry = existing.get(word)
        if entry and not overwrite:
            continue
        if entry is None:
            entry = PronunciationEntry(word=word, pinyin="")
            session.add(entry)
            existing[word] = entry
        entry.kind = kind
        entry.pinyin = pinyin
        entry.reading = reading
        entry.category = str(item.get("category", "通用"))
        entry.note = str(item.get("note", ""))
        entry.enabled = bool(item.get("enabled", True))
        entry.priority = int(item.get("priority", 0))
        count += 1
    session.commit()
    return count, errors


def seed_if_empty(session: Session, seed_path: Path) -> None:
    if session.scalars(select(PronunciationEntry).limit(1)).first() is not None:
        return
    if not seed_path.exists():
        return
    items = json.loads(seed_path.read_text(encoding="utf-8"))
    count, errors = import_entries(session, items)
    log.info("导入发音词典种子 %d 条", count)
    for e in errors:
        log.warning("词典种子错误：%s", e)


def export_entries(session: Session) -> list[dict]:
    rows = session.scalars(select(PronunciationEntry).order_by(PronunciationEntry.word)).all()
    return [
        {"word": r.word, "kind": r.kind, "pinyin": r.pinyin, "reading": r.reading, "category": r.category, "note": r.note,
         "enabled": r.enabled, "priority": r.priority}
        for r in rows
    ]
