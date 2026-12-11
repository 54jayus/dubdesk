"""第 2 层：ASR 回检所用的 FunASR 子进程（运行在独立环境，默认 CPU）。"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.engines.subprocess_engine import HOSTS_DIR, HostProcess

log = logging.getLogger(__name__)


class ASRProcess(HostProcess):
    id = "asr"
    name = "FunASR"
    load_timeout = 1800.0  # 首次运行要下载模型
    request_timeout = 300.0

    def __init__(self, asr_dir: Path, device: str) -> None:
        super().__init__()
        self.asr_dir = asr_dir
        self.device = device
        self.last_used: float | None = None

    @property
    def python(self) -> Path:
        win = self.asr_dir / ".venv" / "Scripts" / "python.exe"
        return win if win.exists() else self.asr_dir / ".venv" / "bin" / "python"

    def available(self) -> tuple[bool, str]:
        if not self.python.exists():
            return False, f"未找到 ASR 环境：{self.python}"
        return True, ""

    def command(self) -> list[str]:
        return [str(self.python), str(HOSTS_DIR / "funasr_host.py"), "--device", self.device]

    def env(self) -> dict[str, str]:
        env = super().env()
        env.setdefault("MODELSCOPE_CACHE", str(self.asr_dir / ".modelscope"))
        env.pop("VIRTUAL_ENV", None)
        return env

    def transcribe(self, audio_path: Path) -> str:
        return self.transcribe_full(audio_path)["text"]

    def transcribe_full(self, audio_path: Path) -> dict[str, Any]:
        """识别文字和每个词的起止时间：{"text": "我 爸 ICU", "timestamp": [[起, 止], ...]}（毫秒）。"""
        res = self._call("transcribe", audio_path)
        return {"text": str(res.get("text", "")), "timestamp": list(res.get("timestamp") or [])}

    def embed(self, audio_path: Path) -> list[float]:
        """说话人向量；第一次调用时宿主才加载 CAM++。"""
        return [float(v) for v in self._call("embed", audio_path).get("embedding") or []]

    def _call(self, cmd: str, audio_path: Path) -> dict[str, Any]:
        if not self.loaded:
            self.load()
        try:
            return self.call(cmd, audio=str(Path(audio_path).resolve()))
        finally:
            self.last_used = time.monotonic()

    def unload_if_idle(self, max_idle_seconds: float) -> bool:
        if self.loaded and self.last_used is not None and time.monotonic() - self.last_used >= max_idle_seconds:
            log.info("ASR 空闲，卸载以释放内存")
            self.unload()
            return True
        return False


_asr: ASRProcess | None = None
_lock = threading.Lock()


def get_asr() -> ASRProcess | None:
    """已启用且环境齐备时返回 ASR 进程（首次调用时才启动）；否则返回 None。"""
    global _asr
    settings = get_settings()
    if not settings.asr_enabled or settings.asr_dir is None:
        return None
    with _lock:
        if _asr is None:
            proc = ASRProcess(settings.asr_dir, settings.asr_device)
            ok, reason = proc.available()
            if not ok:
                log.warning("ASR 回检不可用：%s", reason)
                return None
            _asr = proc
    return _asr


def current() -> ASRProcess | None:
    """已创建的 ASR 进程（不触发创建）。"""
    return _asr


def shutdown() -> None:
    global _asr
    if _asr is not None:
        _asr.unload()
        _asr = None



