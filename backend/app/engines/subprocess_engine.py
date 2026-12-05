"""在独立环境的子进程中运行模型。

每个模型有自己的 Python 版本和依赖（例如 IndexTTS 需要 Python 3.11 + torch 2.8），
服务端不直接导入模型代码，而是启动模型环境中的宿主进程，通过 stdin/stdout 交换 JSON。
卸载 = 结束进程，显存一定会被完整释放。
"""

from __future__ import annotations

import json
import logging
import os
import queue
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any

from app.engines.base import TTSEngine

log = logging.getLogger(__name__)

HOSTS_DIR = Path(__file__).resolve().parents[2] / "engine_hosts"


class EngineProcessError(RuntimeError):
    pass


class HostProcess:
    """宿主子进程的启动、通信与回收；TTS 引擎和 ASR 回检共用。"""

    id: str = ""
    name: str = ""
    load_timeout: float = 900.0
    request_timeout: float = 600.0

    def __init__(self) -> None:
        super().__init__()
        self._loaded = False
        self._proc: subprocess.Popen[str] | None = None
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._stderr_tail: deque[str] = deque(maxlen=40)
        self._next_id = 0
        self._lock = threading.Lock()
        self.host_info: dict[str, Any] = {}

    # 子类提供：启动命令与环境变量
    def command(self) -> list[str]:
        raise NotImplementedError

    def env(self) -> dict[str, str]:
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        return env

    def cwd(self) -> Path | None:
        return None

    # ---- 生命周期 --------------------------------------------------------
    def load(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._loaded = True
            return
        cmd = self.command()
        log.info("启动引擎进程：%s", " ".join(cmd))
        self._proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", env=self.env(), cwd=self.cwd(),
            bufsize=1,
        )
        self._lines = queue.Queue()
        threading.Thread(target=self._read_stdout, daemon=True).start()
        threading.Thread(target=self._read_stderr, daemon=True).start()
        msg = self._read_message(self.load_timeout, "加载模型")
        if not msg.get("ready"):
            self._kill()
            raise EngineProcessError(f"{self.name} 加载失败：{msg.get('error', '未知错误')}{self._tail()}")
        self.host_info = msg.get("info", {})
        log.info("引擎 %s 就绪：%s", self.id, self.host_info)
        self._loaded = True

    def unload(self) -> None:
        if self._proc and self._proc.poll() is None:
            try:
                self.call("shutdown", timeout=30)
            except Exception:  # noqa: BLE001
                pass
            try:
                self._proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self._kill()
        self._proc = None
        self._loaded = False

    @property
    def loaded(self) -> bool:
        return self._loaded and self._proc is not None and self._proc.poll() is None

    # ---- 通信 ------------------------------------------------------------
    def call(self, cmd: str, timeout: float | None = None, **params: Any) -> dict[str, Any]:
        with self._lock:
            if not self._proc or self._proc.poll() is not None:
                self._loaded = False
                raise EngineProcessError(f"{self.name} 进程未运行{self._tail()}")
            self._next_id += 1
            rid = self._next_id
            assert self._proc.stdin is not None
            self._proc.stdin.write(json.dumps({"id": rid, "cmd": cmd, **params}, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()
            while True:
                msg = self._read_message(timeout or self.request_timeout, cmd)
                if msg.get("id") == rid:
                    break
            if not msg.get("ok"):
                raise EngineProcessError(f"{self.name}：{msg.get('error', '未知错误')}")
            return msg.get("result", {})

    def _read_message(self, timeout: float, what: str) -> dict[str, Any]:
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                self._kill()
                raise EngineProcessError(f"{self.name} {what}超时（{timeout:.0f} 秒）{self._tail()}")
            try:
                line = self._lines.get(timeout=min(remaining, 1.0))
            except queue.Empty:
                if self._proc and self._proc.poll() is not None and self._lines.empty():
                    self._loaded = False
                    raise EngineProcessError(
                        f"{self.name} 进程意外退出（代码 {self._proc.returncode}）{self._tail()}"
                    ) from None
                continue
            if line is None:
                continue
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                log.debug("[%s] 非协议输出：%s", self.id, line)

    def _read_stdout(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        for line in proc.stdout:
            self._lines.put(line.strip())
        self._lines.put(None)

    def _read_stderr(self) -> None:
        proc = self._proc
        assert proc is not None and proc.stderr is not None
        for line in proc.stderr:
            line = line.rstrip()
            if line:
                self._stderr_tail.append(line)
                log.debug("[%s] %s", self.id, line)

    def _tail(self) -> str:
        if not self._stderr_tail:
            return ""
        return "\n最近日志：\n" + "\n".join(list(self._stderr_tail)[-10:])

    def _kill(self) -> None:
        if self._proc and self._proc.poll() is None:
            self._proc.kill()
        self._loaded = False


class SubprocessEngine(HostProcess, TTSEngine):
    """运行在独立模型环境中的 TTS 引擎。"""
