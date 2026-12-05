#!/usr/bin/env sh
# 在 Linux 主机上启动服务端
set -e
cd "$(dirname "$0")/../backend"
exec ./.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
