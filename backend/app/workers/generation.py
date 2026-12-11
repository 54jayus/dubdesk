"""生成队列：单个工作线程串行使用 GPU。"""

from __future__ import annotations

import logging
import queue
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select, update

from app.core.config import Settings
from app.core.db import session_scope
from app.models import Job, JobItem, Segment
from app.services.generation.service import (
    SynthesisOutcome,
    SynthesisPlan,
    check_attempt,
    finish_segment,
    next_attempt,
    prepare_segment,
    synthesize_attempt,
)

log = logging.getLogger(__name__)


@dataclass
class _ItemState:
    plan: SynthesisPlan
    t0: float
    audio_ids: list[int] = field(default_factory=list)
    history: list[dict] = field(default_factory=list)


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
        """处理一个任务：GPU 线程依次合成，质检（ASR 回检，跑在 CPU）交给质检线程。

        合成完一段就接着合成下一段，不等这一段回检完；回检不通过要重试的片段插到队首，优先重新合成，
        让它尽快有结论。一个片段所有尝试都质检完后挑最好的版本，才算这一项完成。"""
        with session_scope() as s:
            job = s.get(Job, job_id)
            if job is None or job.status not in ("queued", "running"):
                return
            job.status = "running"
            job.started_at = job.started_at or datetime.now(UTC)
            item_ids = [i.id for i in job.items if i.status == "queued"]
            force = job.force

        new_items = deque(item_ids)
        retries: deque[tuple[int, int, str, str | None]] = deque()  # (item_id, 第几次, 文本, 写法)
        states: dict[int, _ItemState] = {}
        results: queue.Queue[tuple[int, int, dict | None, Exception | None]] = queue.Queue()
        pending = 0  # 已提交、还没回来的质检
        cancelled = False

        def handle(result: tuple[int, int, dict | None, Exception | None]) -> None:
            item_id, audio_id, qc, error = result
            st = states[item_id]
            if error is None:
                st.audio_ids.append(audio_id)
                st.history.append(qc or {})
                try:
                    nxt = None if cancelled else next_attempt(st.plan, st.history)
                    if nxt is not None:
                        retries.append((item_id, *nxt))
                        return
                    self._finish(job_id, item_id, st)
                    return
                except Exception as e:  # noqa: BLE001
                    log.exception("片段 %s 收尾失败", st.plan.segment_id)
                    error = e
            try:
                self._fail(job_id, item_id, error, st)
            except Exception:  # noqa: BLE001
                log.exception("记录片段失败时出错")

        def handle_finish(item_id: int) -> None:
            try:
                self._finish(job_id, item_id, states[item_id])
            except Exception as e:  # noqa: BLE001
                log.exception("片段收尾失败")
                self._fail(job_id, item_id, e, states[item_id])

        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="qc") as qc_pool:
            while True:
                while True:  # 先收下已经回来的质检结果
                    try:
                        handle(results.get_nowait())
                        pending -= 1
                    except queue.Empty:
                        break
                if not cancelled and self._cancelled(job_id):
                    cancelled = True
                    new_items.clear()
                    while retries:  # 等着重试的片段不再重试，用已有的版本收尾
                        item_id = retries.popleft()[0]
                        handle_finish(item_id)
                if retries:
                    item_id, attempt, text, variant = retries.popleft()
                elif new_items:
                    item_id = new_items.popleft()
                    plan = self._start(job_id, item_id, force)
                    if plan is None:
                        continue
                    states[item_id] = _ItemState(plan, time.perf_counter())
                    attempt, text, variant = 0, None, None
                elif pending:
                    handle(results.get())
                    pending -= 1
                    continue
                else:
                    break

                st = states[item_id]
                try:
                    with session_scope() as s:
                        audio_id = synthesize_attempt(s, self.settings, st.plan, attempt, text, variant).id
                except Exception as e:  # noqa: BLE001
                    log.exception("片段 %s 合成失败", st.plan.segment_id)
                    self._fail(job_id, item_id, e, st)
                    continue
                qc_pool.submit(self._check, item_id, audio_id, results)
                pending += 1

        with session_scope() as s:
            job = s.get(Job, job_id)
            if job.status == "cancelled":
                self._cancel_rest(s, job)
            elif job.status == "running":
                job.status = "failed" if job.done == 0 and job.failed > 0 else "completed"
                job.finished_at = datetime.now(UTC)

    @staticmethod
    def _cancelled(job_id: int) -> bool:
        with session_scope() as s:
            job = s.get(Job, job_id)
            return job is None or job.status == "cancelled"

    def _start(self, job_id: int, item_id: int, force: bool) -> SynthesisPlan | None:
        """开始一项：标为进行中；有可用缓存就直接完成（返回 None）。"""
        with session_scope() as s:
            item = s.get(JobItem, item_id)
            seg = s.get(Segment, item.segment_id) if item else None
            if item is None or seg is None:
                return None
            item.status = "running"
            seg.status = "running"
        t0 = time.perf_counter()
        try:
            with session_scope() as s:
                item = s.get(JobItem, item_id)
                seg = s.get(Segment, item.segment_id)
                plan = prepare_segment(s, self.settings, seg, force=force)
                if isinstance(plan, SynthesisOutcome):
                    job = s.get(Job, job_id)
                    item.status = "done"
                    item.audio_id = plan.audio.id
                    item.elapsed = round(time.perf_counter() - t0, 3)
                    job.done += 1
                    return None
                return plan
        except Exception as e:  # noqa: BLE001
            log.exception("片段准备失败")
            self._fail(job_id, item_id, e, None, t0)
            return None

    def _check(self, item_id: int, audio_id: int, results: queue.Queue) -> None:
        """质检线程：回检一个版本，结果交回 GPU 线程。"""
        try:
            with session_scope() as s:
                qc = check_attempt(s, self.settings, audio_id)
            results.put((item_id, audio_id, qc, None))
        except Exception as e:  # noqa: BLE001
            log.exception("版本 %s 质检失败", audio_id)
            results.put((item_id, audio_id, None, e))

    @staticmethod
    def _finish(job_id: int, item_id: int, st: _ItemState) -> None:
        with session_scope() as s:
            outcome = finish_segment(s, st.plan, st.audio_ids)
            item = s.get(JobItem, item_id)
            job = s.get(Job, job_id)
            item.status = "done"
            item.audio_id = outcome.audio.id
            item.elapsed = round(time.perf_counter() - st.t0, 3)
            job.done += 1

    @staticmethod
    def _fail(job_id: int, item_id: int, error: Exception, st: _ItemState | None, t0: float | None = None) -> None:
        with session_scope() as s:
            item = s.get(JobItem, item_id)
            job = s.get(Job, job_id)
            seg = s.get(Segment, item.segment_id)
            kept = False
            if st is not None and st.audio_ids:
                # 之前的尝试已质检完：照样挑最好的版本，只是这一项记为失败
                finish_segment(s, st.plan, st.audio_ids)
                kept = True
            item.status = "failed"
            item.error = str(error)
            if seg is not None:
                seg.status = "done" if kept else "failed"
            job.failed += 1
            job.error = str(error)
            started = st.t0 if st is not None else t0
            if started is not None:
                item.elapsed = round(time.perf_counter() - started, 3)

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
