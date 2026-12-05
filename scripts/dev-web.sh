#!/usr/bin/env sh
# 在任意机器（macOS / Linux）上开发 Web 客户端。
# 用法：VITE_API_TARGET=http://<服务端IP>:8000 ./scripts/dev-web.sh
set -e
cd "$(dirname "$0")/../frontend"
[ -d node_modules ] || npm ci
exec npm run dev
