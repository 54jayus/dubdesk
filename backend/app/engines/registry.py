"""引擎注册与显存管理：同一时间只保留一个模型在显存中。"""

from __future__ import annotations

import logging
import threading
import time

from app.engines.base import TTSEngine
from app.engines.indextts import IndexTTSEngine
from app.engines.mock import MockEngine

log = logging.getLogger(__name__)

# 新增真实模型：实现 TTSEngine 子类后登记在这里。
ENGINE_CLASSES: dict[str, type[TTSEngine]] = {
    MockEngine.id: MockEngine,
    IndexTTSEngine.id: IndexTTSEngine,
}


class EngineManager:
    def __init__(self, enabled: list[str]) -> None:
        self._engines: dict[str, TTSEngine] = {}
        for eid in enabled:
            cls = ENGINE_CLASSES.get(eid)
            if cls is None:
                log.warning("未知引擎 %s，已忽略", eid)
                continue
            self._engines[eid] = cls()
        self._lock = threading.Lock()
        self._last_used: dict[str, float] = {}

    def ids(self) -> list[str]:
        return list(self._engines)

    def all(self) -> list[TTSEngine]:
        return list(self._engines.values())

    def get(self, engine_id: str) -> TTSEngine:
        if engine_id not in self._engines:
            raise KeyError(f"引擎未启用：{engine_id}")
        return self._engines[engine_id]

    def acquire(self, engine_id: str) -> TTSEngine:
        """返回已加载的引擎；必要时先卸载其他引擎释放显存。"""
        with self._lock:
            engine = self.get(engine_id)
            ok, reason = engine.available()
            if not ok:
                raise RuntimeError(f"引擎 {engine_id} 不可用：{reason}")
            if not engine.loaded:
                for other in self._engines.values():
                    if other is not engine and other.loaded:
                        log.info("卸载引擎 %s", other.id)
                        other.unload()
                log.info("加载引擎 %s", engine_id)
                engine.load()
            self._last_used[engine_id] = time.monotonic()
            return engine

    def touch(self, engine_id: str) -> None:
        self._last_used[engine_id] = time.monotonic()

    def idle_seconds(self, engine_id: str) -> float | None:
        last = self._last_used.get(engine_id)
        return None if last is None else time.monotonic() - last

    def unload_idle(self, max_idle_seconds: float) -> list[str]:
        """卸载空闲超过阈值的引擎，返回被卸载的引擎 ID。调用方需确认队列空闲。"""
        unloaded = []
        with self._lock:
            for e in self._engines.values():
                idle = self.idle_seconds(e.id)
                if e.loaded and idle is not None and idle >= max_idle_seconds:
                    log.info("引擎 %s 空闲 %.0f 分钟，卸载以释放显存", e.id, idle / 60)
                    e.unload()
                    unloaded.append(e.id)
        return unloaded

    def unload_all(self) -> None:
        with self._lock:
            for e in self._engines.values():
                if e.loaded:
                    e.unload()


_manager: EngineManager | None = None


def init_manager(enabled: list[str]) -> EngineManager:
    global _manager
    if _manager is not None:
        _manager.unload_all()
    _manager = EngineManager(enabled)
    return _manager


def get_manager() -> EngineManager:
    if _manager is None:
        raise RuntimeError("引擎管理器尚未初始化")
    return _manager
