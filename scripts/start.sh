#!/usr/bin/env sh
# 在 Linux 主机上启动服务端
# 用法：./scripts/start.sh [--dev] [--no-auth] [--no-build]
# 启动前会检查前端代码，比构建结果新就自动重新构建（--no-build 跳过）
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT/backend"
HOST="0.0.0.0"
RELOAD=""
BUILD=1
for arg in "$@"; do
  case "$arg" in
    --dev) RELOAD="--reload" ;;
    --no-build) BUILD="" ;;
    --no-auth)
      export DEV_NO_AUTH=true
      HOST="127.0.0.1"
      echo "调试模式：已开启免口令访问（仅监听 127.0.0.1）"
      ;;
  esac
done
# 前端代码比构建结果新时自动重新构建；失败不影响启动，继续用旧的构建结果
update_web() {
  web="$ROOT/frontend"
  command -v npm >/dev/null 2>&1 || return 0
  if [ -f "$web/dist/index.html" ] && [ -z "$(find "$web/src" "$web/public" "$web/index.html" "$web/package.json"       "$web/package-lock.json" "$web/vite.config.ts" "$web/tsconfig.json" -newer "$web/dist/index.html" -print -quit 2>/dev/null)" ]; then
    return 0
  fi
  echo "==> 前端代码有更新，重新构建网页……"
  (
    cd "$web" &&
    { [ -f node_modules/.package-lock.json ] && [ ! package-lock.json -nt node_modules/.package-lock.json ] || npm ci --no-audit --no-fund; } &&
    npm run build
  ) || echo "警告：网页构建失败，继续用上次构建的版本启动。可在 frontend 目录运行 npm run build 查看原因。" >&2
}
[ -n "$BUILD" ] && update_web

exec ./.venv/bin/python -m uvicorn app.main:app --host "$HOST" --port "${PORT:-8000}" $RELOAD
