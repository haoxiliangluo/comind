#!/usr/bin/env bash
# CoMind 一键部署脚本（首次安装）
# 用法:
#   bash install.sh                       # 同目录有 latest.json / 发布包时
#   bash install.sh <包路径或URL>          # 显式指定发布包
# 语言: COMIND_LANG=zh 或 LANG=zh*（默认）中文输出；其他值英文输出
set -euo pipefail

# 双语输出：COMIND_LANG / LANG 为 zh* 取第一段（中文），否则第二段（英文）
L() {
    local lang_val="${COMIND_LANG:-${LANG:-zh}}"
    if [[ "$lang_val" == zh* ]]; then echo "$1"; else echo "$2"; fi
}
say() { echo -e "\033[1;32m[install]\033[0m $*"; }
warn() { echo -e "\033[1;33m[install] $(L 警告: Warning:)\033[0m $*"; }
die() { echo -e "\033[1;31m[install] $(L 错误: Error:)\033[0m $*" >&2; exit 1; }

if [ "$(id -u)" = "0" ] && [ -n "${SUDO_USER:-}" ] && [ "${SUDO_USER}" != "root" ]; then
    TARGET_USER="$SUDO_USER"
    TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
    [ -n "$TARGET_HOME" ] || TARGET_HOME="$HOME"
else
    TARGET_USER="${USER:-$(id -un)}"
    TARGET_HOME="$HOME"
fi

APP_DIR="$TARGET_HOME/.comind/app"
BACKUP_DIR="$TARGET_HOME/.comind/backup"
PORT="${SMM_PORT:-8789}"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

escape_sed() {
    printf '%s' "$1" | sed -e 's/[&|\\]/\\&/g'
}

parse_json_field() {
    local file="$1" key="$2"
    if command -v python3 >/dev/null 2>&1; then
        python3 - "$file" "$key" <<'PY' 2>/dev/null || true
import json, sys
with open(sys.argv[1], encoding="utf-8") as f:
    d = json.load(f)
v = d.get(sys.argv[2], "")
if v is not None:
    print(str(v))
PY
    else
        grep -o "\"$key\"[[:space:]]*:[[:space:]]*\"[^\"]*\"" "$file" | head -1 | sed -E 's/^"[^"]+"[[:space:]]*:[[:space:]]*"([^"]*)"$/\1/'
    fi
}

# ── 1. 定位发布包 ──
PKG="${1:-}"
PKG_FROM_LATEST=0
if [ -z "$PKG" ] && [ -f ./latest.json ]; then
    PKG="$(parse_json_field ./latest.json url)"
    [ -n "$PKG" ] && PKG_FROM_LATEST=1
fi
if [ -z "$PKG" ]; then
    LATEST_LOCAL="$(ls -t ./comind-*-linux-*.tar.gz 2>/dev/null | head -1 || true)"
    [ -n "$LATEST_LOCAL" ] && PKG="$LATEST_LOCAL"
fi
[ -n "$PKG" ] || die "$(L "找不到发布包：请传包路径/URL，或把 tar.gz + latest.json 放在本目录" "Package not found: pass a path/URL, or put tar.gz + latest.json in this directory")"

if [[ "$PKG" =~ ^https?:// ]]; then
    say "$(L "下载发布包:" "Downloading package:") $PKG"
    curl -fsSL -o "$TMP_DIR/pkg.tar.gz" "$PKG" || die "$(L "下载发布包失败" "Failed to download package")"
    PKG="$TMP_DIR/pkg.tar.gz"
elif [ ! -f "$PKG" ]; then
    die "$(L "文件不存在:" "File not found:") $PKG"
fi

# sha256 校验（仅当从当前目录 latest.json 解析包时强制校验）
if [ "$PKG_FROM_LATEST" = "1" ] && [ -f ./latest.json ]; then
    EXPECT="$(parse_json_field ./latest.json sha256)"
    if [ -n "$EXPECT" ]; then
        ACTUAL="$(sha256sum "$PKG" | awk '{print $1}')"
        [ "$EXPECT" = "$ACTUAL" ] || die "$(L "sha256 校验失败（期望 $EXPECT，实际 $ACTUAL）" "sha256 mismatch (expected $EXPECT, got $ACTUAL)")"
        say "$(L "sha256 校验通过" "sha256 verified")"
    fi
fi

# ── 2. 解压到 ~/.comind/app（先解到临时目录，失败可回滚旧版）──
mkdir -p "$TARGET_HOME/.comind" "$BACKUP_DIR"
STAGE_APP="$TARGET_HOME/.comind/app.new.$$"
rm -rf "$STAGE_APP"
mkdir -p "$STAGE_APP"
tar xzf "$PKG" -C "$STAGE_APP" --strip-components=1 || {
    rm -rf "$STAGE_APP"
    die "$(L "解压发布包失败" "Failed to extract package")"
}
chmod +x "$STAGE_APP/comind-server/comind-server" 2>/dev/null || true

BAK_PATH=""
if [ -d "$APP_DIR" ]; then
    if [ -f "$APP_DIR/VERSION" ]; then
        BAK_PATH="$BACKUP_DIR/app.$(date +%s)"
        mv "$APP_DIR" "$BAK_PATH"
        say "$(L "检测到旧版本，已备份 → $BAK_PATH" "Old version found, backed up → $BAK_PATH")"
    else
        rm -rf "$APP_DIR"
    fi
fi
if ! mv "$STAGE_APP" "$APP_DIR"; then
    [ -n "$BAK_PATH" ] && [ -d "$BAK_PATH" ] && mv "$BAK_PATH" "$APP_DIR" || true
    die "$(L "切换应用目录失败" "Failed to move staging dir into $APP_DIR")"
fi

VER="$(tr -d ' \r\n' < "$APP_DIR/VERSION" 2>/dev/null || echo '?')"
say "$(L "已安装版本 $VER → $APP_DIR" "Installed version $VER → $APP_DIR")"

# 脑图数据目录（程序外，升级不动）
mkdir -p "$TARGET_HOME/comind-maps"

# 分发源的 latest.json 放到 ~/.comind/（供 update.sh 对比版本）
if [ -f ./latest.json ]; then
    cp ./latest.json "$TARGET_HOME/.comind/latest.json"
    say "$(L "已保存更新源清单 → $TARGET_HOME/.comind/latest.json" "Update source saved → $TARGET_HOME/.comind/latest.json")"
fi

# ── 3. AI 助理运行时（pi，必要功能）：缺失则自动安装 ──
NODE_DIR="$TARGET_HOME/.node"
NPM_GLOBAL="$TARGET_HOME/.npm-global"
PI_PATH="$NPM_GLOBAL/bin/pi"
NODE_VER="v24.15.0"
NODE_MIN="20.10"   # pi 需要 Node ≥ 20.10（import attributes 语法）

case "$(uname -m)" in
    x86_64|amd64) NODE_ARCH="x64" ;;
    aarch64|arm64) NODE_ARCH="arm64" ;;
    *) die "$(L "不支持的 CPU 架构: $(uname -m)" "Unsupported CPU architecture: $(uname -m)")" ;;
esac

# 校验 node 版本 ≥ $NODE_MIN（返回 0 通过）。$1 = node 可执行路径
node_version_ok() {
    [ -x "$1" ] || return 1
    local ver maj min
    ver="$("$1" --version 2>/dev/null | sed 's/^v//')" || return 1
    maj="${ver%%.*}"
    min="${ver#*.}"; min="${min%%.*}"
    [ "${maj:-0}" -gt 20 ] || { [ "${maj:-0}" -eq 20 ] && [ "${min:-0}" -ge 10 ]; }
}

PI_BIN=""
if [ -x "$PI_PATH" ] && PATH="$NODE_DIR/bin:$PATH" "$PI_PATH" --version >/dev/null 2>&1; then
    PI_BIN="$PI_PATH"
    say "$(L "AI 助理运行时已就绪:" "AI assistant runtime ready:") $PI_BIN"
elif [ -x "$APP_DIR/smm-pi" ]; then
    PI_BIN="$APP_DIR/smm-pi"
    say "$(L "使用发布包内置 smm-pi 二进制（免 node）" "Using bundled smm-pi binary (no node needed)")"
else
    NODE_BIN=""
    if command -v node >/dev/null 2>&1 && node_version_ok "$(command -v node)"; then
        NODE_BIN="$(dirname "$(command -v node)")"
        say "$(L "使用系统 node" "Using system node") $(node --version)"
    elif command -v node >/dev/null 2>&1; then
        warn "$(L "系统 node $(node --version) 过旧（pi 需要 ≥ $NODE_MIN），忽略，改用下载版 node $NODE_VER" "System node $(node --version) too old (pi needs >= $NODE_MIN); ignoring, will download node $NODE_VER")"
    fi
    if [ -z "$NODE_BIN" ] && [ -x "$NODE_DIR/bin/node" ] && node_version_ok "$NODE_DIR/bin/node"; then
        NODE_BIN="$NODE_DIR/bin"
        say "$(L "使用 $NODE_DIR 已安装的 node" "Using node from $NODE_DIR") $("$NODE_DIR/bin/node" --version)"
    elif [ -z "$NODE_BIN" ] && [ -x "$NODE_DIR/bin/node" ]; then
        warn "$(L "$NODE_DIR 的 node 过旧，重新下载 $NODE_VER" "node in $NODE_DIR too old; re-downloading $NODE_VER")"
    fi
    if [ -z "$NODE_BIN" ]; then
        say "$(L "下载 node $NODE_VER（nodejs.org 公开源）..." "Downloading node $NODE_VER (from nodejs.org)...")"
        curl -fsSL -o "$TMP_DIR/node.tar.xz" "https://nodejs.org/dist/$NODE_VER/node-$NODE_VER-linux-$NODE_ARCH.tar.xz" || die "$(L "node 下载失败：目标机需能访问 nodejs.org" "node download failed: host needs access to nodejs.org")"
        mkdir -p "$NODE_DIR"
        tar xJf "$TMP_DIR/node.tar.xz" -C "$NODE_DIR" --strip-components=1
        NODE_BIN="$NODE_DIR/bin"
        say "$(L "node $NODE_VER 已装到 $NODE_DIR" "node $NODE_VER installed to $NODE_DIR")"
    fi
    say "$(L "npm 安装 @earendil-works/pi-coding-agent（npm registry）..." "Installing @earendil-works/pi-coding-agent via npm registry...")"
    export PATH="$NODE_BIN:$PATH"
    mkdir -p "$NPM_GLOBAL"
    "$NODE_BIN/npm" install -g --prefix "$NPM_GLOBAL" @earendil-works/pi-coding-agent || die "$(L "pi 安装失败：npm registry 需可达" "pi install failed: npm registry must be reachable")"
    PI_BIN="$PI_PATH"
fi
[ -x "$PI_BIN" ] || die "$(L "AI 助理运行时（pi）未就绪——这是必要功能，请检查网络后重跑本脚本" "AI assistant runtime (pi) not ready — required feature, check network and rerun")"

# pi 冒烟验证：--version 失败（node 过旧 SyntaxError 等）→ 明确报错退出非 0
PI_VER="$(PATH="$NODE_DIR/bin:$PATH" "$PI_BIN" --version 2>&1)" || die "$(L "pi 安装后无法运行（$PI_VER）。请检查 Node ≥ $NODE_MIN（当前 $("$NODE_DIR/bin/node" --version 2>/dev/null || node --version 2>/dev/null || echo '?')）。可用: bash install.sh 重跑" "pi installed but cannot run ($PI_VER). Check Node >= $NODE_MIN (current $("$NODE_DIR/bin/node" --version 2>/dev/null || node --version 2>/dev/null || echo '?')). Rerun: bash install.sh")"
say "$(L "AI 助理运行时就绪: pi" "AI assistant runtime ready: pi") $PI_VER（node: $("$NODE_DIR/bin/node" --version 2>/dev/null || node --version 2>/dev/null || echo '?')）"

# ── 3b. pi 资源：skills + MCP 桥接（幂等，重复执行不重复注册）──
if [ -f "$APP_DIR/scripts/install-pi-resources.sh" ]; then
    PI_CODING_AGENT_DIR="$TARGET_HOME/.comind/pi-agent" \
        bash "$APP_DIR/scripts/install-pi-resources.sh" "$APP_DIR" || warn "pi 资源安装失败（skills/MCP 桥接），不影响主服务"
fi

if [ "$(id -u)" = "0" ] && [ "$TARGET_USER" != "root" ]; then
    chown -R "$TARGET_USER:" "$TARGET_HOME/.comind" "$TARGET_HOME/comind-maps" 2>/dev/null || true
    [ -d "$NODE_DIR" ] && chown -R "$TARGET_USER:" "$NODE_DIR" 2>/dev/null || true
    [ -d "$NPM_GLOBAL" ] && chown -R "$TARGET_USER:" "$NPM_GLOBAL" 2>/dev/null || true
fi

# ── 4. 安装 systemd 守护 ──
SERVICE_TEMPLATE="$APP_DIR/comind.service"
ESC_HOME="$(escape_sed "$TARGET_HOME")"
ESC_USER="$(escape_sed "$TARGET_USER")"
if [ "$(id -u)" = "0" ]; then
    sed -e "s|%h|$ESC_HOME|g" -e "s|%USER%|$ESC_USER|g" -e "s|SMM_PORT=8789|SMM_PORT=$PORT|g" "$SERVICE_TEMPLATE" > /etc/systemd/system/comind.service
    systemctl daemon-reload
    systemctl enable --now comind.service
    say "$(L "已注册系统级 systemd 服务并启动" "System-level systemd service registered and started")"
else
    mkdir -p "$TARGET_HOME/.config/systemd/user"
    sed -e "s|%h|$ESC_HOME|g" -e "/^User=/d" -e "s|SMM_PORT=8789|SMM_PORT=$PORT|g" "$SERVICE_TEMPLATE" > "$TARGET_HOME/.config/systemd/user/comind.service"
    systemctl --user daemon-reload
    systemctl --user enable --now comind.service
    loginctl enable-linger "$USER" 2>/dev/null || true
    say "$(L "已注册用户级 systemd 服务并启动（enable-linger 保持后台运行）" "User-level systemd service registered and started (enable-linger keeps it running)")"
fi

IP="$(hostname -I 2>/dev/null | awk '{print $1}')"
say "$(L "部署完成 ✓  访问地址:" "Deployment complete ✓  Visit:") http://${IP:-localhost}:$PORT"
say "$(L "查看状态: systemctl status comind （用户级: systemctl --user status comind）" "Status: systemctl status comind (user-level: systemctl --user status comind)")"

# ── 5. 部署后自检：服务健康 + pi 运行时可用 ──
say "$(L "部署后自检（/api/keys + /api/health）..." "Post-deploy self-check (/api/keys + /api/health)...")"
UP=0
for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do
    if curl -fsS --max-time 2 "http://127.0.0.1:$PORT/api/keys" >/dev/null 2>&1; then
        UP=1
        break
    fi
    sleep 1
done
[ "$UP" = "1" ] || die "$(L "服务未就绪：curl http://127.0.0.1:$PORT/api/keys 不通。查看日志: journalctl --user -u comind -n 50（系统级: journalctl -u comind -n 50）" "Service not ready: curl http://127.0.0.1:$PORT/api/keys failed. Logs: journalctl --user -u comind -n 50 (system-level: journalctl -u comind -n 50)")"
HEALTH="$(curl -fsS --max-time 5 "http://127.0.0.1:$PORT/api/health" 2>/dev/null || echo '{}')"
HEALTH_OK="$(echo "$HEALTH" | grep -o '"ok": *[a-z]*' | head -1 | grep -o 'true' || true)"
if [ -z "$HEALTH_OK" ]; then
    die "$(L "AI 运行时自检失败：pi 不可用（$HEALTH）。查看日志: journalctl --user -u comind -n 50（系统级: journalctl -u comind -n 50）。常见原因: Node 版本过旧（需 ≥ $NODE_MIN）" "AI runtime self-check failed: pi unavailable ($HEALTH). Logs: journalctl --user -u comind -n 50 (system-level: journalctl -u comind -n 50). Common cause: Node too old (needs >= $NODE_MIN)")"
fi
say "$(L "自检通过 ✓ 服务健康 + AI 运行时（pi）可用" "Self-check passed ✓ service healthy + AI runtime (pi) available")"
