"""健康监测：GPU、磁盘、引擎、ASR、队列、最近错误，以及据此生成的提醒。"""

from __future__ import annotations

import logging
import shutil
import subprocess
import time
from collections import deque
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings

log = logging.getLogger(__name__)


class RecentErrors(logging.Handler):
    """保留最近的警告和错误日志，供状态页显示。"""

    def __init__(self, size: int = 30) -> None:
        super().__init__(level=logging.WARNING)
        self.records: deque[dict[str, Any]] = deque(maxlen=size)

    def emit(self, record: logging.LogRecord) -> None:
        try:
            message = record.getMessage().splitlines()[0][:500]
        except Exception:  # noqa: BLE001
            return
        self.records.append({
            "time": datetime.fromtimestamp(record.created, UTC),
            "level": record.levelname,
            "source": record.name,
            "message": message,
        })


recent_errors = RecentErrors()
_started = time.monotonic()
# 刚启动时还没来得及自动备份，这段时间内不提醒「没有备份」
BACKUP_GRACE_SECONDS = 600


def uptime_seconds() -> float:
    return time.monotonic() - _started

_gpu_cache: tuple[float, list[dict[str, Any]] | None] = (0.0, None)


def gpu_info(max_age: float = 5.0) -> list[dict[str, Any]] | None:
    """用 nvidia-smi 读显卡状态；没有 NVIDIA 驱动时返回 None。结果缓存几秒，避免频繁调用。"""
    global _gpu_cache
    ts, cached = _gpu_cache
    if time.monotonic() - ts < max_age:
        return cached
    exe = shutil.which("nvidia-smi")
    result: list[dict[str, Any]] | None = None
    if exe:
        try:
            out = subprocess.run(
                [exe, "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, check=True,
            ).stdout
            result = []
            for line in out.strip().splitlines():
                name, used, total, util, temp = [x.strip() for x in line.split(",")]
                result.append({
                    "name": name, "memory_used_mb": _num(used), "memory_total_mb": _num(total),
                    "utilization": _num(util), "temperature": _num(temp),
                })
        except (subprocess.SubprocessError, OSError, ValueError) as e:
            log.debug("读取 GPU 状态失败：%s", e)
            result = None
    _gpu_cache = (time.monotonic(), result)
    return result


def _num(s: str) -> float | None:
    try:
        return float(s)
    except ValueError:
        return None  # 某些显卡对部分字段返回 [N/A]


def disk_info(settings: Settings) -> dict[str, Any]:
    usage = shutil.disk_usage(settings.storage_dir)
    return {
        "path": str(settings.storage_dir),
        "free_gb": round(usage.free / 1024**3, 1),
        "total_gb": round(usage.total / 1024**3, 1),
    }


def alerts(status: dict[str, Any], settings: Settings) -> list[dict[str, str]]:
    """根据状态生成提醒：level 为 error（影响使用）或 warn（需要留意）。"""
    out: list[dict[str, str]] = []
    disk = status["disk"]
    if disk["free_gb"] < settings.disk_warn_gb:
        out.append({"level": "error" if disk["free_gb"] < 1 else "warn",
                    "message": f"磁盘剩余空间只有 {disk['free_gb']} GB（{disk['path']}），请清理旧音频或备份"})
    for gpu in status["gpu"] or []:
        used, total = gpu["memory_used_mb"], gpu["memory_total_mb"]
        if used is not None and total and used / total > 0.95:
            out.append({"level": "warn", "message": f"显存占用 {used / total:.0%}（{gpu['name']}），生成可能变慢或失败"})
    if not status["worker_alive"]:
        out.append({"level": "error", "message": "生成队列已停止，请重启服务"})
    if not status["ffmpeg"]:
        out.append({"level": "warn", "message": "未找到 ffmpeg，MP3 导出与音频格式转换不可用"})
    for e in status["engines"]:
        if e["is_default"] and not e["available"]:
            out.append({"level": "error", "message": f"默认引擎 {e['name']} 不可用：{e['reason']}"})
    asr = status["asr"]
    if asr["enabled"] and not asr["available"]:
        out.append({"level": "warn", "message": f"ASR 回检不可用：{asr['reason']}，生成后将显示「未回检」"})
    backup = status["backup"]
    if settings.backup_interval_hours > 0:
        last = backup["last_at"]
        hours = (datetime.now(UTC) - last).total_seconds() / 3600 if last else None
        overdue = hours > settings.backup_interval_hours * 2 + 1 if hours is not None else (
            uptime_seconds() > BACKUP_GRACE_SECONDS
        )
        if overdue:
            msg = "还没有备份" if last is None else f"上次备份在 {hours:.0f} 小时前"
            out.append({"level": "warn", "message": f"{msg}，自动备份可能没有正常运行"})
    return out
