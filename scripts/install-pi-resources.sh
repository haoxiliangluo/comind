#!/usr/bin/env bash
# 安装 CoMind 附带的 pi 资源：skills + MCP 桥接。
#
# 为什么单独一个脚本：install.sh（首装）和 update.sh（升级）都要做同样的事，
# 逻辑集中在这里，两边各调一次即可。幂等：重复执行不会产生重复条目/目录。
#
# 用法：bash scripts/install-pi-resources.sh [APP_DIR]
#   APP_DIR 默认 ~/.comind/app（发布包解压目录）

set -uo pipefail

APP_DIR="${1:-${SMM_APP_DIR:-$HOME/.comind/app}}"
PI_AGENT_DIR="${PI_CODING_AGENT_DIR:-$HOME/.comind/pi-agent}"

say() { echo -e "\033[1;32m[pi-resources]\033[0m $*"; }
warn() { echo -e "\033[1;33m[pi-resources]\033[0m $*"; }

[ -d "$APP_DIR" ] || { warn "APP_DIR 不存在，跳过：$APP_DIR"; exit 0; }
mkdir -p "$PI_AGENT_DIR/skills"

# ── 1. skills：仓库里的 skills/* 复制到 pi 的 agent 目录 ──
SKILL_COUNT=0
if [ -d "$APP_DIR/skills" ]; then
  for src in "$APP_DIR"/skills/*/; do
    [ -f "${src}SKILL.md" ] || continue
    name="$(basename "$src")"
    dest="$PI_AGENT_DIR/skills/$name"
    rm -rf "$dest"
    cp -r "$src" "$dest"
    SKILL_COUNT=$((SKILL_COUNT + 1))
  done
fi
[ "$SKILL_COUNT" -gt 0 ] && say "已安装 $SKILL_COUNT 个 skill → $PI_AGENT_DIR/skills"

# ── 2. MCP 桥接：把 comind / codex / agy 注册进 mcp.json ──
# 只注册存在的桥；已存在的 server 保留用户改过的 timeout/env，不覆盖。
MCP_DIR="$APP_DIR/mcp"
if [ -d "$MCP_DIR" ] && command -v python3 >/dev/null 2>&1; then
  python3 - "$PI_AGENT_DIR" "$MCP_DIR" <<'PY'
import json, os, sys

agent_dir, mcp_dir = sys.argv[1], sys.argv[2]
path = os.path.join(agent_dir, "mcp.json")

cfg = {}
if os.path.isfile(path):
    try:
        cfg = json.load(open(path, encoding="utf-8")) or {}
    except Exception:
        cfg = {}
servers = cfg.setdefault("mcpServers", {})

# server 名 → (脚本名, 描述)
BRIDGES = {
    "codex": ("codex_bridge.py", "本机 Codex 桥接：把结构化 brief 交给更强的模型处理（长任务）"),
    "agy": ("agy_bridge.py", "本机 Antigravity（agy / Gemini 系）桥接（长任务）"),
    # 注意：comind_mcp.py 不注册给 pi —— pi 侧已有原生脑图工具，
    # 再接一遍会重复出两套。它是给 Codex/agy/Claude 这类外部客户端用的。
}

added = []
for name, (script, desc) in BRIDGES.items():
    script_path = os.path.join(mcp_dir, script)
    if not os.path.isfile(script_path):
        continue
    entry = servers.get(name) or {}
    entry.setdefault("command", "python3")
    entry.setdefault("args", [script_path])
    entry.setdefault("timeout", 1800)      # pi 默认 60s，长任务会被截断
    entry.setdefault("description", desc)
    # 已存在则不覆盖用户可能改过的值，只补缺字段
    servers[name] = entry
    added.append(name)

os.makedirs(agent_dir, exist_ok=True)
json.dump(cfg, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print("MCP 已注册: " + (", ".join(added) if added else "（无可用桥脚本）"))
PY
fi

exit 0
