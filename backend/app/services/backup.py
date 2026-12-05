"""备份与恢复：数据库 + 音色参考录音（可选：生成的音频），打包成一个 zip。

- 数据库用 SQLite 的在线备份接口复制，服务运行中也能得到一致的快照。
- 不备份 backend/.env（含口令与 API 密钥），换机器恢复后需重新配置。
- 自动备份（auto-*）只保留最近 BACKUP_KEEP 份；手动备份不自动删除。
- 恢复必须在服务停止时进行（scripts/restore.py），恢复前会先把当前数据备份一份（pre-restore-*）。
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
import tempfile
import threading
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.core.config import APP_VERSION, Settings

log = logging.getLogger(__name__)

MANIFEST = "manifest.json"
KINDS = ("manual", "auto", "pre-restore")
NAME_RE = re.compile(r"^(manual|auto|pre-restore)-\d{8}-\d{6}(?:-\d+)?\.zip$")
_lock = threading.Lock()


class BackupError(RuntimeError):
    pass


def _dirs(include_audio: bool) -> list[str]:
    return ["voices", "audio"] if include_audio else ["voices"]


def _unique_path(folder: Path, kind: str) -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = folder / f"{kind}-{stamp}.zip"
    n = 1
    while path.exists():
        path = folder / f"{kind}-{stamp}-{n}.zip"
        n += 1
    return path


def create_backup(settings: Settings, kind: str = "manual", include_audio: bool | None = None) -> Path:
    if kind not in KINDS:
        raise ValueError(kind)
    include_audio = settings.backup_include_audio if include_audio is None else include_audio
    folder = settings.backups_path
    folder.mkdir(parents=True, exist_ok=True)
    with _lock:
        path = _unique_path(folder, kind)
        tmp = path.with_suffix(".zip.part")
        with tempfile.TemporaryDirectory(dir=folder) as td:
            db_copy = Path(td) / "app.db"
            if settings.db_path.exists():
                src = sqlite3.connect(settings.db_path)
                dst = sqlite3.connect(db_copy)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
                    src.close()
            files = 0
            with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
                if db_copy.exists():
                    zf.write(db_copy, "database/app.db")
                for sub in _dirs(include_audio):
                    root = settings.storage_dir / sub
                    if not root.is_dir():
                        continue
                    for f in sorted(root.rglob("*")):
                        if f.is_file():
                            # wav 已是压缩不了多少的数据，直接存储更快
                            ctype = zipfile.ZIP_STORED if f.suffix.lower() in (".wav", ".mp3") else zipfile.ZIP_DEFLATED
                            zf.write(f, f"{sub}/{f.relative_to(root).as_posix()}", compress_type=ctype)
                            files += 1
                manifest = {
                    "app": "dubdesk", "app_version": APP_VERSION, "kind": kind,
                    "created_at": datetime.now(UTC).isoformat(), "include_audio": include_audio,
                    "contents": ["database", *_dirs(include_audio)], "files": files,
                }
                zf.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
        tmp.replace(path)
    log.info("已创建备份 %s（%.1f MB）", path.name, path.stat().st_size / 1024**2)
    if kind == "auto":
        prune(settings)
    return path


def read_manifest(path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as zf:
            manifest = json.loads(zf.read(MANIFEST))
    except (zipfile.BadZipFile, KeyError, json.JSONDecodeError) as e:
        raise BackupError(f"不是有效的备份文件：{path.name}（{e}）") from e
    # ai-teacher-tts 是改名前的应用标识，旧备份仍可恢复
    if manifest.get("app") not in ("dubdesk", "ai-teacher-tts"):
        raise BackupError(f"不是本系统的备份：{path.name}")
    return manifest


def list_backups(settings: Settings) -> list[dict[str, Any]]:
    folder = settings.backups_path
    out = []
    for f in folder.glob("*.zip") if folder.is_dir() else []:
        if not NAME_RE.match(f.name):
            continue
        try:
            m = read_manifest(f)
        except BackupError:
            continue
        out.append({
            "name": f.name, "kind": m.get("kind", ""), "size_mb": round(f.stat().st_size / 1024**2, 2),
            "created_at": datetime.fromisoformat(m["created_at"]), "include_audio": bool(m.get("include_audio")),
            "files": int(m.get("files", 0)),
        })
    out.sort(key=lambda b: b["created_at"], reverse=True)
    return out


def backup_path(settings: Settings, name: str) -> Path:
    if not NAME_RE.match(name):
        raise BackupError("备份文件名不正确")
    path = settings.backups_path / name
    if not path.is_file():
        raise BackupError(f"备份不存在：{name}")
    return path


def prune(settings: Settings) -> list[str]:
    autos = [b for b in list_backups(settings) if b["kind"] == "auto"]
    removed = []
    for b in autos[max(settings.backup_keep, 1):]:
        (settings.backups_path / b["name"]).unlink(missing_ok=True)
        removed.append(b["name"])
    return removed


def last_backup_at(settings: Settings) -> datetime | None:
    backups = [b for b in list_backups(settings) if b["kind"] in ("auto", "manual")]
    return backups[0]["created_at"] if backups else None


def restore_backup(settings: Settings, path: Path) -> dict[str, Any]:
    """用备份替换当前数据。只能在服务停止时调用。返回 manifest，并附上恢复前的安全备份名。"""
    manifest = read_manifest(path)
    safety = create_backup(settings, "pre-restore", include_audio="audio" in manifest["contents"])
    storage = settings.storage_dir
    with tempfile.TemporaryDirectory(dir=storage) as td:
        with zipfile.ZipFile(path) as zf:
            for member in zf.namelist():
                target = (Path(td) / member).resolve()
                if not target.is_relative_to(Path(td).resolve()):
                    raise BackupError(f"备份中含有非法路径：{member}")
            zf.extractall(td)
        extracted = Path(td)
        # 数据库：删掉旧库及 WAL 文件后放入新库
        db = settings.db_path
        db.parent.mkdir(parents=True, exist_ok=True)
        for suffix in ("", "-wal", "-shm"):
            Path(f"{db}{suffix}").unlink(missing_ok=True)
        if (extracted / "database" / "app.db").exists():
            shutil.copy2(extracted / "database" / "app.db", db)
        for sub in manifest["contents"]:
            if sub == "database":
                continue
            src, dst = extracted / sub, storage / sub
            if dst.exists():
                shutil.rmtree(dst)
            if src.exists():
                shutil.copytree(src, dst)
            else:
                dst.mkdir(parents=True, exist_ok=True)
    log.info("已从 %s 恢复（恢复前的数据已备份为 %s）", path.name, safety.name)
    return {**manifest, "safety_backup": safety.name}
