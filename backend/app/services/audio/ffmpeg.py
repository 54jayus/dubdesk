from __future__ import annotations

import shutil
import subprocess
from pathlib import Path


class FFmpegError(RuntimeError):
    pass


def ffmpeg_bin() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise FFmpegError("未找到 ffmpeg，请安装并加入 PATH")
    return path


def available() -> bool:
    return shutil.which("ffmpeg") is not None


def run(args: list[str]) -> None:
    cmd = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise FFmpegError(proc.stderr.strip() or f"ffmpeg 退出码 {proc.returncode}")


def to_wav(src: Path, dst: Path, mono: bool = True) -> None:
    args = ["-i", str(src)]
    if mono:
        args += ["-ac", "1"]
    args += ["-c:a", "pcm_s16le", str(dst)]
    run(args)


def change_tempo(src: Path, dst: Path, factor: float) -> None:
    """变速不变调。atempo 单级范围 0.5–2.0。"""
    filters = []
    f = factor
    while f > 2.0:
        filters.append("atempo=2.0")
        f /= 2.0
    while f < 0.5:
        filters.append("atempo=0.5")
        f /= 0.5
    filters.append(f"atempo={f:.4f}")
    run(["-i", str(src), "-filter:a", ",".join(filters), str(dst)])


def to_mp3(src: Path, dst: Path, bitrate: str = "192k") -> None:
    run(["-i", str(src), "-c:a", "libmp3lame", "-b:a", bitrate, str(dst)])
