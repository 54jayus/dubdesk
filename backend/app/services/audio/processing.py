"""音频后处理：裁剪静音、变速、响度标准化、拼接、质量检查。"""

from __future__ import annotations

import logging
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import soundfile as sf

from app.services.audio import ffmpeg

log = logging.getLogger(__name__)

_SPEECH_CHARS = re.compile(r"[一-鿿A-Za-z0-9]")


@dataclass
class AudioInfo:
    duration: float
    sample_rate: int
    clipping_ratio: float
    silence_ratio: float


def read_mono(path: Path) -> tuple[np.ndarray, int]:
    data, sr = sf.read(str(path), dtype="float32", always_2d=True)
    return data.mean(axis=1), sr


def write_wav(path: Path, audio: np.ndarray, sr: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(path), np.clip(audio, -1.0, 1.0), sr, subtype="PCM_16")


def _frame_db(audio: np.ndarray, sr: int, frame_ms: int = 20) -> np.ndarray:
    n = max(1, int(sr * frame_ms / 1000))
    usable = len(audio) // n * n
    if usable == 0:
        return np.array([-120.0])
    frames = audio[:usable].reshape(-1, n)
    rms = np.sqrt(np.mean(frames**2, axis=1) + 1e-12)
    return 20 * np.log10(rms + 1e-12)


def analyze(audio: np.ndarray, sr: int, silence_db: float = -45.0) -> AudioInfo:
    db = _frame_db(audio, sr)
    return AudioInfo(
        duration=len(audio) / sr if sr else 0.0,
        sample_rate=sr,
        clipping_ratio=float(np.mean(np.abs(audio) >= 0.999)) if len(audio) else 0.0,
        silence_ratio=float(np.mean(db < silence_db)),
    )


def trim_silence(audio: np.ndarray, sr: int, threshold_db: float = -45.0, pad_ms: int = 60) -> np.ndarray:
    frame_ms = 20
    db = _frame_db(audio, sr, frame_ms)
    voiced = np.where(db >= threshold_db)[0]
    if len(voiced) == 0:
        return audio
    n = int(sr * frame_ms / 1000)
    pad = int(sr * pad_ms / 1000)
    start = max(0, voiced[0] * n - pad)
    end = min(len(audio), (voiced[-1] + 1) * n + pad)
    return audio[start:end]


def normalize_loudness(audio: np.ndarray, sr: int, target_lufs: float, peak_dbfs: float) -> np.ndarray:
    peak_limit = 10 ** (peak_dbfs / 20)
    if len(audio) == 0:
        return audio
    try:
        import pyloudnorm as pyln

        if len(audio) / sr >= 0.5:
            meter = pyln.Meter(sr)
            loudness = meter.integrated_loudness(audio.astype(np.float64))
            if np.isfinite(loudness):
                audio = audio * (10 ** ((target_lufs - loudness) / 20))
    except Exception as e:  # noqa: BLE001
        log.debug("响度测量失败，仅做峰值处理：%s", e)
    peak = float(np.max(np.abs(audio)))
    if peak > peak_limit:
        audio = audio * (peak_limit / peak)
    return audio.astype(np.float32)


def change_speed(audio: np.ndarray, sr: int, factor: float) -> np.ndarray:
    if abs(factor - 1.0) < 0.01:
        return audio
    with tempfile.TemporaryDirectory() as td:
        src, dst = Path(td) / "in.wav", Path(td) / "out.wav"
        write_wav(src, audio, sr)
        ffmpeg.change_tempo(src, dst, factor)
        out, _ = read_mono(dst)
    return out


def postprocess(
    audio: np.ndarray, sr: int, *, speed: float, apply_speed: bool, target_lufs: float, peak_dbfs: float
) -> np.ndarray:
    audio = trim_silence(audio, sr)
    if apply_speed:
        audio = change_speed(audio, sr, speed)
    return normalize_loudness(audio, sr, target_lufs, peak_dbfs)


def quality_warnings(text: str, audio: np.ndarray, sr: int) -> list[str]:
    return audio_check(text, audio, sr)[0]


def audio_check(text: str, audio: np.ndarray, sr: int) -> tuple[list[str], bool]:
    """第 1 层质检：返回 (提示, 是否严重)。严重 = 几乎为空、语速异常、静音过多，值得换种子重试。"""
    warns: list[str] = []
    severe = False
    info = analyze(audio, sr)
    chars = len(_SPEECH_CHARS.findall(text))
    if info.duration < 0.2:
        return ["生成的音频几乎为空"], True
    if chars:
        cps = chars / info.duration
        if cps > 9:
            warns.append(f"语速异常偏快（{cps:.1f} 字/秒），可能有吞字")
            severe = True
        elif cps < 1.5:
            warns.append(f"语速异常偏慢（{cps:.1f} 字/秒），可能有重复或长时间静音")
            severe = True
    if info.silence_ratio > 0.5:
        warns.append(f"静音占比过高（{info.silence_ratio:.0%}）")
        severe = True
    if info.clipping_ratio > 0.001:
        warns.append("存在削波失真")
    return warns, severe


@dataclass
class Concatenated:
    duration: float
    sample_rate: int
    spans: list[tuple[float, float]]  # 每段在整篇里的起止秒数（不含之后的停顿）


def concat_timed(parts: list[tuple[Path, int]], dst: Path | None, sr: int | None = None) -> Concatenated:
    """拼接 [(wav 路径, 之后停顿毫秒)]，记下每段的起止时间。最后一段之后的停顿不保留。
    dst 为 None 时只计算时间、不写文件。"""
    chunks: list[np.ndarray] = []
    spans: list[tuple[float, float]] = []
    target_sr = sr
    pos = 0
    for i, (path, pause_ms) in enumerate(parts):
        audio, file_sr = read_mono(path)
        if target_sr is None:
            target_sr = file_sr
        if file_sr != target_sr:
            audio = _resample(audio, file_sr, target_sr)
        spans.append((pos / target_sr, (pos + len(audio)) / target_sr))
        chunks.append(audio)
        pos += len(audio)
        if i < len(parts) - 1 and pause_ms > 0:
            gap = int(target_sr * pause_ms / 1000)
            chunks.append(np.zeros(gap, np.float32))
            pos += gap
    if target_sr is None:
        raise ValueError("没有可拼接的音频")
    if dst is not None:
        write_wav(dst, np.concatenate(chunks) if chunks else np.zeros(1, np.float32), target_sr)
    return Concatenated(pos / target_sr, target_sr, spans)


def concat(parts: list[tuple[Path, int]], dst: Path, sr: int | None = None) -> float:
    """拼接 [(wav 路径, 之后停顿毫秒)]，返回总时长。最后一段之后的停顿不保留。"""
    return concat_timed(parts, dst, sr).duration


def _resample(audio: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    n = int(round(len(audio) * dst_sr / src_sr))
    x_old = np.linspace(0, 1, len(audio), endpoint=False)
    x_new = np.linspace(0, 1, n, endpoint=False)
    return np.interp(x_new, x_old, audio).astype(np.float32)
