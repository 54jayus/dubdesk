"""后台维护线程：空闲时卸载模型释放显存/内存，按计划自动备份。"""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime

from app.core.config import Settings
from app.engines.registry import get_manager
from app.services import backup
from app.services.qc import asr
from app.workers.generation import get_worker

log = logging.getLogger(__name__)


class Maintenance:
    def __init__(self, settings: Settings, interval: float = 60.0) -> None:
        self.settings = settings
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="maintenance", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=10)

    def _loop(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.tick()
            except Exception:  # noqa: BLE001
                log.exception("后台维护出错")

    def tick(self) -> None:
        self.unload_idle()
        self.backup_if_due()

    def unload_idle(self) -> None:
        minutes = self.settings.engine_idle_unload_minutes
        if minutes <= 0 or get_worker().busy:
            return
        get_manager().unload_idle(minutes * 60)
        proc = asr.current()
        if proc is not None:
            proc.unload_if_idle(minutes * 60)

    def backup_if_due(self) -> None:
        hours = self.settings.backup_interval_hours
        if hours <= 0:
            return
        last = backup.last_backup_at(self.settings)
        if last is not None and (datetime.now(UTC) - last).total_seconds() < hours * 3600:
            return
        backup.create_backup(self.settings, "auto")
