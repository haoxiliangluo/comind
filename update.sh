#!/usr/bin/env bash
# CoMind 一键更新脚本（在 ~/.comind/app 或任意目录运行）
# 流程: 拉 latest.json → 对比版本 → 下载 → 校验 sha256 → 备份旧版(保留1份) → 覆盖 → 重启 → 健康检查
# 用法: bash update.sh [--force]
# 语言: COMIND_LANG=zh 或 LANG=zh*（默认）中文输出；其他值英文输出
set -euo pipefail

# 双语输出：COMIND_LANG / LANG 为 zh* 取第一段（中文），否则第二段（英文）
L() {
    local lang_val="${COMIND_LANG:-${LANG:-zh}}"
    if [[ "$lang_val" == zh* ]]; then echo "$1"; else echo "$2"; fi
}
say() { echo -e "\033[1;32m[update]\033[0m $*"; }
warn() { echo -e "\033[1;33m[update] $(L 警告: Warning:)\033[0m $*"; }
die() { echo -e "\033[1;31m[update] $(L 错误: Error:)\033[0m $*" >&2; exit 1; }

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

APP_DIR="${SMM_APP_DIR:-$HOME/.comind/app}"
BACKUP_DIR="$HOME/.comind/backup"
PORT="${SMM_PORT:-8789}"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

# 解析参数：--force 强制同版本覆盖更新
FORCE=0
for arg in "$@"; do
    case "$arg" in
        --force|-f) FORCE=1 ;;
        *) die "$(L "未知参数: $arg（仅支持 --force）" "Unknown argument: $arg (only --force supported)")" ;;
    esac
done

[ -f "$APP_DIR/VERSION" ] || die "$(L "未找到 $APP_DIR/VERSION，请先运行 install.sh" "VERSION not found in $APP_DIR, run install.sh first")"
CUR="$(tr -d ' \r\n' < "$APP_DIR/VERSION")"

# ── 1. 获取 latest.json ──
BASE=""
LATEST_FILE="$TMP_DIR/latest.json"
if [ -n "${SMM_UPDATE_URL:-}" ]; then
    BASE="${SMM_UPDATE_URL%/}"
    say "$(L "更新源:" "Update source:") $BASE"
    curl -fsSL -o "$LATEST_FILE" "$BASE/latest.json" || die "$(L "拉取 latest.json 失败" "Failed to fetch latest.json")"
elif [ -f "$HOME/.comind/latest.json" ]; then
    cp "$HOME/.comind/latest.json" "$LATEST_FILE"
    BASE="$HOME/.comind"   # 本地目录分发：latest.json 的 url 相对 ~/.comind/ 解析
else
    die "$(L "未配置更新源：设置 SMM_UPDATE_URL 环境变量，或把 latest.json 放到 $HOME/.comind/" "No update source: set SMM_UPDATE_URL, or place latest.json in $HOME/.comind/")"
fi

NEW="$(parse_json_field "$LATEST_FILE" version)"
URL="$(parse_json_field "$LATEST_FILE" url)"
SHA="$(parse_json_field "$LATEST_FILE" sha256)"
[ -n "$NEW" ] || die "$(L "latest.json 格式异常（缺 version）" "latest.json malformed (missing version)")"
[ -n "$URL" ] || die "$(L "latest.json 格式异常（缺 url）" "latest.json malformed (missing url)")"
[ -n "$SHA" ] || die "$(L "latest.json 格式异常（缺 sha256）" "latest.json malformed (missing sha256)")"

if [ "$NEW" = "$CUR" ]; then
    if [ "$FORCE" = "1" ]; then
        say "$(L "版本相同 ($CUR)，--force 强制覆盖更新" "Same version ($CUR), --force reinstall")"
    else
        say "$(L "已是最新版本 ($CUR)，无需更新（同版本修复重发请用 bash update.sh --force）" "Already up to date ($CUR). For same-version hotfix reinstall: bash update.sh --force")"
        exit 0
    fi
fi

# ── 2. 下载 ──
case "$URL" in
    http://*|https://*) PKG_URL="$URL" ;;
    /*) PKG_URL="$URL" ;;          # 已是绝对路径（本地文件分发）
    *) PKG_URL="$BASE/$URL" ;;
esac
PKG_TMP="$TMP_DIR/update.tar.gz"
say "$(L "发现新版本 $CUR → $NEW" "Found new version $CUR → $NEW")"
say "$(L "下载:" "Downloading:") $PKG_URL"
if [[ "$PKG_URL" == http://* || "$PKG_URL" == https://* ]]; then
    curl -fsSL -o "$PKG_TMP" "$PKG_URL" || die "$(L "下载失败" "Download failed")"
else
    cp "$PKG_URL" "$PKG_TMP" || die "$(L "本地发布包不存在:" "Local package not found:") $PKG_URL"
fi

# ── 3. 校验 sha256 ──
ACT="$(sha256sum "$PKG_TMP" | awk '{print $1}')"
[ "$ACT" = "$SHA" ] || die "$(L "sha256 校验失败（期望 $SHA，实际 $ACT），已中止" "sha256 mismatch (expected $SHA, got $ACT), aborted")"
say "$(L "sha256 校验通过" "sha256 verified")"

# ── 4. 先解到临时目录验证，再原子替换（失败自动保留/恢复旧版）──
STAGE_APP="${APP_DIR}.new.$$"
rm -rf "$STAGE_APP"
mkdir -p "$STAGE_APP"
tar xzf "$PKG_TMP" -C "$STAGE_APP" --strip-components=1 || {
    rm -rf "$STAGE_APP"
    die "$(L "解压更新包失败，保留原版本" "Failed to extract update package; keeping existing version")"
}
[ -f "$STAGE_APP/VERSION" ] || {
    rm -rf "$STAGE_APP"
    die "$(L "更新包缺少 VERSION 文件，保留原版本" "Update package missing VERSION; keeping existing version")"
}
chmod +x "$STAGE_APP/comind-server/comind-server" 2>/dev/null || true

mkdir -p "$BACKUP_DIR"
rm -rf "$BACKUP_DIR/app.prev"
[ -d "$APP_DIR" ] && mv "$APP_DIR" "$BACKUP_DIR/app.prev"
if ! mv "$STAGE_APP" "$APP_DIR"; then
    [ -d "$BACKUP_DIR/app.prev" ] && mv "$BACKUP_DIR/app.prev" "$APP_DIR" || true
    die "$(L "替换目录失败，已回滚原版本" "Failed to swap app dir; restored previous version")"
fi

# ── 5. 重新生成 systemd 服务文件 ──
SYS_UNIT="/etc/systemd/system/comind.service"
USER_UNIT="$HOME/.config/systemd/user/comind.service"
UNIT_MODE=""
if [ -f "$SYS_UNIT" ]; then
    UNIT_MODE="system"
    if [ -w "$SYS_UNIT" ]; then
        SVC_USER="$(grep -E '^User=' "$SYS_UNIT" | head -1 | cut -d= -f2 || true)"
        SVC_USER="${SVC_USER:-${SUDO_USER:-$USER}}"
        SVC_HOME="$(getent passwd "$SVC_USER" | cut -d: -f6 || true)"
        SVC_HOME="${SVC_HOME:-$HOME}"
        ESC_HOME="$(escape_sed "$SVC_HOME")"
        ESC_USER="$(escape_sed "$SVC_USER")"
        sed -e "s|%h|$ESC_HOME|g" -e "s|%USER%|$ESC_USER|g" -e "s|SMM_PORT=8789|SMM_PORT=$PORT|g" "$APP_DIR/comind.service" > "$SYS_UNIT"
        systemctl daemon-reload
    else
        warn "$(L "无权更新 $SYS_UNIT，跳过服务文件覆写（可用 sudo 重跑）" "No write permission for $SYS_UNIT; skipped service unit update")"
    fi
elif [ -f "$USER_UNIT" ]; then
    UNIT_MODE="user"
    ESC_HOME="$(escape_sed "$HOME")"
    sed -e "s|%h|$ESC_HOME|g" -e "/^User=/d" -e "s|SMM_PORT=8789|SMM_PORT=$PORT|g" "$APP_DIR/comind.service" > "$USER_UNIT"
    systemctl --user daemon-reload
else
    warn "$(L "未找到 systemd 服务，请手动安装服务文件后重启" "systemd service not found, install service file and restart manually")"
fi

# ── 5b. pi 资源：skills + MCP 桥接（升级后补齐新技能/新桥，幂等）──
if [ -f "$APP_DIR/scripts/install-pi-resources.sh" ]; then
    bash "$APP_DIR/scripts/install-pi-resources.sh" "$APP_DIR" || warn "pi 资源安装失败（skills/MCP 桥接），不影响主服务"
fi

# ── 6. 重启 systemd 服务 + 健康检查 ──
if [ "$UNIT_MODE" = "system" ]; then
    systemctl restart comind
    ROLLBACK_CMD="systemctl stop comind && rm -rf $APP_DIR && mv $BACKUP_DIR/app.prev $APP_DIR && systemctl start comind"
elif [ "$UNIT_MODE" = "user" ]; then
    systemctl --user restart comind
    ROLLBACK_CMD="systemctl --user stop comind && rm -rf $APP_DIR && mv $BACKUP_DIR/app.prev $APP_DIR && systemctl --user start comind"
else
    warn "$(L "未找到 systemd 服务，请手动重启" "systemd service not found, restart manually")"
    exit 0
fi

UP=0
for i in 1 2 3 4 5 6 7 8 9 10; do
    if curl -fsS --max-time 2 "http://127.0.0.1:$PORT/api/version" >/dev/null 2>&1; then
        UP=1
        break
    fi
    sleep 1
done
if [ "$UP" != "1" ]; then
    warn "$(L "更新后健康检查未通过（http://127.0.0.1:$PORT/api/version），请检查日志或回滚：" "Post-update health check failed; check logs or rollback:")"
    warn "$ROLLBACK_CMD"
    exit 1
fi

say "$(L "已更新到 $NEW 并通过健康检查 ✓" "Updated to $NEW and passed health check ✓")"
say "$(L "回滚: $ROLLBACK_CMD" "Rollback: $ROLLBACK_CMD")"
