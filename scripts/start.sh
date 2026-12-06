#!/usr/bin/env sh
# 在 Linux 主机上启动服务端
# 用法：./scripts/start.sh [--dev] [--no-auth]
set -e
cd "$(dirname "$0")/../backend"
HOST="0.0.0.0"
RELOAD=""
for arg in "$@"; do
  case "$arg" in
    --dev) RELOAD="--reload" ;;
    --no-auth)
      export DEV_NO_AUTH=true
      HOST="127.0.0.1"
      echo "调试模式：已开启免口令访问（仅监听 127.0.0.1）"
      ;;
  esac
done
exec ./.venv/bin/python -m uvicorn app.main:app --host "$HOST" --port "${PORT:-8000}" $RELOAD
