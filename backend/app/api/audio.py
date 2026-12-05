from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.auth import require_auth
from app.core.config import get_settings
from app.core.db import get_session
from app.models import SegmentAudio, VoiceReference

router = APIRouter(tags=["audio"], dependencies=[Depends(require_auth)])


@router.get("/audio/{audio_id}", response_class=FileResponse)
def get_audio(audio_id: int, raw: bool = Query(False), session: Session = Depends(get_session)):
    audio = session.get(SegmentAudio, audio_id)
    if audio is None:
        raise HTTPException(404, "音频不存在")
    path = get_settings().storage_dir / (audio.raw_path if raw else audio.processed_path)
    if not path.exists():
        raise HTTPException(404, "音频文件已丢失")
    return FileResponse(path, media_type="audio/wav", filename=f"segment{audio.segment_id}_v{audio.id}.wav")


@router.get("/voices/{voice_id}/references/{ref_id}/audio", response_class=FileResponse)
def get_reference_audio(voice_id: int, ref_id: int, session: Session = Depends(get_session)):
    ref = session.get(VoiceReference, ref_id)
    if ref is None or ref.voice_id != voice_id:
        raise HTTPException(404, "参考片段不存在")
    path = get_settings().storage_dir / ref.audio_path
    if not path.exists():
        raise HTTPException(404, "音频文件已丢失")
    return FileResponse(path, media_type="audio/wav")
