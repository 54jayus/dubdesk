from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.auth import require_auth
from app.core.db import get_session
from app.models import PronunciationEntry
from app.schemas import DictEntryIn, DictEntryOut, DictEntryPatch, DictImportIn, DictImportOut
from app.services.dictionary import check_entry, export_entries, import_entries

router = APIRouter(prefix="/dictionary", tags=["dictionary"], dependencies=[Depends(require_auth)])


def _check(word: str, kind: str, pinyin: str, reading: str) -> tuple[str, str]:
    err, pinyin, reading = check_entry(word, kind, pinyin, reading)
    if err:
        raise HTTPException(400, err)
    return pinyin, reading


@router.get("", response_model=list[DictEntryOut])
def list_entries(q: str = Query("", max_length=50), session: Session = Depends(get_session)):
    stmt = select(PronunciationEntry).order_by(PronunciationEntry.category, PronunciationEntry.word)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(
            PronunciationEntry.word.like(like),
            PronunciationEntry.reading.like(like),
            PronunciationEntry.note.like(like),
        ))
    return list(session.scalars(stmt).all())


@router.post("", response_model=DictEntryOut, status_code=201)
def create_entry(body: DictEntryIn, session: Session = Depends(get_session)):
    pinyin, reading = _check(body.word, body.kind, body.pinyin, body.reading)
    if session.scalars(select(PronunciationEntry).where(PronunciationEntry.word == body.word)).first():
        raise HTTPException(409, f"词条已存在：{body.word}")
    entry = PronunciationEntry(**{**body.model_dump(), "pinyin": pinyin, "reading": reading})
    session.add(entry)
    session.commit()
    session.refresh(entry)
    return entry


@router.patch("/{entry_id}", response_model=DictEntryOut)
def update_entry(entry_id: int, body: DictEntryPatch, session: Session = Depends(get_session)):
    entry = session.get(PronunciationEntry, entry_id)
    if entry is None:
        raise HTTPException(404, "词条不存在")
    data = body.model_dump(exclude_unset=True)
    word = data.get("word", entry.word)
    if data.keys() & {"word", "kind", "pinyin", "reading"}:
        data["pinyin"], data["reading"] = _check(
            word, data.get("kind", entry.kind), data.get("pinyin", entry.pinyin), data.get("reading", entry.reading)
        )
    if word != entry.word and session.scalars(
        select(PronunciationEntry).where(PronunciationEntry.word == word)
    ).first():
        raise HTTPException(409, f"词条已存在：{word}")
    for k, v in data.items():
        setattr(entry, k, v)
    session.commit()
    session.refresh(entry)
    return entry


@router.delete("/{entry_id}", status_code=204)
def delete_entry(entry_id: int, session: Session = Depends(get_session)) -> None:
    entry = session.get(PronunciationEntry, entry_id)
    if entry is None:
        raise HTTPException(404, "词条不存在")
    session.delete(entry)
    session.commit()


@router.post("/import", response_model=DictImportOut)
def import_dict(body: DictImportIn, session: Session = Depends(get_session)) -> DictImportOut:
    count, errors = import_entries(session, [e.model_dump() for e in body.entries], body.overwrite)
    return DictImportOut(imported=count, errors=errors)


@router.get("/export", response_model=list[DictEntryIn])
def export_dict(session: Session = Depends(get_session)) -> list[dict]:
    return export_entries(session)
