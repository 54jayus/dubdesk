"""合成后的自动质检：第 1 层音频指标 + 第 2 层 ASR 回检，汇总成一个结论。"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

import numpy as np

from app.services.audio.processing import audio_check
from app.services.qc import asr as asr_mod
from app.services.qc.compare import compare

log = logging.getLogger(__name__)


def run_checks(text: str, audio: np.ndarray, sr: int, wav_path: Path) -> tuple[dict[str, Any], list[str]]:
    """返回 (质检结果, 音频提示)。

    status：pass 通过 / minor 单字差异（多字、漏字、非同音替换）/ fail 未通过 / unchecked 未做 ASR 回检
    """
    warnings, severe = audio_check(text, audio, sr)
    result: dict[str, Any] = {"audio_ok": not severe, "asr": None}
    proc = asr_mod.get_asr()
    if proc is not None and not severe:
        try:
            t0 = time.perf_counter()
            heard = proc.transcribe(wav_path)
            result["asr_seconds"] = round(time.perf_counter() - t0, 3)  # 用来看回检占了多少时间
            cmp = compare(text, heard)
            result["asr"] = {
                "status": cmp.status, "text": heard, "error_rate": cmp.error_rate, "diffs": cmp.diffs,
            }
        except Exception as e:  # noqa: BLE001  ASR 失败不影响合成结果
            log.warning("ASR 回检失败：%s", e)
            result["asr_error"] = str(e)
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
