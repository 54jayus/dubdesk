"""合成后的自动质检：第 1 层音频指标 + 第 2 层 ASR 回检，汇总成一个结论。

附带记录（不影响结论）：声学测量 acoustic（停顿里的换气声、句末音高变化，见 qc/acoustic.py）、
每个字的时间 asr.times（字幕对齐用）、与参考录音的说话人相似度 speaker（设置里开启后才做）。
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import numpy as np

from app.core.config import get_settings
from app.services.audio.processing import audio_check
from app.services.qc import acoustic
from app.services.qc import asr as asr_mod
from app.services.qc.compare import align_times, compare

log = logging.getLogger(__name__)


def run_checks(
    text: str, audio: np.ndarray, sr: int, wav_path: Path, reference: tuple[int, Path] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """返回 (质检结果, 音频提示)。reference：音色参考录音 (编号, 路径)，用于说话人相似度。

    status：pass 通过 / minor 单字差异（多字、漏字、非同音替换）/ fail 未通过 / unchecked 未做 ASR 回检
    """
    warnings, severe = audio_check(text, audio, sr)
    result: dict[str, Any] = {"audio_ok": not severe, "asr": None}
    try:
        result["acoustic"] = acoustic.analyze(audio, sr)
    except Exception as e:  # noqa: BLE001  测量失败不影响质检
        log.warning("声学测量失败：%s", e)
    proc = asr_mod.get_asr()
    if proc is not None and not severe:
        try:
            t0 = time.perf_counter()
            if hasattr(proc, "transcribe_full"):
                full = proc.transcribe_full(wav_path)
                heard, stamps = full["text"], full.get("timestamp") or []
            else:
                heard, stamps = proc.transcribe(wav_path), []
            result["asr_seconds"] = round(time.perf_counter() - t0, 3)  # 用来看回检占了多少时间
            cmp = compare(text, heard)
            result["asr"] = {
                "status": cmp.status, "text": heard, "error_rate": cmp.error_rate, "diffs": cmp.diffs,
            }
            if times := align_times(text, heard, stamps):
                result["asr"]["times"] = times
        except Exception as e:  # noqa: BLE001  ASR 失败不影响合成结果
            log.warning("ASR 回检失败：%s", e)
            result["asr_error"] = str(e)
    if proc is not None and reference is not None and not severe and get_settings().qc_speaker_check:
        if len(audio) / sr < SPEAKER_MIN_SECONDS:
            result["speaker"] = {"similarity": None, "reference_id": reference[0], "skipped": "音频不足 1 秒，相似度不可靠"}
        else:
            _speaker_check(result, warnings, proc, wav_path, reference)
    if severe:

        status = "fail"
    elif result["asr"] is None:
        status = "unchecked"
    else:
        status = result["asr"]["status"]
    result["status"] = status
    return result, warnings


def score(qc: dict[str, Any] | None) -> tuple[int, float]:
    """用于在重试的两个版本间挑更好的一个：越小越好。"""
    if not qc:
        return (3, 1.0)
    rank = {"pass": 0, "minor": 1, "unchecked": 2, "fail": 3}.get(qc.get("status", ""), 3)
    rate = (qc.get("asr") or {}).get("error_rate", 1.0)
    return rank, rate


# 说话人相似度：短于 1 秒的音频（「吱！」「哇！」）不算。2026-12-11 用 762 段真实音频校准：
# 不足 1 秒的感叹词相似度散落在 -0.07–0.5，不可靠；1 秒以上的 738 段与自己参考录音的相似度最低 0.53，
# 低于 0.6 的只有 4 段（都是童声角色喊口号）；与别的音色的参考录音比，九成低于 0.62。阈值 0.6。
SPEAKER_MIN_SECONDS = 1.0


def _speaker_check(result: dict[str, Any], warnings: list[str], proc: Any, wav_path: Path,
                   reference: tuple[int, Path]) -> None:
    try:
        sim = speaker_similarity(proc, wav_path, *reference)
        result["speaker"] = {"similarity": sim, "reference_id": reference[0]}
        if sim < get_settings().speaker_min_similarity:
            warnings.append(f"试听：和参考录音的说话人相似度偏低（{sim:.2f}），音色可能跑偏，请试听")
    except Exception as e:  # noqa: BLE001
        log.warning("说话人相似度计算失败：%s", e)
        result["speaker_error"] = str(e)


# 参考录音的说话人向量：按 (参考编号, 文件修改时间) 缓存，同一音色的各段只算一次
_ref_embeddings: dict[tuple[int, float], np.ndarray] = {}


def _unit(vec: list[float]) -> np.ndarray:
    v = np.asarray(vec, dtype=np.float32)
    return v / max(float(np.linalg.norm(v)), 1e-9)


def speaker_similarity(proc: Any, wav_path: Path, ref_id: int, ref_path: Path) -> float:
    """合成音频与参考录音的说话人余弦相似度（-1–1，越大越像）。"""
    key = (ref_id, ref_path.stat().st_mtime)
    if key not in _ref_embeddings:
        _ref_embeddings[key] = _unit(proc.embed(ref_path))
    return round(float(_unit(proc.embed(wav_path)) @ _ref_embeddings[key]), 3)
