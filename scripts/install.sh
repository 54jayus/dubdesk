#!/usr/bin/env bash
# 服务端安装脚本（Linux；macOS、Git Bash 也可用）
# 用法：在仓库根目录运行
#   ./scripts/install.sh                          安装服务与 Web 客户端
#   ./scripts/install.sh --with-asr               同时安装 ASR 回检环境（FunASR，CPU 版，约 2 GB）
#   ./scripts/install.sh --with-asr --asr-dir /opt/models/funasr
set -euo pipefail

WITH_ASR=0
ASR_DIR=""
while [ $# -gt 0 ]; do
    case "$1" in
        --with-asr) WITH_ASR=1 ;;
        --asr-dir) ASR_DIR="${2:?--asr-dir 需要一个目录}"; shift ;;
        --asr-dir=*) ASR_DIR="${1#*=}" ;;
        -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
        *) echo "未知参数：$1（--help 查看用法）" >&2; exit 2 ;;
    esac
    shift
done

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

info() { printf '\033[36m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[33m警告：%s\033[0m\n' "$*" >&2; }
ok() { printf '\033[32m%s\033[0m\n' "$*"; }

# 虚拟环境里的 python：Linux/macOS 在 bin/，Windows 在 Scripts/
venv_python() {
    if [ -x "$1/bin/python" ]; then echo "$1/bin/python"; else echo "$1/Scripts/python.exe"; fi
}

case "$ROOT" in
    *[![:ascii:]]*|*" "*) warn "当前路径包含中文或空格：$ROOT。部分模型工具可能出错，正式部署建议放在如 /opt/dubdesk 的路径。" ;;
esac

PYTHON="${PYTHON:-}"
if [ -z "$PYTHON" ]; then
    for cand in python3.12 python3 python; do
        if command -v "$cand" >/dev/null 2>&1; then PYTHON="$cand"; break; fi
    done
fi
[ -n "$PYTHON" ] || { echo "未找到 Python（需要 3.12）。可用 PYTHON=/path/to/python 指定。" >&2; exit 1; }

info "创建 Python 虚拟环境"
[ -d backend/.venv ] || "$PYTHON" -m venv backend/.venv
BACKEND_PY="$(venv_python backend/.venv)"
"$BACKEND_PY" -m pip install --upgrade pip -q
"$BACKEND_PY" -m pip install -r backend/requirements.txt -q

NEW_ENV=0
if [ ! -f backend/.env ]; then
    cp backend/.env.example backend/.env
    NEW_ENV=1
fi

command -v ffmpeg >/dev/null 2>&1 || warn "未找到 ffmpeg，音频转换与导出将不可用。请先安装（如 sudo apt install ffmpeg）。"

if command -v npm >/dev/null 2>&1; then
    info "构建 Web 客户端"
    (cd frontend && npm ci && npm run build)
else
    warn "未找到 Node.js，跳过 Web 客户端构建。"
fi

# 设置 backend/.env 中的一项：替换已有（含注释掉的）那一行，没有就追加
set_env_value() {
    "$BACKEND_PY" - "$ROOT/backend/.env" "$1" "$2" <<'PY'
import re, sys
from pathlib import Path
path, key, value = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
lines = path.read_text(encoding="utf-8").splitlines()
pattern = re.compile(rf"^\s*#?\s*{re.escape(key)}=")
for i, line in enumerate(lines):
    if pattern.match(line):
        lines[i] = f"{key}={value}"
        break
else:
    lines.append(f"{key}={value}")
path.write_text("\n".join(lines) + "\n", encoding="utf-8")
PY
}

if [ "$NEW_ENV" = 1 ]; then
    # 随机生成访问口令，避免不设口令或使用众所周知的默认值
    TOKEN="$("$BACKEND_PY" -c "import secrets; print(secrets.token_urlsafe(12))")"
    set_env_value APP_ACCESS_TOKEN "$TOKEN"
    warn "已生成 backend/.env，访问口令：$TOKEN（可在 backend/.env 的 APP_ACCESS_TOKEN 修改）"
fi

if [ "$WITH_ASR" = 1 ]; then
    # 自动质检的 ASR 回检：独立环境，CPU 版 PyTorch + FunASR，不改系统 Python。说明见 docs/engines/funasr.md
    ASR_DIR="${ASR_DIR:-$HOME/tts-models/funasr}"
    # uv 官方安装器默认放在 ~/.local/bin（旧版在 ~/.cargo/bin），未必在 PATH 中
    UV="$(command -v uv || true)"
    for cand in "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" "$HOME/.local/bin/uv.exe"; do
        [ -n "$UV" ] && break
        [ -x "$cand" ] && UV="$cand"
    done
    [ -n "$UV" ] || { echo "未找到 uv。请先安装（curl -LsSf https://astral.sh/uv/install.sh | sh），再重新运行本脚本。" >&2; exit 1; }

    info "安装 ASR 回检环境到 $ASR_DIR"
    mkdir -p "$ASR_DIR"
    ASR_DIR="$(cd "$ASR_DIR" && pwd)"
    [ -d "$ASR_DIR/.venv" ] || "$UV" venv --python 3.11 "$ASR_DIR/.venv"
    ASR_PY="$(venv_python "$ASR_DIR/.venv")"
    "$UV" pip install --python "$ASR_PY" torch torchaudio --index-url https://download.pytorch.org/whl/cpu
    "$UV" pip install --python "$ASR_PY" funasr

    info "下载识别模型 Paraformer-zh（约 1 GB）"
    # 与服务运行时的缓存位置一致
    MODELSCOPE_CACHE="$ASR_DIR/.modelscope" "$ASR_PY" -c \
        "from funasr import AutoModel; AutoModel(model='paraformer-zh', device='cpu', disable_update=True, disable_pbar=True)"

    # Git Bash 下把 /d/xxx 写成 D:/xxx，Windows 上的服务端才能识别
    ENV_ASR_DIR="$ASR_DIR"
    if command -v cygpath >/dev/null 2>&1; then ENV_ASR_DIR="$(cygpath -m "$ASR_DIR")"; fi
    set_env_value ASR_ENABLED true
    set_env_value ASR_DIR "$ENV_ASR_DIR"
    ok "已在 backend/.env 中启用 ASR 回检（ASR_DIR=$ENV_ASR_DIR）"
else
    printf '\033[90m未安装 ASR 回检（生成后显示「未回检」）。需要时运行 ./scripts/install.sh --with-asr\033[0m\n'
fi

ok "安装完成。运行 ./scripts/start.sh 启动服务。"
