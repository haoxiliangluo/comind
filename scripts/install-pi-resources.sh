#!/usr/bin/env bash
# 安装 CoMind 附带的 pi 资源：skills + MCP 桥接（委托给跨平台 install_pi_resources.py）。
#
# 用法：bash scripts/install-pi-resources.sh [APP_DIR]
#   APP_DIR 默认 ~/.comind/app（或 $SMM_APP_DIR）

set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
APP_DIR="${1:-${SMM_APP_DIR:-$HOME/.comind/app}}"
PY_SCRIPT="$SCRIPT_DIR/install_pi_resources.py"

warn() { echo -e "\033[1;33m[pi-resources]\033[0m $*" >&2; }

if [ ! -f "$PY_SCRIPT" ]; then
    warn "缺少 $PY_SCRIPT，跳过 pi 资源安装"
    exit 0
fi

if ! command -v python3 >/dev/null 2>&1; then
    warn "未找到 python3，跳过 skills/MCP 桥接注册（不影响主服务）"
    exit 0
fi

python3 "$PY_SCRIPT" "$APP_DIR"
