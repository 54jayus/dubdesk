from __future__ import annotations

import shutil
import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import require_auth
from app.core.config import get_settings
from app.core.db import get_session
from app.models import Voice, VoiceReference
from app.schemas import Style, VoiceIn, VoiceOut, VoicePatch, VoiceReferenceOut, VoiceReferencePatch
from app.services.audio import ffmpeg, processing

router = APIRouter(prefix="/voices", tags=["voices"], dependencies=[Depends(require_auth)])

ALLOWED_EXT = {".wav", ".mp3", ".flac", ".m4a", ".ogg"}


def _get_voice(session: Session, voice_id: int) -> Voice:
    voice = session.get(Voice, voice_id)
    if voice is None:
        raise HTTPException(404, "音色不存在")
    return voice


@router.get("", response_model=list[VoiceOut])
def list_voices(session: Session = Depends(get_session)) -> list[Voice]:
    return list(session.scalars(select(Voice).order_by(Voice.id)).all())


@router.post("", response_model=VoiceOut, status_code=201)
def create_voice(body: VoiceIn, session: Session = Depends(get_session)) -> Voice:
    voice = Voice(**body.model_dump())
    session.add(voice)
    session.commit()
    session.refresh(voice)
    return voice


@router.get("/{voice_id}", response_model=VoiceOut)
def get_voice(voice_id: int, session: Session = Depends(get_session)) -> Voice:
    return _get_voice(session, voice_id)


@router.patch("/{voice_id}", response_model=VoiceOut)
def update_voice(voice_id: int, body: VoicePatch, session: Session = Depends(get_session)) -> Voice:
    voice = _get_voice(session, voice_id)
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(voice, k, v)
    session.commit()
    session.refresh(voice)
    return voice


@router.delete("/{voice_id}", status_code=204)
def delete_voice(voice_id: int, session: Session = Depends(get_session)) -> None:
    voice = _get_voice(session, voice_id)
    settings = get_settings()
    session.delete(voice)
    session.commit()
    shutil.rmtree(settings.storage_dir / "voices" / f"v{voice_id}", ignore_errors=True)


@router.post("/{voice_id}/references", response_model=VoiceReferenceOut, status_code=201)
def upload_reference(
    voice_id: int,
    file: UploadFile = File(...),
    transcript: str = Form(""),
    style: Style = Form("explanation"),
    is_default: bool = Form(False),
    session: Session = Depends(get_session),
) -> VoiceReference:
    settings = get_settings()
    voice = _get_voice(session, voice_id)
    ext = check_ext(file.filename or "")
    limit = settings.max_upload_mb * 1024 * 1024
    with tempfile.TemporaryDirectory(dir=_tmp_dir()) as td:
        src = Path(td) / f"upload{ext}"
        size = 0
        with src.open("wb") as f:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, f"文件超过 {settings.max_upload_mb} MB")
                f.write(chunk)
        return save_reference(session, voice, src, transcript, style, is_default)


def _tmp_dir() -> Path:
    d = get_settings().storage_dir / "tmp"
    d.mkdir(parents=True, exist_ok=True)
    return d


def check_ext(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXT:
        raise HTTPException(400, f"不支持的音频格式 {ext or '(无扩展名)'}，支持：{' '.join(sorted(ALLOWED_EXT))}")
    return ext


def save_reference(
    session: Session, voice: Voice, src: Path, transcript: str = "", style: str = "explanation",
    is_default: bool = False,
) -> VoiceReference:
    """把一个音频文件转成 wav 存为参考录音，检查时长、削波、静音等并给出提醒。网页上传和 MCP 共用。"""
    settings = get_settings()
    rel = Path("voices") / f"v{voice.id}" / f"{uuid.uuid4().hex[:12]}.wav"
    dst = settings.storage_dir / rel
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        ffmpeg.to_wav(src, dst)
    except ffmpeg.FFmpegError as e:
        raise HTTPException(400, f"无法解析音频：{e}") from e

    audio, sr = processing.read_mono(dst)
    info = processing.analyze(audio, sr)
    warnings: list[str] = []
    if info.duration < 3:
        dst.unlink(missing_ok=True)
        raise HTTPException(400, f"参考音频太短（{info.duration:.1f} 秒），至少 3 秒，建议 8–15 秒")
    if info.duration > 30:
        warnings.append(f"参考音频较长（{info.duration:.0f} 秒），建议截取 8–15 秒的干净片段")
    elif not 8 <= info.duration <= 15:
        warnings.append(f"时长 {info.duration:.1f} 秒，建议 8–15 秒")
    if info.clipping_ratio > 0.001:
        warnings.append("检测到削波失真，建议降低录音音量重录")
    if info.silence_ratio > 0.4:
        warnings.append(f"静音占比 {info.silence_ratio:.0%}，建议裁掉多余停顿")
    if sr < 16000:
        warnings.append(f"采样率较低（{sr} Hz），建议 24 kHz 及以上")
    if not transcript.strip():
        warnings.append("未填写逐字稿，部分模型克隆效果会变差")

    if is_default or not voice.references:
        for r in voice.references:
            r.is_default = False
        is_default = True
    ref = VoiceReference(
        audio_path=rel.as_posix(), transcript=transcript.strip(), style=style,
        duration=info.duration, sample_rate=sr, is_default=is_default, warnings=warnings,
    )
    voice.references.append(ref)  # 经关系添加，调用方手里的 voice.references 随即包含新片段
    session.commit()
    session.refresh(ref)
    return ref


@router.patch("/{voice_id}/references/{ref_id}", response_model=VoiceReferenceOut)
def update_reference(
    voice_id: int, ref_id: int, body: VoiceReferencePatch, session: Session = Depends(get_session)
) -> VoiceReference:
    voice = _get_voice(session, voice_id)
    ref = next((r for r in voice.references if r.id == ref_id), None)
    if ref is None:
        raise HTTPException(404, "参考片段不存在")
    data = body.model_dump(exclude_unset=True)
    if data.get("is_default"):
        for r in voice.references:
            r.is_default = False
    for k, v in data.items():
        setattr(ref, k, v)
    session.commit()
    session.refresh(ref)
    return ref


@router.delete("/{voice_id}/references/{ref_id}", status_code=204)
def delete_reference(voice_id: int, ref_id: int, session: Session = Depends(get_session)) -> None:
    voice = _get_voice(session, voice_id)
    ref = next((r for r in voice.references if r.id == ref_id), None)
    if ref is None:
        raise HTTPException(404, "参考片段不存在")
    path = get_settings().storage_dir / ref.audio_path
    was_default = ref.is_default
    voice.references.remove(ref)
    if was_default and voice.references:
        voice.references[0].is_default = True
    session.commit()
    path.unlink(missing_ok=True)
