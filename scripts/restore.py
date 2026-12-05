"""从备份恢复数据（数据库、音色参考录音，以及备份里包含的音频）。

必须先停止服务。恢复前会自动把当前数据备份为 pre-restore-*.zip，恢复错了可以再恢复回去。

用法（在仓库根目录，用服务端的虚拟环境运行）：

    Windows:  backend\\.venv\\Scripts\\python.exe scripts\\restore.py --list
              backend\\.venv\\Scripts\\python.exe scripts\\restore.py auto-20261205-030000.zip
    Linux:    backend/.venv/bin/python scripts/restore.py --list
              backend/.venv/bin/python scripts/restore.py /path/to/manual-20261205-120000.zip

参数为备份文件名（在备份目录中查找）或任意位置的 zip 路径。
"""

from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))

from app.core.config import get_settings  # noqa: E402
from app.services import backup  # noqa: E402


def server_running(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=2) as r:
            return r.status == 200
    except OSError:
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description="从备份恢复数据（需先停止服务）")
    ap.add_argument("backup", nargs="?", help="备份文件名或 zip 路径")
    ap.add_argument("--list", action="store_true", help="列出备份目录中的备份")
    ap.add_argument("--yes", action="store_true", help="不再确认，直接恢复")
    ap.add_argument("--port", type=int, default=8000, help="服务端口，用于检查服务是否仍在运行")
    args = ap.parse_args()
    settings = get_settings()

    if args.list or not args.backup:
        items = backup.list_backups(settings)
        print(f"备份目录：{settings.backups_path}")
        if not items:
            print("（没有备份）")
        for b in items:
            audio = "含音频" if b["include_audio"] else "不含音频"
            print(f"  {b['name']:<36} {b['created_at']:%Y-%m-%d %H:%M}  {b['size_mb']:>8.1f} MB  {audio}")
        return 0

    path = Path(args.backup)
    if not path.is_file():
        path = settings.backups_path / args.backup
    if not path.is_file():
        print(f"找不到备份：{args.backup}", file=sys.stderr)
        return 1
    if server_running(args.port):
        print(f"服务仍在运行（端口 {args.port}），请先停止服务再恢复。", file=sys.stderr)
        return 1

    try:
        manifest = backup.read_manifest(path)
    except backup.BackupError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"备份：{path.name}（{manifest['created_at']}，包含 {'、'.join(manifest['contents'])}）")
    print(f"将替换：{settings.storage_dir} 下的对应数据")
    if not manifest.get("include_audio"):
        print("提示：此备份不含生成的音频，恢复后需要重新生成。")
    if not args.yes and input("确认恢复？输入 yes 继续：").strip().lower() != "yes":
        print("已取消。")
        return 1

    result = backup.restore_backup(settings, path)
    print(f"恢复完成。恢复前的数据已备份为 {result['safety_backup']}。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
