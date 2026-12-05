#!/usr/bin/env bash
# 开机自启（Linux）：注册 systemd 用户服务，崩溃后自动重启
# 用法：
#   ./scripts/autostart.sh install [--port 8000]   注册并立即启动（不需要 sudo）
#   ./scripts/autostart.sh uninstall               停止并取消
#   ./scripts/autostart.sh status                  查看
#   ./scripts/autostart.sh install --dry-run       只显示将要写入的服务文件
# 日志：journalctl --user -u dubdesk -f，或 storage/logs/server.log
set -euo pipefail

CMD="${1:-}"
[ $# -gt 0 ] && shift
PORT=8000
DRY=0
while [ $# -gt 0 ]; do
    case "$1" in
        --port) PORT="${2:?--port 需要端口号}"; shift ;;
        --port=*) PORT="${1#*=}" ;;
        --dry-run) DRY=1 ;;
        *) echo "未知参数：$1" >&2; exit 2 ;;
    esac
    shift
done

NAME=dubdesk
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT="$UNIT_DIR/$NAME.service"

unit_text() {
    cat <<EOF
[Unit]
Description=DubDesk 服务端
After=network-online.target

[Service]
Type=simple
Environment=PORT=$PORT
ExecStart="$ROOT/scripts/start.sh"
Restart=on-failure
RestartSec=10

[Install]
WantedBy=default.target
EOF
}

case "$CMD" in
    install)
        [ -d "$ROOT/backend/.venv" ] || { echo "未找到 backend/.venv，请先运行 ./scripts/install.sh" >&2; exit 1; }
        if [ "$DRY" = 1 ]; then
            echo "将写入 $UNIT："
            unit_text
            exit 0
        fi
        command -v systemctl >/dev/null 2>&1 || { echo "未找到 systemctl，本系统不使用 systemd。" >&2; exit 1; }
        mkdir -p "$UNIT_DIR"
        unit_text > "$UNIT"
        systemctl --user daemon-reload
        systemctl --user enable --now "$NAME.service"
        echo "已注册并启动：$NAME（端口 $PORT）。查看：./scripts/autostart.sh status"
        if [ "$(loginctl show-user "$USER" -p Linger --value 2>/dev/null || echo no)" != "yes" ]; then
            echo "提示：目前要登录后才会启动。如需开机即启动（不登录），运行一次：sudo loginctl enable-linger $USER"
        fi
        ;;
    uninstall)
        if [ "$DRY" = 1 ]; then echo "将停止并删除 $UNIT"; exit 0; fi
        systemctl --user disable --now "$NAME.service" 2>/dev/null || true
        rm -f "$UNIT"
        systemctl --user daemon-reload
        echo "已取消开机自启。"
        ;;
    status)
        if [ -f "$UNIT" ]; then systemctl --user status "$NAME.service" --no-pager || true
        else echo "未注册开机自启。"; fi
        ;;
    *)
        sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'
        [ -z "$CMD" ] || exit 2
        ;;
esac
