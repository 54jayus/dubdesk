"""生成队列：单个工作线程串行使用 GPU。"""

from __future__ import annotations

import logging
import queue
import threading
import time
from datetime import UTC, datetime

from sqlalchemy import select, update

from app.core.config import Settings
from app.core.db import session_scope
from app.models import Job, JobItem, Segment
from app.services.generation.service import synthesize_segment

log = logging.getLogger(__name__)


class GenerationWorker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._queue: queue.Queue[int | None] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._busy = False

    @property
    def busy(self) -> bool:
        """正在处理任务，或队列里还有任务。"""
        return self._busy or not self._queue.empty()

    @property
    def alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def queue_size(self) -> int:
        return self._queue.qsize()

    def start(self) -> None:
        self._recover()
        self._thread = threading.Thread(target=self._loop, name="gpu-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 10) -> None:
        if self._thread and self._thread.is_alive():
            self._queue.put(None)
            self._thread.join(timeout)

    def submit(self, job_id: int) -> None:
        self._queue.put(job_id)

    def wait_idle(self) -> None:
        """测试用：等待队列清空。"""
        self._queue.join()

    def _recover(self) -> None:
        """服务重启后把中断的任务重新排队。"""
        with session_scope() as s:
            s.execute(update(Job).where(Job.status == "running").values(status="queued"))
            s.execute(update(JobItem).where(JobItem.status == "running").values(status="queued"))
            ids = s.scalars(select(Job.id).where(Job.status == "queued").order_by(Job.id)).all()
        for jid in ids:
            log.info("恢复未完成任务 %s", jid)
            self._queue.put(jid)

    def _loop(self) -> None:
        while True:
            job_id = self._queue.get()
            try:
                if job_id is None:
                    return
                self._busy = True
                self._process(job_id)
            except Exception:  # noqa: BLE001
                log.exception("处理任务 %s 时出错", job_id)
            finally:
                self._busy = False
                self._queue.task_done()

    def _process(self, job_id: int) -> None:
        with session_scope() as s:
            job = s.get(Job, job_id)
            if job is None or job.status not in ("queued", "running"):
                return
            job.status = "running"
            job.started_at = job.started_at or datetime.now(UTC)
            item_ids = [i.id for i in job.items if i.status == "queued"]

        for item_id in item_ids:
            with session_scope() as s:
                job = s.get(Job, job_id)
                if job is None:
                    return
                if job.status == "cancelled":
                    self._cancel_rest(s, job)
                    return
                item = s.get(JobItem, item_id)
                seg = s.get(Segment, item.segment_id) if item else None
                if item is None or seg is None:
                    continue
                item.status = "running"
                seg.status = "running"
                force = job.force

            with session_scope() as s:
                item = s.get(JobItem, item_id)
                seg = s.get(Segment, item.segment_id)
                job = s.get(Job, job_id)
                t0 = time.perf_counter()
                try:
                    outcome = synthesize_segment(s, self.settings, seg, force=force)
                    item.status = "done"
                    item.audio_id = outcome.audio.id
                    job.done += 1
                except Exception as e:  # noqa: BLE001
                    log.exception("片段 %s 合成失败", seg.id)
                    item.status = "failed"
                    item.error = str(e)
                    seg.status = "failed"
                    job.failed += 1
                    job.error = str(e)
                item.elapsed = round(time.perf_counter() - t0, 3)

        with session_scope() as s:
            job = s.get(Job, job_id)
            if job.status == "running":
                job.status = "failed" if job.done == 0 and job.failed > 0 else "completed"
                job.finished_at = datetime.now(UTC)

    @staticmethod
    def _cancel_rest(s, job: Job) -> None:
        for item in job.items:
            if item.status in ("queued", "running"):
                item.status = "cancelled"
                seg = s.get(Segment, item.segment_id)
                if seg and seg.status in ("queued", "running"):
                    seg.status = "done" if seg.current_audio_id else "pending"
        job.finished_at = datetime.now(UTC)


_worker: GenerationWorker | None = None


def init_worker(settings: Settings) -> GenerationWorker:
    global _worker
    if _worker is not None:
        _worker.stop()
    _worker = GenerationWorker(settings)
    return _worker


def get_worker() -> GenerationWorker:
    if _worker is None:
        raise RuntimeError("生成队列尚未初始化")
    return _worker
