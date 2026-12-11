"""声学测量（纯 numpy，几毫秒）：ASR 只看文字，听不出重喘、倒吸气、怪异语调。目前只记录、不提醒。

- 停顿里的换气声（breaths）：停顿中持续的高频噪声，记下位置、时长和相对语音的响度（dB）。
  2026-12-11 用实战音频校准过：同一个音色里，标为「突兀重倒吸气」的 #846、#856 是 -18.9、-21.0 dB，
  其余 79 段都低于 -22.6 dB，能分开；但换到其他音色（683 段讲课录音），本来就会换气的音色有 1/5 的片段
  超过 -22 dB。也就是说这项指标反映的是音色爱不爱换气，不是「异常」，固定阈值提醒会误报太多。
  先记录下来：同一音色里明显高于其他片段的，可以优先去听；积累了标注再按音色定阈值。
- 句末音高变化（end_pitch）：最后约 120 ms 相对之前 400 ms 的音高变化（半音）。唯一标为「句末怪异升调」的
  #854 用这个指标看不出来（升调出现在浊音度很低的帧上），同样只记录。
"""

from __future__ import annotations

from typing import Any

import numpy as np

BREATH_LEVEL_DB = -32.0  # 停顿里噪声（80 分位）相对语音中位响度，高于这个才记录
BREATH_MIN_SECONDS = 0.08  # 噪声持续至少这么久
_HOP = 0.01
_WIN = 0.03


def _frames(audio: np.ndarray, sr: int) -> np.ndarray:
    win, hop = int(sr * _WIN), int(sr * _HOP)
    n = max(0, (len(audio) - win) // hop + 1)
    if n == 0:
        return np.zeros((0, win), dtype=np.float32)
    fr = audio[np.arange(win)[None, :] + hop * np.arange(n)[:, None]]
    return fr - fr.mean(axis=1, keepdims=True)


def features(audio: np.ndarray, sr: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """逐帧（10 ms）返回 (响度 dB, 频谱重心 Hz, 浊音度 0–1, 基频 Hz)。"""
    fr = _frames(audio.astype(np.float32), sr)
    if len(fr) == 0:
        empty = np.zeros(0)
        return empty, empty, empty, empty
    win = fr.shape[1]
    db = 10 * np.log10((fr ** 2).mean(axis=1) + 1e-12)
    spec = np.abs(np.fft.rfft(fr * np.hanning(win), axis=1)) ** 2 + 1e-12
    freqs = np.fft.rfftfreq(win, 1 / sr)
    centroid = (spec * freqs).sum(axis=1) / spec.sum(axis=1)
    lo, hi = int(sr / 400), int(sr / 70)  # 基频 70–400 Hz
    ac = np.fft.irfft(np.abs(np.fft.rfft(fr, 2 * win, axis=1)) ** 2, axis=1)[:, :win]
    nac = ac[:, lo:hi] / np.maximum(ac[:, :1], 1e-12)
    k = nac.argmax(axis=1)
    voicing = nac[np.arange(len(fr)), k]
    f0 = sr / (lo + k)
    return db, centroid, voicing, f0


def _speech_level(db: np.ndarray, voicing: np.ndarray) -> float | None:
    voiced = (voicing > 0.5) & (db > db.max() - 40)
    return float(np.median(db[voiced])) if voiced.any() else None


def _breaths(db: np.ndarray, centroid: np.ndarray, ref: float) -> list[dict[str, float]]:
    quiet = db < ref - 15
    out: list[dict[str, float]] = []
    i, n = 0, len(db)
    while i < n:
        if not quiet[i]:
            i += 1
            continue
        j = i
        while j < n and quiet[j]:
            j += 1
        if j - i >= 12 and i > 3:  # 至少 120 ms 的停顿；跳过开头 30 ms
            seg = slice(i, j)
            noisy = (db[seg] > ref - 32) & (centroid[seg] > 1800)
            level = float(np.percentile(db[seg], 80) - ref)
            if noisy.sum() * _HOP >= BREATH_MIN_SECONDS and level > BREATH_LEVEL_DB:
                out.append({"at": round(i * _HOP, 2), "seconds": round(float(noisy.sum()) * _HOP, 2),
                            "level_db": round(level, 1)})
        i = j
    return out


def _end_pitch(db: np.ndarray, voicing: np.ndarray, f0: np.ndarray, ref: float) -> float | None:
    v = np.where((voicing > 0.6) & (db > ref - 20))[0]
    if len(v) < 20:
        return None
    end = v[-1]
    tail = v[v > end - 12]
    before = v[(v <= end - 12) & (v > end - 52)]
    if len(tail) < 4 or len(before) < 10:
        return None
    return round(float(12 * np.log2(np.median(f0[tail]) / np.median(f0[before]))), 1)


def analyze(audio: np.ndarray, sr: int) -> dict[str, Any]:
    db, centroid, voicing, f0 = features(audio, sr)
    ref = _speech_level(db, voicing) if len(db) else None
    if ref is None:
        return {"breaths": [], "end_pitch": None}
    return {"breaths": _breaths(db, centroid, ref), "end_pitch": _end_pitch(db, voicing, f0, ref)}
