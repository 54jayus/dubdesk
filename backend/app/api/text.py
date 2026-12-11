from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.auth import require_auth
from app.core.config import get_settings
from app.core.db import get_session
from app.schemas import NormalizeIn, NormalizeOut, PreprocessIn, PreprocessOut, SegmentDraft
from app.services.dictionary import load_dictionary
from app.services.text.pipeline import finalize, preprocess

router = APIRouter(prefix="/text", tags=["text"], dependencies=[Depends(require_auth)])


@router.post("/preprocess", response_model=PreprocessOut)
async def preprocess_text(body: PreprocessIn, session: Session = Depends(get_session)) -> PreprocessOut:
    dictionary = load_dictionary(session, body.group_id)
    try:
        # LLM 调用是网络 IO，放到线程池，不阻塞事件循环，也不占用 GPU 队列
        result = await run_in_threadpool(
            preprocess, body.text, body.mode, body.use_llm, get_settings(), dictionary,
            subject=body.subject, kind=body.kind,
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    return PreprocessOut(
        segments=[SegmentDraft(**asdict(s)) for s in result.segments],
        used_llm=result.used_llm,
        warnings=result.warnings,
    )


@router.post("/normalize", response_model=NormalizeOut)
def normalize_text(body: NormalizeIn, session: Session = Depends(get_session)) -> NormalizeOut:
    """单段规范化 + 词典标注，用于编辑片段后预览朗读文本。"""
    text, prons, warns = finalize(body.text, load_dictionary(session, body.group_id), body.subject)
    return NormalizeOut(text=text, pronunciations=prons, warnings=warns)
