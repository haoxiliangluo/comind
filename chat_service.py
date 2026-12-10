"""Chat session manager for simple-mind-map — bridges FastAPI ↔ pi RPC subprocesses.

Also hosts mind-map state sync / diff / apply logic used by the pi extension
tools (get_mindmap, get_mindmap_diff, update_mindmap).
"""

from __future__ import annotations

import asyncio
import base64
import copy
import hashlib
import json
import logging
import os
import re
import signal
import struct
import subprocess
import sys
import threading
import time
import uuid
import shutil
import tempfile
import urllib.request
from collections import deque
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from queue import Empty, Queue
from typing import Callable, Iterator
from urllib.parse import urlparse

logger = logging.getLogger(__name__)

# PyInstaller 打包后：资源（pi-ext 等）在 _MEIPASS 只读解压目录，可写数据挪到 ~/.comind
if getattr(sys, "frozen", False):
    _RES_DIR = Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
else:
    _RES_DIR = Path(__file__).resolve().parent


def _first_writable_dir(candidates: list[Path]) -> Path:
    for candidate in candidates:
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            probe = candidate / ".write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return candidate
        except OSError:
            continue
    return candidates[-1]


def _default_data_dir() -> Path:
    explicit = os.environ.get("SMM_DATA_DIR")
    if explicit:
        return Path(explicit)
    if os.name == "nt":
        candidates = []
        if os.environ.get("LOCALAPPDATA"):
            candidates.append(Path(os.environ["LOCALAPPDATA"]) / "CoMind")
        candidates.append(Path.home() / ".comind")
        candidates.append(Path(tempfile.gettempdir()) / "CoMind")
        return _first_writable_dir(candidates)
    return Path.home() / ".comind"


_DATA_DIR = _default_data_dir()


def _default_pi_bin() -> str:
    """发布包可选内置 smm-pi 独立二进制（免 node）；否则回退环境变量/家目录 pi。"""
    if getattr(sys, "frozen", False):
        for name in ("smm-pi.cmd", "smm-pi.exe", "smm-pi.ps1", "smm-pi"):
            cand = Path(sys.executable).parent / name
            if cand.exists():
                return str(cand)
    local_bin = _DATA_DIR / "pi-runtime" / "node_modules" / ".bin"
    for name in ("pi.cmd", "pi.exe", "pi.ps1", "pi"):
        cand = local_bin / name
        if cand.exists():
            return str(cand)
    found = shutil.which("pi")
    if found:
        return found
    if os.name == "nt":
        appdata = os.environ.get("APPDATA")
        if appdata:
            npm_dir = Path(appdata) / "npm"
            for name in ("pi.cmd", "pi.ps1", "pi.exe", "pi"):
                cand = npm_dir / name
                if cand.exists():
                    return str(cand)
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
            if base:
                node_dir = Path(base) / "nodejs"
                for name in ("pi.cmd", "pi.ps1", "pi.exe", "pi"):
                    cand = node_dir / name
                    if cand.exists():
                        return str(cand)
    return os.path.expanduser("~/.npm-global/bin/pi")


def _resolve_pi_launch() -> tuple[list[str], bool]:
    """解析 pi 启动方式，返回 (启动前缀参数, 是否需经 cmd.exe 中转)。

    Windows 打包版优先直连内置 node.exe + cli.js：
    - 参数走 CreateProcessW 宽字符通道，无 OEM 代码页转换，
      --append-system-prompt 中文在非中文系统上也不会变问号；
    - kill() 直杀 node 本体，不存在 cmd.exe 外壳死后子进程残留。
    """
    if getattr(sys, "frozen", False) and os.name == "nt":
        exe_dir = Path(sys.executable).parent
        node_exe = exe_dir / "n" / "node.exe"
        cli_js = exe_dir / "p" / "a" / "dist" / "cli.js"
        if node_exe.exists() and cli_js.exists():
            return [str(node_exe), str(cli_js)], False
        for name in ("smm-pi.cmd", "smm-pi.exe", "smm-pi.ps1"):
            cand = exe_dir / name
            if cand.exists():
                return [str(cand)], True
    bin_path = os.environ.get("PI_BIN") or _default_pi_bin()
    if os.name == "nt" and bin_path.lower().endswith((".cmd", ".ps1", ".bat")):
        return [bin_path], True
    return [bin_path], False


PI_LAUNCH, PI_NEEDS_SHELL = _resolve_pi_launch()
BASE_DIR = _RES_DIR
EXT_PATH = BASE_DIR / "pi-ext" / "mindmap-tools.ts"
PROMPT_PATH = BASE_DIR / "pi-ext" / "system-prompt.md"
SESSION_DIR = Path(os.environ.get("SMM_CHAT_SESSION_DIR") or (_DATA_DIR / "chat-sessions"))
MAPPING_PATH = SESSION_DIR / "mapping.json"
# 前端可写的 provider key 存储（本机私有；打包模式放 ~/.comind/private，升级不丢）
KEYS_PATH = Path(os.environ.get("SMM_KEYS_PATH") or (_DATA_DIR / "private" / "keys.json"))
MODELS_PATH = SESSION_DIR / "models.json"
# 思考等级锁定：全局默认等级（独立文件，与服务端 per-map 模型偏好解耦）。
# 锁定后所有新 spawn 的 pi 会话（新建脑图、新分支会话、重启/驱逐后重建）都用
# 它作为 --thinking 值，替代硬编码的 max；未锁定时仍用 DEFAULT_THINKING_LEVEL。
THINKING_LOCK_PATH = SESSION_DIR / "thinking_lock.json"
DEFAULT_THINKING_LEVEL = "max"
UISTATE_PATH = SESSION_DIR / "uistate.json"
MAX_SESSIONS = 5
IDLE_TIMEOUT = 1800  # 30 min
PROJECT_CWD = os.environ.get("SMM_MAP_DIR") or os.path.expanduser("~/comind-maps")


def check_runtime() -> dict:
    """部署自检：pi 运行时是否可用（node 版本 / pi 二进制 / 能否 --version）。

    用于 install.sh 部署后冒烟 + 前端区分「key 未配置」vs「AI 运行时异常」。
    返回：
      {ok: bool, pi: str, node: str, error: str}
    - ok=False 时 error 含可读原因（node 缺失 / pi 崩溃 stderr / 超时）
    """
    result = {"ok": True, "pi": "", "node": "", "error": ""}
    pi_cmd = list(PI_LAUNCH) if PI_LAUNCH else []
    pi_bin = pi_cmd[0] if pi_cmd else ""
    result["pi"] = pi_bin
    win_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    # node 版本（PATH 里的，pi 实际用它跑）
    node_ver = ""
    try:
        node_kw = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace", "timeout": 5}
        if win_flags:
            node_kw["creationflags"] = win_flags
        r = subprocess.run(["node", "--version"], **node_kw)
        node_ver = (r.stdout or r.stderr or "").strip()
    except Exception:
        node_ver = ""
    result["node"] = node_ver
    # pi --version 冒烟（node <20.10 时 import attributes 直接 SyntaxError，这里能抓到）
    if not pi_cmd:
        result["ok"] = False
        result["error"] = "未找到 pi 二进制（PI_LAUNCH 为空）"
        return result
    try:
        full_cmd = pi_cmd + ["--version"]
        pi_kw = {
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": 10,
            "env": {**os.environ, **PROVIDER_KEYS},
        }
        if os.name == "nt" and PI_NEEDS_SHELL:
            r = subprocess.run(subprocess.list2cmdline(full_cmd), shell=True, **pi_kw)
        else:
            if win_flags:
                pi_kw["creationflags"] = win_flags
            r = subprocess.run(full_cmd, **pi_kw)
        out = (r.stdout or "").strip()
        err = (r.stderr or "").strip()
        if r.returncode == 0 and out:
            result["pi"] = pi_bin + " " + out
            return result
        result["ok"] = False
        detail = err or out or f"exit code {r.returncode}"
        # node 太旧时的典型错误：SyntaxError: Unexpected token 'with'
        if node_ver and ("SyntaxError" in detail or "Unexpected token" in detail):
            result["error"] = f"pi 无法运行：{detail[:300]}（当前 node {node_ver}，pi 需要 Node ≥ 20.10）"
        else:
            result["error"] = f"pi 无法运行：{detail[:300]}"
        return result
    except subprocess.TimeoutExpired:
        result["ok"] = False
        result["error"] = "pi --version 超时（10s），运行时疑似卡死"
        return result
    except Exception as exc:
        result["ok"] = False
        result["error"] = f"pi 启动检查异常：{exc}"
        return result


def _background_text(map_key: str) -> str:
    """读取该脑图的背景文件内容（不存在返回空串）。

    路径约定与 backend.py 的 _background_path 一致：
    ~/comind-maps/backgrounds/<去掉.smm.json后缀>.md
    """
    base = map_key[:-9] if map_key.endswith(".smm.json") else map_key.rsplit(".", 1)[0]
    bpath = Path(PROJECT_CWD) / "backgrounds" / (base + ".md")
    try:
        if bpath.is_file():
            return bpath.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return ""


def _display_label(label: str, max_len: int = 20) -> str:
    """给用户 UI 看的分支名：前 max_len 个字符，超出加省略号。

    与 _branch_label（给 AI system prompt 的完整名）分开：AI 需要全名
    理解上下文，用户界面显示适度短标签。默认 20 字（2026-08-05 从 5 提上来：
    5 字太短，"ART Hook" 都被砍成 "ART H…"；超长标题由前端 CSS
    max-width 140px + ellipsis 兜底截断，双保险）。
    """
    if not label:
        return label
    if len(label) <= max_len:
        return label
    return label[:max_len] + "…"


# 磁盘脑图文件的 uid→label 索引缓存：map_key → (mtime, size, {uid: label})。
# _branch_label/_branch_deleted 磁盘优先都要全量读脑图文件建索引——session 多时
# 每个分支 session 各读一遍 = 平方级开销（问题汇总 152 session，all_sessions
# 实测 3.4s，420 次全量读 836KB 文件）。文件未变则 O(1) 复用，一次读取服务所有分支。
_BRANCH_LABEL_CACHE: dict[str, tuple[float, int, dict[str, str]]] = {}


def _branch_index(map_key: str) -> dict[str, str]:
    """读取磁盘脑图文件的 uid→label 索引（按 mtime/size 缓存）。

    磁盘权威优先：用户手动编辑/AI 改图最终都落盘。文件 mtime/size 变化
    才重读重解析；未变直接返回缓存。文件不存在/解析失败返回空 dict。
    """
    fpath = Path(PROJECT_CWD) / map_key
    if not (map_key.endswith(".smm.json") and fpath.is_file()):
        return {}
    try:
        st = fpath.stat()
        cached = _BRANCH_LABEL_CACHE.get(map_key)
        if cached and cached[0] == st.st_mtime and cached[1] == st.st_size:
            return cached[2]
        doc = json.loads(fpath.read_text(encoding="utf-8"))
        md = doc.get("mindMapData") or {}
        root = _state_root(md)
        idx = _index_by_uid(root) if isinstance(root, dict) else {}
        labels = {}
        for uid, node in idx.items():
            if isinstance(node, dict) and isinstance(node.get("data"), dict):
                labels[uid] = _strip_html(node["data"].get("text", ""))
        _BRANCH_LABEL_CACHE[map_key] = (st.st_mtime, st.st_size, labels)
        return labels
    except Exception:
        return {}


def _branch_label(map_key: str, branch_uid: str, state: dict | None = None, lang: str = "zh") -> str:
    """取分支根节点的文本标签，用于注入 system prompt 分支职责说明。

    磁盘优先（用户手动编辑/AI 改图最终都落盘，磁盘是权威；_map_state
    快照只在 sync/apply 时更新，会过期；磁盘读取走 _branch_index mtime
    缓存，session 多时不重复全量读），state 兜底（覆盖磁盘上还不存在
    的新节点——用户在 UI 新建未保存）。两处都找不到 = 分支节点已被删除，
    返回「已删除」标记（按 lang 中英文），不再显示 uid 本身；
    节点存在但文本为空时仍退回 uid（罕见，保留可追踪性）。
    """
    found = False
    try:
        # 磁盘优先（mtime 缓存索引，不重复全量读）
        labels = _branch_index(map_key)
        if branch_uid in labels:
            found = True
            t = labels.get(branch_uid, "")
            if t:
                return t[:40]
        # state 兜底
        if state:
            root = _state_root(state)
            if isinstance(root, dict):
                idx = _index_by_uid(root)
                node = idx.get(branch_uid)
                if node and isinstance(node.get("data"), dict):
                    found = True
                    t = _strip_html(node["data"].get("text", ""))
                    if t:
                        return t[:40]
    except Exception:
        pass
    if not found:
        return "Deleted" if (lang or "").startswith("en") else "已删除"
    return branch_uid


def _branch_deleted(map_key: str, branch_uid: str, state: dict | None = None) -> bool:
    """分支节点是否已被删除（磁盘 + _map_state 都找不到）。

    与 _branch_label 的查找范围一致，但返回布尔标记而不是本地化文本——
    UI 文案由前端 I18N 字典翻译（项目习惯），后端只负责给标记。
    """
    try:
        # 磁盘优先（mtime 缓存索引，不重复全量读）
        if branch_uid in _branch_index(map_key):
            return False
        # state 兜底
        if state:
            root = _state_root(state)
            if isinstance(root, dict) and branch_uid in _index_by_uid(root):
                return False
    except Exception:
        pass
    return True


# provider id → 环境变量名（也用作 private/keys.json 的键名）
# 包含 pi agent 支持的所有 API key 类型的 provider
PROVIDER_ENV = {
    "deepseek": "DEEPSEEK_API_KEY",
    "moonshotai-cn": "MOONSHOT_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "google": "GEMINI_API_KEY",
    "xai": "XAI_API_KEY",
    "openrouter": "OPENROUTER_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "groq": "GROQ_API_KEY",
    "fireworks": "FIREWORKS_API_KEY",
    "together": "TOGETHER_API_KEY",
    "kimi-coding": "KIMI_API_KEY",
    "awsomeai": "AWSOMEAI_API_KEY",
    "ark": "ARK_API_KEY",
}


def _load_provider_keys() -> dict:
    """Read provider API keys. Never logged.

    读取优先级（从高到低）——本地私人工具，前端明确设置的 key 最优先：
    1. private/keys.json（前端「模型设置」写入，本机私有、git ignore）
    2. 环境变量（部署/进程级配置）
    """
    keys = {env_var: "" for env_var in PROVIDER_ENV.values()}
    # ① private/keys.json（前端可改，最优先）
    try:
        if KEYS_PATH.is_file():
            stored = json.loads(KEYS_PATH.read_text(encoding="utf-8")) or {}
            if isinstance(stored, dict):
                for k in keys:
                    if not keys[k] and stored.get(k):
                        keys[k] = str(stored[k]).strip()
    except Exception:
        pass
    # ② 环境变量（部署级配置兜底）
    for k in keys:
        if not keys[k]:
            keys[k] = os.environ.get(k, "")
    return {k: v for k, v in keys.items() if v}


def save_key(provider: str, key: str | None) -> None:
    """把某个 provider 的 key 写入 private/keys.json（chmod 600）。

    key 为空/None 表示清除。文件格式：{"DEEPSEEK_API_KEY": "...", ...}
    """
    env_var = PROVIDER_ENV.get(provider)
    if not env_var:
        raise ValueError(f"未知 provider: {provider}")
    stored = {}
    try:
        if KEYS_PATH.is_file():
            stored = json.loads(KEYS_PATH.read_text(encoding="utf-8")) or {}
    except Exception:
        pass
    if not isinstance(stored, dict):
        stored = {}
    if key:
        stored[env_var] = str(key).strip()
    else:
        stored.pop(env_var, None)
    KEYS_PATH.parent.mkdir(parents=True, exist_ok=True)
    KEYS_PATH.write_text(json.dumps(stored, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(KEYS_PATH, 0o600)
    except OSError:
        pass


def reload_keys() -> dict:
    """重新从磁盘加载 provider keys（前端保存 key 后调用）。

    返回更新后的完整 key 表（不含空值）。
    """
    global PROVIDER_KEYS
    PROVIDER_KEYS = _load_provider_keys()
    return dict(PROVIDER_KEYS)


PROVIDER_KEYS = _load_provider_keys()


_PROXY_ENV_NAMES = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)


def _env_flag_enabled(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def _is_loopback_blackhole_proxy(value: str) -> bool:
    try:
        parsed = urlparse(value)
        host = (parsed.hostname or "").lower()
        return host in {"127.0.0.1", "localhost", "::1"} and parsed.port in {0, 9}
    except ValueError:
        return False


# API 域名直连白名单：实测 DeepSeek API 直连 0.59s、走本地代理 1.42s，
# 且代理链路的长连接经常被中间层重置（ECONNRESET / UND_ERR_SOCKET），
# 表现就是聊天里莫名其妙「超时」，重试 3 次也救不回来。
# 这些域名都支持国内直连，绕代理既快又稳；其他外网请求（web_fetch 等）仍走代理。
_DIRECT_HOSTS = ("api.deepseek.com", ".deepseek.com")


def _sanitize_pi_proxy_env(env: dict[str, str]) -> None:
    """Avoid passing disabled placeholder proxies to pi's EnvHttpProxyAgent."""
    if _env_flag_enabled(env.get("SMM_PI_USE_SYSTEM_PROXY")):
        return
    removed = []
    for name in _PROXY_ENV_NAMES:
        value = env.get(name)
        if value and _is_loopback_blackhole_proxy(value):
            env.pop(name, None)
            removed.append(name)
    if removed:
        logger.info("Ignoring disabled proxy env for pi: %s", ", ".join(sorted(set(removed))))
    # 不论代理开没开，都把 API 域名加进 NO_PROXY（直连）
    current = env.get("NO_PROXY") or env.get("no_proxy") or ""
    missing = [h for h in _DIRECT_HOSTS if h not in current]
    if missing:
        merged = ",".join([p for p in [current, *missing] if p])
        env["NO_PROXY"] = merged
        env["no_proxy"] = merged
        logger.info("pi NO_PROXY += %s (API 直连)", ", ".join(missing))


def _redact_diagnostic(message: str) -> str:
    """Remove locally configured secrets before logging pi diagnostics."""
    clean = message
    for secret in PROVIDER_KEYS.values():
        if secret and len(secret) >= 8:
            clean = clean.replace(secret, "[redacted]")
    clean = re.sub(r"sk-[A-Za-z0-9_\-]{10,}", "sk-[redacted]", clean)
    clean = re.sub(r"(?i)(api[_-]?key=)[^\s&]+", r"\1[redacted]", clean)
    return clean


def safe_key_slug(map_key: str) -> str:
    """Filesystem-safe slug for a map key (session file naming).

    ⚠️ 必须保留中文等 Unicode 字符！旧实现 `re.sub(r"[^A-Za-z0-9_.-]+", "_", ...)`
    把所有中文替换成下划线，导致「comind正式版管理.smm.json」和「comind项目.smm.json」
    slug 碰撞成同一个 `comind_.smm.json` → list_sessions 的 glob 把不同脑图的
    session 文件混在一起（跨脑图串台 bug，2026-08-08 修复）。
    现在只替换路径分隔符、控制字符和 Windows 非法字符，中文原样保留。
    """
    return re.sub(r'[/\\:*?"<>|\x00-\x1f]+', "_", map_key)


def _new_session_filename(map_key: str, branch_uid: str = "") -> str:
    now = datetime.now(timezone.utc)
    stamp = now.strftime("%Y-%m-%dT%H-%M-%S") + f"-{now.microsecond // 1000:03d}Z"
    slug = safe_key_slug(map_key)
    if branch_uid:
        # 分支 session 文件带分支标识，避免与 root 会话混淆；root 保持原名（兼容旧数据）
        branch_slug = safe_key_slug(branch_uid)[:8]
        return f"{slug}__{branch_slug}__{stamp}.jsonl"
    return f"{slug}__{stamp}.jsonl"


def _is_valid_pi_session_file(path: Path) -> bool:
    """Return True when an existing jsonl file looks loadable by pi."""
    try:
        if not path.is_file():
            return False
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                first = json.loads(line)
                return first.get("type") == "session" and int(first.get("version", 0)) >= 3
    except Exception:
        return False
    return False


# ─── 交接包（brief）与回执（receipt）───────────────────────────────────────
# 设计依据：助理之间只交接「问题/卡点/排查方向」，不交接上下文。
# 发起方必须填结构化字段（不是自由文本），目标助理必须回结构化回执——
# 这两条是**协议层硬约束**，不靠 prompt 软约定。
BRIEF_FIELDS = ("goal", "tried", "blocker", "evidence", "ask")
BRIEF_LABELS = {
    "goal": "目标",
    "tried": "已试过",
    "blocker": "卡在哪",
    "evidence": "证据",
    "ask": "要你做什么",
}
BRIEF_MAX_CHARS = 6000
RECEIPT_FIELDS = ("status", "summary", "changes", "evidence", "open_questions")
RECEIPT_STATUSES = ("ok", "blocked", "partial")
MAX_CALL_DEPTH = 3      # 嵌套委派层数（A→B→C→D 之后拒绝）
MAX_CALL_HOPS = 6       # 单链累计委派次数（按 trace 计数，抓同层扇出/往返刷屏）
MIN_CHILD_TIMEOUT = 15.0  # 剩余预算低于此值直接拒派，防父超时后子任务继续改图
MAX_REPLY_CHARS = 4000   # 回灌给上游的正文上限（否则会把 receipt 挤出传输预算）
MAX_RECEIPT_CHARS = 4000  # 回执正文上限（超出说明它在倒数据，不当回执）
COLD_START_GRACE = 20.0  # 未见过 agent_start 前，最多等这么久才允许判定完成（冷启动 >5s 很常见）
# trace_id → 该链上已发生的委派次数。按 trace 共享计数，
# 否则 A→B、A→C、A→B… 这种同层扇出每次 parent 都是 A（hops 恒为 0），永远拦不住。
_TRACE_HOPS: dict[str, int] = {}
_TRACE_LOCK = threading.Lock()


def format_brief(brief: dict) -> str:
    """把结构化交接包渲染成固定五段提示（内部助理与外部 MCP 共用同一份模板）。"""
    lines = []
    for k in BRIEF_FIELDS:
        val = str((brief or {}).get(k) or "").strip()
        lines.append("【%s】%s" % (BRIEF_LABELS[k], val or "（未提供）"))
    lines.append(
        "\n交接约定：只给结论、证据和要对方做的事，不要索取或复述发起方的完整上下文。"
        "完成后必须在回复**末尾**附一个 JSON 回执块（单独代码块，别夹在正文里）：\n"
        '{"status":"ok|blocked|partial","summary":"一句话结论",'
        '"changes":["你实际改了什么"],"evidence":["关键证据/命令/文件:行"],'
        '"open_questions":["需要发起方确认的事"]}'
    )
    return "\n".join(lines)


def brief_chars(brief: dict) -> int:
    return sum(len(str((brief or {}).get(k) or "")) for k in BRIEF_FIELDS)


def extract_receipt(reply: str) -> tuple[dict | None, str]:
    """从回复**末尾**抓 JSON 回执：返回 (receipt, 去掉回执后的正文)。

    容忍两种写法：```json/```jsonc 围栏块、正文末尾的裸 JSON。
    防误吃：必须同时含 status 与 summary；且回执之后不能再有大量正文
    （否则那是正文里的示例代码块，不是回执）。抓不到返回 None，
    由调用方标 receipt_valid=False——不假装成功。
    """
    if not reply:
        return None, ""
    text = reply.strip()
    tail_allow = 200  # 回执之后允许的尾随字数（超过则判定为正文代码块）
    candidates: list[tuple[int, int, str]] = []  # (起始位置, 结束位置, JSON 文本)

    close = text.rfind("```")
    if close > 0:
        open_ = text.rfind("```", 0, close)
        if open_ != -1 and len(text) - (close + 3) <= tail_allow:
            inner = text[open_ + 3:close]
            first_line, _, rest = inner.partition("\n")
            tag = first_line.strip().lower()
            if tag.startswith("json"):          # json / jsonc / json5
                body = rest
            elif tag == "":                     # ``` 无语言标记
                body = inner
            else:
                body = None
            if body is not None:
                candidates.append((open_, close + 3, body.strip()))

    brace = text.rfind("{")
    if brace != -1 and len(text) - brace <= MAX_RECEIPT_CHARS + tail_allow:
        candidates.append((brace, len(text), text[brace:]))

    for start, end, body in candidates:
        try:
            obj = json.loads(body)
        except Exception:
            continue
        if not isinstance(obj, dict):
            continue
        # 必须同时有 status 与 summary——单有 status 的接口返回不该被当成回执
        if "summary" not in obj or "status" not in obj:
            continue
        receipt = {k: obj.get(k) for k in RECEIPT_FIELDS if k in obj}
        status = str(receipt.get("status") or "").strip().lower()
        # 未知状态不猜成 ok，降级为 partial
        receipt["status"] = status if status in RECEIPT_STATUSES else "partial"
        return receipt, (text[:start] + text[end:]).strip()
    return None, text


def new_call_ctx(timeout: float) -> dict:
    """根调用链上下文（外部 MCP 发起时没有上游，自己开一条）。"""
    tid = uuid.uuid4().hex[:12]
    with _TRACE_LOCK:
        _TRACE_HOPS[tid] = 0
    return {
        "trace_id": tid,
        "stack": [],
        "depth": 0,
        "hops": 0,
        "deadline_ts": time.time() + float(timeout or 300),
    }


def forget_trace(trace_id: str | None) -> None:
    """根调用链结束时清掉计数，避免 _TRACE_HOPS 常驻累积。"""
    if not trace_id:
        return
    with _TRACE_LOCK:
        _TRACE_HOPS.pop(trace_id, None)


def child_call_ctx(parent: dict | None, target_skey: str, timeout: float) -> dict:
    """派生下一跳的调用上下文：继承 trace_id / stack，累加 hops，收紧 deadline。

    hops 按 trace_id 全局累加：同层扇出（A→B、A→C…）与往返刷屏（A→B→A→B）
    都算进同一条链，否则每次 parent 都是 A、hops 恒为 0，永远触发不了上限。
    """
    if not parent:
        return new_call_ctx(timeout)
    stack = list(parent.get("stack") or [])
    deadline = min(
        float(parent.get("deadline_ts") or 0) or float("inf"),
        time.time() + float(timeout or 300),
    )
    tid = parent.get("trace_id") or uuid.uuid4().hex[:12]
    with _TRACE_LOCK:
        hops = _TRACE_HOPS.get(tid, int(parent.get("hops") or 0)) + 1
        _TRACE_HOPS[tid] = hops
    return {
        "trace_id": tid,
        "stack": stack + [target_skey],
        "depth": int(parent.get("depth") or 0) + 1,
        "hops": hops,
        "deadline_ts": deadline,
    }


def session_key(map_key: str, branch_uid: str = "") -> str:
    """多 agent 的会话键：map_key::branch_uid（root agent 的 branch_uid 为空串）。"""
    return f"{map_key}::{branch_uid}" if branch_uid else map_key


def split_session_key(key: str) -> tuple[str, str]:
    """把会话键拆回 (map_key, branch_uid)。兼容旧格式（无 :: 视为 root）。"""
    if "::" in key:
        m, b = key.rsplit("::", 1)
        return m, b
    return key, ""


def usage_from_session_file(path: str) -> dict:
    """从 pi 会话 jsonl 累加 usage（供非活跃会话的整图统计用）。

    每条 assistant message 带 usage：{input, output, cacheRead, cacheWrite,
    totalTokens, cost:{total}}——直接累加即可，与 get_session_stats 口径一致。
    """
    tok = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0}
    cost = 0.0
    if not path:
        return {"tokens": tok, "cost": cost}
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                # 绝大多数行（用户消息/工具结果）不含 usage，先字符串快筛再解析
                if '"usage"' not in line:
                    continue
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                msg = ev.get("message")
                u = msg.get("usage") if isinstance(msg, dict) else None
                if not isinstance(u, dict):
                    # compaction / branch summary 条目把 usage 放在顶层：
                    # 一次压缩要重读整个上下文（实测 pnc_nav input 896k），
                    # 漏了它就会比 RPC 的 get_session_stats 少一大块
                    u = ev.get("usage")
                if not isinstance(u, dict):
                    continue
                for k, src in (("input", "input"), ("output", "output"),
                               ("cacheRead", "cacheRead"), ("cacheWrite", "cacheWrite"),
                               ("total", "totalTokens")):
                    try:
                        tok[k] += int(u.get(src) or 0)
                    except (TypeError, ValueError):
                        pass
                c = u.get("cost")
                if isinstance(c, dict):
                    try:
                        cost += float(c.get("total") or 0)
                    except (TypeError, ValueError):
                        pass
    except OSError:
        pass
    return {"tokens": tok, "cost": cost}


def agent_handle(map_key: str, branch_uid: str) -> str:
    """给每个节点 AI 助理一个稳定短码（handle），供人引用和工具定位。

    branch_uid 是 UUID，人要念/要打都太重（“找到 ros 图里 xx 字段下的那个分支助理”）。
    handle 由 (map_key, branch_uid) 哈希得出，同一个分支永远一样，不随顺序/改名变。
    root 助理固定为 "root"。
    """
    if not branch_uid:
        return "root"
    digest = hashlib.sha1(f"{map_key}::{branch_uid}".encode("utf-8")).digest()
    n = int.from_bytes(digest[:8], "big")
    alphabet = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = ""
    for _ in range(5):
        out = alphabet[n % 36] + out
        n //= 36
    return out


def _put_queue(q, item, *, critical: bool = False) -> None:
    """Non-blocking enqueue; critical events (agent_end/mindmap_update/EOF) evict oldest if full."""
    if isinstance(q, _AsyncQueueBridge):
        q.put_nowait(item, critical=critical)
        return
    try:
        q.put_nowait(item)
    except Exception:
        if critical:
            try:
                q.get_nowait()
            except Exception:
                pass
            try:
                q.put_nowait(item)
            except Exception:
                pass


class _AsyncQueueBridge:
    """Thread-safe queue adapter for async SSE consumers (avoids pinning worker threads)."""

    def __init__(self, loop: asyncio.AbstractEventLoop, maxsize: int = 2500) -> None:
        self._loop = loop
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=maxsize)

    def put_nowait(self, item, critical: bool = False) -> None:
        if self._loop.is_closed():
            return

        def _push() -> None:
            if self.queue.full():
                if not critical:
                    return
                try:
                    self.queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            try:
                self.queue.put_nowait(item)
            except asyncio.QueueFull:
                pass

        try:
            self._loop.call_soon_threadsafe(_push)
        except RuntimeError:
            pass


class ChatSession:
    """Wraps one pi --mode rpc subprocess for a single (map, branch) pair."""

    def __init__(self, map_key: str, branch_uid: str = "", session_file: str | None = None, lang: str = "zh",
                 map_state: dict | None = None, thinking_level: str = DEFAULT_THINKING_LEVEL):
        self.map_key = map_key
        self.branch_uid = branch_uid or ""  # "" = root agent (full map)
        self.session_file = session_file
        self.lang = lang
        # spawn 时的 --thinking 值（来自思考等级锁定，未锁定 = 默认 max）
        self.thinking_level = thinking_level or DEFAULT_THINKING_LEVEL
        # manager._map_state 的引用（只读用，查分支名）；None 时 _branch_label 走磁盘兜底
        self._map_state = map_state
        # agent_end 时由宿主结算本轮回调（ChatSessionManager 注入）——轮次 diff 落盘
        # 挂这里，与"有没有 SSE 消费者"解耦，详见 finalize_turn 的说明
        self.on_agent_end: Callable[[], None] | None = None
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self._write_lock = threading.Lock()
        self.listeners: list = []
        # 进行中回合的事件缓冲：页面刷新/SSE 重连时重放，
        # 让前端恢复流式状态和已输出的内容。回合结束清空。
        self._buffer: deque[str] = deque(maxlen=2000)
        # 最近一次 mindmap_update 事件（AI 改图广播）。与 _buffer 不同：
        # _buffer 只缓存 pi 回合事件，mindmap_update 不进 _buffer；SSE 重连时
        # 若只重放 _buffer，重连窗口期的改图广播会永久丢失（前端画布不更新，
        # 直到手动刷新）。subscribe(replay=True) 时重放它兜底。
        self.last_map_event: str | None = None
        self.last_active = time.time()
        self._reader_thread: threading.Thread | None = None
        self._stderr_thread: threading.Thread | None = None
        self._alive = False
        self._in_turn = False  # True between agent_start and agent_end
        self._abort_requested = False  # True after abort() until agent_end/kill
        self._detached = False  # detach 后为 True：events 不再回写 mapping
        self._abort_gen = 0  # incremented on each abort; _force_kill only acts if unchanged
        self._shell_launch = False  # Windows 下经 cmd.exe 启动时 True（kill 需杀进程树）
        self._prompt_file: Path | None = None

    def spawn(self) -> None:
        SESSION_DIR.mkdir(parents=True, exist_ok=True)
        if not self.session_file:
            # Name the session file ourselves so history listing is a simple
            # glob per map key. pi creates the file at the given path.
            self.session_file = str(SESSION_DIR / _new_session_filename(self.map_key, self.branch_uid))
        env = dict(os.environ)
        env.update(PROVIDER_KEYS)
        # 脑图工具必须与浏览器连**同一个后端进程**：指向本进程自己（SMM_PORT），
        # 不再沿用外部 SMM_API_BASE —— 它历史上写死指向打包版 8789，而浏览器连的是
        # 本实例（8790），两个进程各有一份 _map_state：用户在画布上的编辑只会进
        # 8790 的内存，AI 却从 8789 的内存读 → 永远看不到用户新增/修改的节点
        # （磁盘文件是唯一共享真相，而写入路径按磁盘走，所以只有「AI 改 → 用户能看到」）。
        env["SMM_API_BASE"] = f"http://127.0.0.1:{os.environ.get('SMM_PORT') or '8789'}"
        env["MAP_KEY"] = self.map_key
        env["BRANCH_UID"] = self.branch_uid
        env.setdefault("PI_CODING_AGENT_DIR", str(_DATA_DIR / "pi-agent"))
        env.setdefault("PI_SKIP_VERSION_CHECK", "1")
        env.setdefault("PI_TELEMETRY", "0")
        _sanitize_pi_proxy_env(env)

        system_prompt = ""
        if PROMPT_PATH.is_file():
            system_prompt = PROMPT_PATH.read_text(encoding="utf-8")
        bg = _background_text(self.map_key)
        if bg:
            system_prompt += (
                "\n\n## 背景信息（已自动注入）\n\n"
                "下面是你所在脑图的背景信息（自动注入，无需调 get_background）：\n\n"
                + bg
                + "\n"
            )
        # 分支职责：绑定分支的 agent 只能读写自己的分支，root agent 管全图
        if self.branch_uid:
            state = (self._map_state or {}).get(self.map_key)
            branch_label = _branch_label(self.map_key, self.branch_uid, state, self.lang)
            system_prompt += (
                "\n\n## 你负责的分支（重要）\n\n"
                f"你绑定在脑图的分支「{branch_label}」（根节点 uid={self.branch_uid}）上工作。\n"
                "- **脑图读写范围（隔离边界）**：脑图数据只通过 get_mindmap / get_subtree / get_mindmap_diff / update_mindmap 等**脑图工具**访问，后端按你绑定的分支过滤——你调用它们只能看到/修改自己分支（分支根节点及其子孙），其他分支不可见；replace_mindmap 分支 agent 不可用；直接读脑图数据文件（.smm.json）不是正确用法，请走脑图工具。\n"
                "- **文件工具照常可用**：read / bash / write / edit 等文件工具与分支隔离无关——需要读代码、查资料、跑命令时正常使用（例如用户让你结合某项目代码分析时，直接去读那些代码文件）。脑图数据与本机文件是两回事。\n"
                "- **遇到分支外的脑图请求时（正确姿势）**：\n"
                "  1. 其他分支的脑图内容你调用脑图工具看不到，不要猜测或编造其他分支的节点；\n"
                "  2. 如果用户引用/提到的节点 uid 不在你分支内，get_subtree 会报错——那是别的分支的地盘；\n"
                "  3. **别急着把活推回给用户**：这类跨分支/跨图的活正是 ask_agent 的用途——先 list_agents 找到目标助理（跨图可传 map_key），再拿结构化交接包（goal/tried/blocker/evidence/ask）把活派过去，拿到回执（status/summary/changes/open_questions）后继续下一步。同一回合可多次调用，实现 A→B→A 多轮；\n"
                "  4. 交接包只给结论和卡点，**不要把你自己这轮对话的上下文整段倒过去**；对方也不需要读它。\n"
                "  5. 只有目标助理回报 blocked、或委派被 cycle_detected / depth_exceeded / deadline_exceeded 拒绝时，才向用户说明并建议找 root agent。\n"
            )
        else:
            system_prompt += (
                "\n\n## 你的职责范围（重要）\n\n"
                "你是 root agent，负责整张脑图。可以查看和修改任意节点。\n"
                "用户可能同时让多个分支 agent 在不同分支上并行工作；你负责全局统筹，\n"
                "改图时注意不要破坏其他分支的结构。\n"
            )
        # 界面语言：跟随前端语言，AI 助理用同一种语言回复
        system_prompt += (
            "\n\n## 界面语言\n\n"
            f"用户当前界面语言：{self.lang}（zh=中文，en=English）。"
            "请始终使用该语言回复用户；工具/API 内部文本可保持英文。\n"
        )

        # 工具白名单：分支 agent 与 root 一致，不做角色裁剪。
        # 分支隔离边界在后端 API 层（get_mindmap/subtree/diff/apply_ops 按
        # branch 过滤）——脑图数据只能经脑图工具读写；read/bash 等文件工具是
        # agent 的通用能力（读代码/跑命令），与脑图分支隔离无关，不能砍。
        # codemode：模型可写 JS 脚本批量调工具（pi 1.x 内置）。对脑图尤其值：
        # 一张大图的骨架动辄上万字符，脚本里先过滤/汇总再返回，比多次 tool call
        # 把全量结果回灌进上下文省一个量级。
        tools = ("read,grep,find,ls,write,edit,bash,codemode,"
                 "get_mindmap,get_mindmap_diff,get_subtree,get_background,"
                 "get_node_image,update_mindmap,replace_mindmap,web_fetch,"
                 # 跨图与横向编排：看可用图、看助理/读历史 + 委派给它们（后端做环检测/限深/超时传播）
                 "list_maps,list_agents,get_agent_history,ask_agent,"
                 # 协作台：建议/实现挂在具体问题节点下，总览算出来不存节点
                 "open_collab,append_collab,collab_overview")

        cmd = list(PI_LAUNCH) + [
            "--mode", "rpc",
            "--provider", "deepseek",
            # 必须与 ~/.comind/pi-agent/models-store.json 里的 model id 一致（deepseek-flash），
            # 否则 pi 1.x 会报 "Model not found ... Using custom model id"，
            # 拿不到该模型的 compat 配置（thinkingFormat=deepseek、reasoning_content 回传等）。
            "--model", "deepseek-flash",
            "--thinking", self.thinking_level,
            "-e", str(EXT_PATH),
            "--session-dir", str(SESSION_DIR),
            "--session", self.session_file,
            "--tools", tools,
        ]
        if system_prompt:
            # Windows 上 cmd.exe 命令行上限 8191 字符（且会解释 | < > & 换行）；
            # Linux 上也能避免超长 prompt 暴露在 ps 命令行。pi --append-system-prompt 支持传文件路径。
            try:
                prompt_path = Path(self.session_file).with_suffix(".prompt.md")
                prompt_path.write_text(system_prompt, encoding="utf-8")
                self._prompt_file = prompt_path
                cmd += ["--append-system-prompt", str(prompt_path)]
            except OSError:
                cmd += ["--append-system-prompt", system_prompt]

        popen_kwargs = {
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "env": env,
            "cwd": PROJECT_CWD,
        }
        self._shell_launch = os.name == "nt" and PI_NEEDS_SHELL
        if self._shell_launch:
            self.proc = subprocess.Popen(subprocess.list2cmdline(cmd), shell=True, **popen_kwargs)
        else:
            popen_kwargs = dict(popen_kwargs)
            if os.name == "nt":
                # 打包版 --noconsole 下避免弹出黑色控制台窗口
                popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            else:
                # 独立进程组：kill() 时连同 bash 子进程一起清理，防孤儿占住管道
                popen_kwargs["start_new_session"] = True
            self.proc = subprocess.Popen(cmd, **popen_kwargs)
        self._alive = True
        self._reader_thread = threading.Thread(
            target=self._read_stdout, daemon=True, name=f"pi-reader-{self.map_key}"
        )
        self._reader_thread.start()
        self._stderr_thread = threading.Thread(
            target=self._read_stderr, daemon=True, name=f"pi-stderr-{self.map_key}"
        )
        self._stderr_thread.start()

    def _read_stdout(self) -> None:
        proc = self.proc
        if not proc or not proc.stdout:
            return
        try:
            while self._alive and proc.poll() is None:
                line = proc.stdout.readline()
                if not line:
                    break
                line = line.rstrip("\n").rstrip("\r")
                if not line:
                    continue
                ev_type = ""
                run_agent_end = False
                detached_done = False
                try:
                    ev = json.loads(line)
                    ev_type = ev.get("type") or ""
                    with self.lock:
                        if ev_type == "agent_start":
                            self._in_turn = True
                            self._abort_requested = False
                            self._abort_gen += 1  # invalidate any pending _force_kill timer
                            sf = ev.get("sessionFile") or ev.get("session_file")
                            if sf:
                                self.session_file = sf
                        # abort 后吞掉内容事件（thinking/text delta 等），
                        # 只放行 agent_end/agent_settled 让前端知道回合结束
                        if self._abort_requested and ev_type not in (
                            "agent_end", "agent_settled", "agent_start",
                        ):
                            continue
                        self._buffer.append(line)
                        # Keep session alive while pi is producing output
                        self.last_active = time.time()
                        if ev_type in ("agent_end", "agent_settled"):
                            self._in_turn = False
                            self._abort_requested = False
                            self._buffer.clear()
                            run_agent_end = (ev_type == "agent_end" and self.on_agent_end is not None and not self._detached)
                            detached_done = self._detached
                    if run_agent_end and self.on_agent_end:
                        try:
                            self.on_agent_end()
                        except Exception as exc:
                            logger.warning("on_agent_end failed for %s: %s",
                                           self.map_key, exc)
                except json.JSONDecodeError:
                    pass
                is_crit = ev_type in ("agent_end", "agent_settled")
                with self.lock:
                    listeners = list(self.listeners)
                for q in listeners:
                    _put_queue(q, line, critical=is_crit)
                if detached_done:
                    break
        except Exception as exc:
            logger.warning("reader error for %s: %s", self.map_key, exc)
        finally:
            with self.lock:
                self._alive = False
                self._in_turn = False
                listeners = list(self.listeners)
            for q in listeners:
                _put_queue(q, None, critical=True)
            try:
                proc.stdout.close()
            except Exception:
                pass
            if self._detached:
                self.kill()

    def _read_stderr(self) -> None:
        proc = self.proc
        if not proc or not proc.stderr:
            return
        try:
            while self._alive and proc.poll() is None:
                line = proc.stderr.readline()
                if not line:
                    break
                clean = _redact_diagnostic(line.rstrip("\n").rstrip("\r"))
                if not clean:
                    continue
                logger.warning("pi stderr for %s: %s", self.map_key, clean)
                ev = json.dumps(
                    {"type": "runtime_error", "source": "pi", "message": clean},
                    ensure_ascii=False,
                )
                with self.lock:
                    listeners = list(self.listeners)
                for q in listeners:
                    _put_queue(q, ev)
        except Exception as exc:
            logger.warning("stderr reader error for %s: %s", self.map_key, exc)
        finally:
            try:
                proc.stderr.close()
            except Exception:
                pass

    def send(self, cmd: dict) -> None:
        with self._write_lock:
            proc = self.proc
            if not proc or not self._alive or not proc.stdin:
                raise RuntimeError("session not alive")
            proc.stdin.write(json.dumps(cmd) + "\n")
            proc.stdin.flush()
            self.last_active = time.time()

    def subscribe(self, replay: bool = False, q=None):
        if q is None:
            q = Queue(maxsize=2500)
        with self.lock:
            if replay:
                # 先把缓冲的进行中回合事件塞进去，再接实时流
                for line in self._buffer:
                    _put_queue(q, line)
                # 重放最近一次 AI 改图广播（重连窗口期的 mindmap_update 兜底，
                # 否则前端画布停在旧状态直到手动刷新才看到 AI 改动）
                if self.last_map_event:
                    _put_queue(q, self.last_map_event, critical=True)
            self.listeners.append(q)
        return q

    def unsubscribe(self, q) -> None:
        with self.lock:
            try:
                self.listeners.remove(q)
            except ValueError:
                pass

    def kill(self) -> None:
        with self.lock:
            self._alive = False
            self._in_turn = False
            proc = self.proc
            self.proc = None
            prompt_file = self._prompt_file
            self._prompt_file = None
        if prompt_file is not None:
            try:
                prompt_file.unlink(missing_ok=True)
            except OSError:
                pass
        if proc:
            try:
                if os.name == "nt":
                    if proc.pid:
                        subprocess.run(
                            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            timeout=5,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                        )
                    else:
                        proc.kill()
                else:
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                        try:
                            proc.wait(timeout=0.4)
                        except subprocess.TimeoutExpired:
                            os.killpg(proc.pid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError, OSError):
                        proc.kill()
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                proc.wait(timeout=2)
            except Exception:
                pass
            for pipe in (proc.stdin, proc.stdout, proc.stderr):
                if pipe:
                    try:
                        pipe.close()
                    except Exception:
                        pass

    @property
    def alive(self) -> bool:
        proc = self.proc
        return self._alive and proc is not None and proc.poll() is None


class ChatSessionManager:
    def __init__(self) -> None:
        self._sessions: dict[str, ChatSession] = {}
        self._lock = threading.Lock()
        self._mapping = self._load_mapping()
        # per-map 写锁：同一脑图的 apply_ops/apply_map 串行化，防多 agent 并发写互相覆盖
        self._write_locks: dict[str, threading.Lock] = {}
        # per-agent 任务锁：外部（MCP 客户端）同步委派时，同一助理同时只接一单，
        # 避免和网页端用户 / 另一个外部客户端抢同一个会话
        self._task_locks: dict[str, threading.Lock] = {}
        self._model_pref: dict[str, dict] = self._load_json(MODELS_PATH)
        # 思考等级锁定：{locked: bool, level: str}。锁定后新 spawn 的会话用它作为 --thinking
        self._thinking_lock: dict = self._load_thinking_lock()
        self._panel_state: dict[str, bool] = self._load_json(UISTATE_PATH)
        self._lang_pref: dict[str, str] = {}  # map_key → 界面语言（zh/en…）
        # per-map 写版本：AI 每次写盘 +1。前端画布版本与此对齐，
        # 保存时版本一致 = 前端看到全部 → 直接覆盖；版本落后 = 前端未同步 AI 改动 → merge
        self._map_ver: dict[str, int] = {}
        # 人类编辑锁：key → {uid, ts}。前端双击编辑节点时上报，60 秒超时自动释放。
        # apply_ops 遇到被锁 uid 时跳过该 op（不整批失败），反馈给 AI 稍后重试。
        self._human_editing: dict[str, dict] = {}
        # Mind-map state: key → current mindMapData / AI-synced snapshot
        self._map_state: dict[str, dict] = {}
        self._map_snapshot: dict[str, dict] = {}
        # 轮次回滚：skey → {user_msg, user_msg_idx, ts}（该轮的元数据）
        self._turn_before: dict[str, dict] = {}
        # 轮次 ops 收集器：skey → list[diff_entry]。mutation 现场直接记录，
        # 天然按 session 隔离，不需要事后快照对比推断 AI 做了什么。
        self._turn_ops: dict[str, list[dict]] = {}
        # 调用链上下文：skey → call_ctx。该助理正在被委派执行时才有值，
        # 它再向下委派时由后端取出来续接 stack/depth/deadline（模型不可见）。
        self._call_ctxs: dict[str, dict] = {}
        # session 列表元数据缓存：path → (mtime, size, meta)。文件未变则复用，
        # 避免每次打开历史列表全量读 jsonl/turns（session 多时是卡顿主因）。
        self._session_meta_cache: dict[str, tuple[float, int, dict]] = {}
        self._stop_event = threading.Event()
        # Start reaper
        t = threading.Thread(target=self._reap_loop, daemon=True, name="pi-reaper")
        t.start()

    def shutdown(self) -> None:
        """后端退出时调用：终止所有 pi 子进程，避免孤儿 node 残留。"""
        self._stop_event.set()
        with self._lock:
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for sess in sessions:
            try:
                sess.kill()
            except Exception:
                pass

    def _load_mapping(self) -> dict[str, str]:
        if MAPPING_PATH.is_file():
            try:
                return json.loads(MAPPING_PATH.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    @staticmethod
    def _load_json(path: Path) -> dict:
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _load_thinking_lock(self) -> dict:
        """读全局思考等级锁定（文件缺失/损坏 → 未锁定 + 默认等级）。"""
        raw = self._load_json(THINKING_LOCK_PATH) or {}
        if not isinstance(raw, dict):
            raw = {}
        level = str(raw.get("level") or "").strip() or DEFAULT_THINKING_LEVEL
        return {"locked": bool(raw.get("locked")), "level": level}

    @staticmethod
    def _save_json(path: Path, data: dict) -> None:
        try:
            SESSION_DIR.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError as exc:
            logger.warning("failed to save %s: %s", path, exc)

    def _save_mapping(self) -> None:
        try:
            SESSION_DIR.mkdir(parents=True, exist_ok=True)
            MAPPING_PATH.write_text(json.dumps(self._mapping, indent=2), encoding="utf-8")
        except OSError as exc:
            logger.warning("failed to save session mapping %s: %s", MAPPING_PATH, exc)

    def get_or_spawn(self, map_key: str, branch_uid: str = "") -> ChatSession:
        skey = session_key(map_key, branch_uid)
        with self._lock:
            session_file = self._mapping.get(skey)
            sess = self._sessions.get(session_file) if session_file else None
            if sess and sess.alive:
                return sess
            # Evict the longest-idle session if at max
            if len(self._sessions) >= MAX_SESSIONS:
                # Never evict a session that is mid-turn (actively working)
                evictable = [s for s in self._sessions.values() if not s._in_turn]
                if evictable:
                    oldest = min(evictable, key=lambda s: s.last_active)
                    oldest.kill()
                    self._sessions.pop(oldest.session_file, None)
            if session_file and not _is_valid_pi_session_file(Path(session_file)):
                logger.warning("discarding invalid pi session mapping for %s: %s", skey, session_file)
                self._mapping.pop(skey, None)
                self._save_mapping()
                session_file = None
            sess = ChatSession(map_key, branch_uid, session_file, self._lang_pref.get(skey, "zh"), self._map_state,
                               thinking_level=self.effective_thinking_level())
            # 轮次结算回调：agent_end 即落盘本轮 diff，不依赖 SSE 消费者
            sess.on_agent_end = lambda mk=map_key, bu=branch_uid: self.finalize_turn(mk, bu)
            sess.spawn()
            self._sessions[sess.session_file or ""] = sess
            # Re-apply the user's model choice to the fresh pi process
            pref = self._model_pref.get(map_key)
            if pref:
                threading.Thread(
                    target=self._apply_model_pref, args=(sess, pref), daemon=True,
                ).start()
            # Persist the key → session-file binding eagerly; this is what
            # makes history survive restarts.
            if sess.session_file and self._mapping.get(skey) != sess.session_file:
                self._mapping[skey] = sess.session_file
                self._save_mapping()
            return sess

    def _send_prompt_to_sess(self, sess: ChatSession, map_key: str, branch_uid: str,
                             message: str, context: dict | None = None, quote: dict | None = None) -> None:
        parts = []
        # 微信式引用：用户引用了某条历史消息再追问。放在最前面（协议块必须在
        # 首行，_split_quote/_parse_user_msg 才能剥离），且不用多行——引文里
        # 的换行折叠成空格，避免和 NODE_ASSIST 多行协议相互干扰。
        if isinstance(quote, dict):
            qrole = "user" if (quote.get("role") == "user") else "assistant"
            qtext = " ".join(str(quote.get("text") or "").split())
            qtext = qtext.replace("[/QUOTE]", "").replace("[QUOTE", "")[:6000]
            if qtext:
                parts.append(f"[QUOTE role={qrole}]{qtext}[/QUOTE]")
        quoted_nodes = []
        if context:
            qn = context.get("quoted_nodes") or []
            if not qn and context.get("quoted_node"):
                qn = [context["quoted_node"]]
            quoted_nodes = [q for q in qn if isinstance(q, dict)]
        if quoted_nodes:
            first = quoted_nodes[0]
            uid = first.get("uid", "")
            text = first.get("text", "")
            prefix = f"[NODE_ASSIST uid={uid}]" if uid else "[NODE_ASSIST]"
            parts.append(f"{prefix} 用户在节点「{text}」上求助")
            note = first.get("note", "")
            if note:
                parts.append(f"[该节点的备注内容：{note}]")
            if len(quoted_nodes) > 1:
                parts.append("引用节点（消息中的 [引用N] 占位符指代这里的节点）：")
                for i, q in enumerate(quoted_nodes, 1):
                    qtext = q.get("text", "")
                    quid = q.get("uid", "")
                    qnote = q.get("note", "")
                    line = f"[引用{i}] uid={quid} 「{qtext}」"
                    if qnote:
                        line += f"（备注：{qnote}）"
                    parts.append(line)
        parts.append(message)
        full_msg = "\n".join(parts)
        self.record_turn_start(map_key, branch_uid, message, sess=sess)
        sess.send({"type": "prompt", "message": full_msg})

    def prompt(self, map_key: str, message: str, context: dict | None = None, lang: str | None = None,
               branch_uid: str = "", quote: dict | None = None) -> None:
        skey = session_key(map_key, branch_uid)
        if lang:
            self._lang_pref[skey] = lang
        sess = self.get_or_spawn(map_key, branch_uid)
        self._send_prompt_to_sess(sess, map_key, branch_uid, message, context=context, quote=quote)

    def abort(self, map_key: str, branch_uid: str = "") -> bool:
        skey = session_key(map_key, branch_uid)
        with self._lock:
            sess = self._sessions.get(self._mapping.get(skey, "")) if self._mapping.get(skey) else None
        if sess and sess.alive:
            with sess.lock:
                if not sess._in_turn:
                    return False
                # 立即标记 abort —— _read_stdout 会吞掉后续内容事件，前端不再收到残留流
                sess._abort_requested = True
                sess._abort_gen += 1
                gen = sess._abort_gen  # capture for closure
                sess._buffer.clear()
            sess.send({"type": "abort"})
            # 秒停：pi 正常响应 abort 很快；短窗口（1.5s）后仍未结束则强制
            # 广播 agent_end + kill，保证前端不再收到残留流内容
            def _force_kill():
                time.sleep(1.5)
                with sess.lock:
                    if sess._abort_gen != gen:
                        return
                    should_kill = sess.alive and (sess._in_turn or sess._abort_requested)
                    if should_kill:
                        sess._in_turn = False
                        sess._abort_requested = False
                        sess._buffer.clear()
                    listeners = list(sess.listeners) if should_kill else []
                if should_kill:
                    logger.warning("abort timeout for %s, force-killing pi", map_key)
                    # Synthesize agent_end so listeners/SSE get notified
                    end_ev = json.dumps({"type": "agent_end", "forced": True})
                    for q in listeners:
                        _put_queue(q, end_ev, critical=True)
                    # 强杀也要结算本轮：否则 _turn_before/_turn_ops 残留，
                    # 被下一轮 pop 走 → 下一轮的 diff 记到上一轮头上
                    try:
                        self.finalize_turn(map_key, branch_uid)
                    except Exception:
                        pass
                    sess.kill()
            threading.Thread(target=_force_kill, daemon=True).start()
            return True
        return False

    def reset(self, map_key: str, branch_uid: str = "") -> dict:
        """Start a new conversation for a (map, branch) pair. The old session
        file is KEPT on disk so it stays available in the history list.

        新分支（mapping 无条目）：创建空占位条目，让 agents 列表能列出它；
        已存在分支：杀掉 pi、删条目，下次访问 spawn 新 session 文件。

        正在跑的回合（_in_turn=True）不 kill——脱钩（detach）：清 mapping 让
        get_or_spawn 创建新 session，旧 pi 进程留在 _sessions 里后台跑完
        当前回合，之后被 reaper 清理。这样 Ctrl+Alt+N 始终能立刻新建 session，
        不会打断正在进行的回复。
        """
        skey = session_key(map_key, branch_uid)
        with self._lock:
            sf = self._mapping.get(skey)
            sess = self._sessions.get(sf) if sf else None
            if sess and sf:
                if sess._in_turn:
                    # 正在跑：不 kill，保留在 _sessions 让 reaper 善后。
                    # 只清 mapping，get_or_spawn 找不到旧 session 会创建新的。
                    sess._detached = True
                else:
                    self._sessions.pop(sf, None)
                    sess.kill()
            # 清掉旧 turn 跟踪数据（属于旧 session，不应留给新 session）
            self._turn_before.pop(skey, None)
            self._turn_ops.pop(skey, None)
            self._mapping.pop(skey, None)
            if branch_uid:
                # 占位：分支 agent 已创建但尚无会话文件（label 从 _map_state 取）
                self._mapping[skey] = ""
            self._save_mapping()
        return {"status": "ok"}

    def events(self, map_key: str, branch_uid: str = "") -> Iterator[str]:
        sess = self.get_or_spawn(map_key, branch_uid)
        q = sess.subscribe(replay=True)
        try:
            while True:
                try:
                    line = q.get(timeout=10)
                except Empty:
                    yield "event: ping\ndata: {}\n\n"
                    continue
                if line is None:
                    break
                # Forward as SSE
                try:
                    ev = json.loads(line)
                    ev_type = ev.get("type", "unknown")
                    # 轮次落盘已改在 ChatSession._read_stdout 的 agent_end 处结算
                    # （挂在 pi 进程输出路径，与 SSE 消费者解耦）。这里只负责广播：
                    # 不能再依赖"有前端连着 /events 才落盘"——外部 agent/CI/cron 驱动
                    # 没有 SSE 消费者，回滚会失去脑图反向 diff 而只能截断对话。
                    yield f"event: {ev_type}\ndata: {line}\n\n"
                    # Persist mapping on session file discovery / conversation end
                    # 已 detach 的 session 不能回写 mapping，否则会覆盖新 session 的条目
                    if ev_type in ("agent_start", "agent_end") and sess.session_file and not sess._detached:
                        skey = session_key(map_key, branch_uid)
                        with self._lock:
                            if self._mapping.get(skey) != sess.session_file:
                                self._mapping[skey] = sess.session_file
                                self._save_mapping()
                except json.JSONDecodeError:
                    yield f"event: raw\ndata: {line}\n\n"
        finally:
            sess.unsubscribe(q)

    async def async_events(self, map_key: str, branch_uid: str = "", request=None):
        """Async SSE event stream (does not occupy Starlette's worker threadpool)."""
        loop = asyncio.get_running_loop()
        sess = await asyncio.to_thread(self.get_or_spawn, map_key, branch_uid)
        bridge = _AsyncQueueBridge(loop)
        sess.subscribe(replay=True, q=bridge)
        try:
            while True:
                try:
                    line = await asyncio.wait_for(bridge.queue.get(), timeout=10.0)
                except asyncio.TimeoutError:
                    if request is not None and await request.is_disconnected():
                        break
                    yield "event: ping\ndata: {}\n\n"
                    continue
                if line is None:
                    break
                try:
                    ev = json.loads(line)
                    ev_type = ev.get("type", "unknown")
                    yield f"event: {ev_type}\ndata: {line}\n\n"
                    if ev_type in ("agent_start", "agent_end") and sess.session_file and not sess._detached:
                        skey = session_key(map_key, branch_uid)
                        with self._lock:
                            if self._mapping.get(skey) != sess.session_file:
                                self._mapping[skey] = sess.session_file
                                self._save_mapping()
                except json.JSONDecodeError:
                    yield f"event: raw\ndata: {line}\n\n"
        finally:
            sess.unsubscribe(bridge)

    def get_history(self, map_key: str, branch_uid: str = "") -> list[dict]:
        sf = self._mapping.get(session_key(map_key, branch_uid))
        if not sf or not Path(sf).is_file():
            return []
        return parse_session(Path(sf))

    def list_sessions(self, map_key: str, branch_uid: str = "") -> list[dict]:
        """List all saved sessions for a (map, branch), newest first.

        Session files are named ``<safe_key>__<timestamp>.jsonl`` (root) or
        ``<safe_key>__<branch_slug>__<timestamp>.jsonl`` (branch) by us
        at spawn time, so a glob + branch-slug filter is authoritative.
        """
        prefix = safe_key_slug(map_key) + "__"
        branch_slug = safe_key_slug(branch_uid)[:8] if branch_uid else ""
        sessions = []
        for f in sorted(SESSION_DIR.glob(f"{prefix}*.jsonl"), reverse=True):
            try:
                # 分支 session 文件名含 __<branch_slug>__，root 不含（去掉 map 前缀后判断）
                stem = f.name[len(prefix):]
                is_branch = "__" in stem
                if branch_uid:
                    if not (is_branch and stem.startswith(branch_slug + "__")):
                        continue
                else:
                    if is_branch:
                        continue
                stat = f.stat()
                text = f.read_text(encoding="utf-8")
                user_count = text.count('"role": "user"') + text.count('"role":"user"')
                sessions.append({
                    "file": str(f),
                    "name": f.stem,
                    "modified": stat.st_mtime,
                    "size": stat.st_size,
                    "user_messages": user_count,
                    "active": str(f) == self._mapping.get(session_key(map_key, branch_uid), ""),
                })
            except Exception:
                continue
        return sessions

    def _last_message_ts(self, session_file: str) -> float:
        """session 最后一条消息的时间戳（秒）。

        不依赖文件 mtime——选中/读取 session 不会改文件，但 pi 可能
        在加载时写 session 元数据导致 mtime 变化。真正的"最后对话时间"
        应来自 jsonl 里最后一条 message 记录的 timestamp。

        反向扫描：从文件尾部小窗口开始（jsonl 追加写，最后消息必在尾部），
        窗口内找不到完整 message 行就翻倍放大——单条超长消息（如长 thinking
        回复 >16KB）会占满小窗口且被截断解析失败，固定小窗口会误返回 0.0
        导致 session 排序沉底（历史列表"凭空消失"）。返回 0.0 兜底时
        调用方仍能工作（排序靠后）。
        """
        try:
            size = os.path.getsize(session_file)
            if size <= 0:
                return 0.0
            window = 16384
            while True:
                tail_size = min(size, window)
                with open(session_file, "rb") as fh:
                    fh.seek(size - tail_size)
                    tail = fh.read().decode("utf-8", errors="replace")
                for line in reversed(tail.splitlines()):
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        e = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if e.get("type") != "message":
                        continue
                    ts = e.get("timestamp")
                    if isinstance(ts, str):
                        try:
                            dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                            return dt.timestamp()
                        except Exception:
                            pass
                # 窗口已覆盖整个文件还没找到完整 message：放弃
                if tail_size >= size:
                    return 0.0
                window *= 4
        except Exception:
            return 0.0

    def _session_streaming(self, map_key: str, session_file: str, branch_uid: str = "") -> bool:
        """该 session 是否正在流式输出（分支进程存在、进行中、且活跃文件正是它）。

        用于历史列表显示进行中状态：只有\"当前活跃文件 + 进程 _in_turn\"才算，
        旧历史文件或空闲进程一律 False。活跃文件以 mapping 为准（磁盘权威）——
        sess.session_file 可能被 pi 返回的 sessionFile 覆盖且无 SSE 连接时未同步回 mapping。
        """
        skey = session_key(map_key, branch_uid)
        sess = self._sessions.get(session_file) if session_file else None
        if sess is None or not sess._in_turn:
            return False
        active = self._mapping.get(skey) or str(sess.session_file or "")
        return str(active) == str(session_file)

    def _compute_session_meta(self, map_key: str, f: Path, root: dict | None,
                              uid_index: dict, parents: dict, branch_uid: str) -> dict:
        """单个 session 的文件级元数据（user 数 / 最后消息时间 / 对焦目标）。

        读 jsonl（user_count）+ turns.json（focus）——打开历史列表时每个
        session 都做，session 多时是卡顿主因。结果由 all_sessions 按
        (mtime, size) 缓存，文件未变则整块复用。
        """
        text = f.read_text(encoding="utf-8")
        user_count = text.count('"role": "user"') + text.count('"role":"user"')
        # 跟随对焦目标：从最新一轮往回找第一个有实际改动（且节点仍在
        # 树里）的轮次，取其改动批次的根节点 uid；全部没有则空（前端
        # 退回 session 绑定分支）。数据源 = turns（持久化，重启不丢）
        focus_uid = ""
        focus_uids: list[str] = []
        for turn in reversed(_load_turns(str(f))):
            diff = turn.get("diff") or []
            uids = [d.get("uid") for d in diff
                    if d.get("uid") and d.get("uid") in uid_index]
            if branch_uid:
                # 分支 session 只对焦本分支内的改动：防御修复前旧 turns 数据
                # （并发时可能混入其他分支节点）+ 并发窗口兜底
                uids = [u for u in uids if _belongs_to_branch(u, branch_uid, parents)]
            if not uids:
                continue
            focus_uids = uids
            focus_uid = _lca_uid(uids, root)
            if focus_uid:
                break
        return {
            "user_count": user_count,
            "modified": self._last_message_ts(str(f)),
            "focus_uid": focus_uid,
            "focus_uids": focus_uids,
        }

    def all_sessions(self, map_key: str, offset: int = 0, limit: int | None = None):
        """该脑图全部 session（root + 各分支）按最后对话时间倒序混排，每条带分支标签。

        前端历史记录不再按 agent/分支分组：人的思维链是顺序的，多个分支
        session 协作解决同一件事，按时间线看最符合直觉。分支降级为每行的
        标签（branch_uid + display_label），点击即切换（自动带上分支约束）。

        分页（防卡顿，session 多时）：limit 显式传入时返回
        `{"items": [...], "total": N}`，limit=0 表示全量；limit 为 None
        时保持旧行为返回纯 list（向后兼容旧前端/测试）。文件级元数据
        （user 数/最后消息时间/对焦）按 (mtime, size) 缓存复用。
        """
        prefix = safe_key_slug(map_key) + "__"
        sessions = []
        root = _state_root(self._map_state.get(map_key))
        uid_index = _index_by_uid(root) if root else {}
        parents = _index_with_parent(root) if root else {}
        for f in SESSION_DIR.glob(f"{prefix}*.jsonl"):
            try:
                stem = f.name[len(prefix):]
                # 分支 session 文件名 <map>__<branch_slug>__<ts>.jsonl：去掉 map 前缀后
                # 含 "__"（slug__ts）；root 是 <map>__<ts>.jsonl：不含
                is_branch = "__" in stem
                branch_uid = ""
                if is_branch:
                    # 文件名里 slug 不是完整 uid，用 mapping 反查该文件属于哪个分支
                    branch_uid = self._branch_uid_for_file(map_key, str(f))
                st = f.stat()
                cached = self._session_meta_cache.get(str(f))
                if cached and cached[0] == st.st_mtime and cached[1] == st.st_size:
                    meta = cached[2]
                else:
                    meta = self._compute_session_meta(map_key, f, root, uid_index, parents, branch_uid)
                    self._session_meta_cache[str(f)] = (st.st_mtime, st.st_size, meta)
                branch_lang = self._lang_pref.get(session_key(map_key, branch_uid), "zh")
                # label 只算一次：display_label 复用（_branch_label 磁盘优先带 mtime 缓存，
                # 但对每个分支重复调用仍浪费，合并成一次）
                branch_label = _branch_label(map_key, branch_uid, self._map_state.get(map_key), branch_lang) if branch_uid else ""
                sessions.append({
                    "file": str(f),
                    "name": f.stem,
                    "modified": meta["modified"],
                    "size": st.st_size,
                    "user_messages": meta["user_count"],
                    "streaming": self._session_streaming(map_key, str(f), branch_uid),
                    "branch_uid": branch_uid,
                    "focus_uid": meta["focus_uid"],
                    "focus_uids": meta["focus_uids"],
                    "deleted": _branch_deleted(map_key, branch_uid, self._map_state.get(map_key)) if branch_uid else False,
                    "branch_label": branch_label,
                    "display_label": _display_label(branch_label) if branch_uid else "",
                })
            except Exception:
                continue
        # 按最后对话时间倒序（不是文件 mtime / 创建时间）
        sessions.sort(key=lambda s: s["modified"], reverse=True)
        if limit is not None:
            return {"items": sessions[offset:offset + limit] if limit else sessions,
                    "total": len(sessions)}
        return sessions

    def _branch_uid_for_file(self, map_key: str, session_file: str) -> str:
        """从 session 文件反查它属于哪个分支（找不到返回空 = root）。

        两条路径：
        1. mapping 反查：当前活跃的 session 文件能直接命中
           （map_key::branch_uid → session_file）。
        2. 文件名 slug 匹配：旧 session（已被 reset 替换、不在 mapping 中）
           从文件名提取分支 slug（branch_uid 前 8 位），在脑图节点 uid 里
           前缀匹配——保证同一分支的历史 session 仍显示正确的分支标签。
        """
        for skey, sf in list(self._mapping.items()):  # 快照：并发创建/删除会话时避免 dictionary changed size during iteration
            mkey, b = split_session_key(skey)
            if mkey == map_key and b and sf == session_file:
                return b
        # mapping 反查不到（旧 session）：文件名 <map>__<branch_slug8>__<ts>.jsonl
        fname = Path(session_file).name
        prefix = safe_key_slug(map_key) + "__"
        if fname.startswith(prefix):
            stem = fname[len(prefix):]
            if "__" in stem:
                slug = stem.split("__", 1)[0]
                if len(slug) >= 4:  # 真实 uid slug 8 位；测试用短 uid 也支持
                    return self._uid_by_slug_prefix(map_key, slug)
        return ""

    def _uid_by_slug_prefix(self, map_key: str, slug: str) -> str:
        """在脑图节点中找 uid 前几位匹配 slug 的节点（取第一个）。

        _map_state 为空（服务重启未 sync）时从磁盘脑图文件兜底。
        """
        state = self._map_state.get(map_key)
        if not state:
            fpath = Path(PROJECT_CWD) / map_key
            if map_key.endswith(".smm.json") and fpath.is_file():
                try:
                    doc = json.loads(fpath.read_text(encoding="utf-8"))
                    state = doc.get("mindMapData") or {}
                except Exception:
                    state = None
        if not state:
            return ""
        root = _state_root(state)
        if not isinstance(root, dict):
            return ""
        for uid in _index_by_uid(root):
            if uid.startswith(slug):
                return uid
        return ""

    def _session_has_history(self, session_file: str | None) -> bool:
        """该 agent 是否实际交流过：活跃 session 文件存在且含用户消息。

        「+」语义决策依据：有历史 = 新开一轮（reset）；无历史 = 幂等切换。
        """
        if not session_file or not Path(session_file).is_file():
            return False
        try:
            text = Path(session_file).read_text(encoding="utf-8")
            return '"role": "user"' in text or '"role":"user"' in text
        except Exception:
            return False

    def list_agents(self, map_key: str) -> list[dict]:
        """列出该脑图的所有 agent（root + 各分支），供前端多 agent 列表显示。

        数据来源：_map_state 里的分支节点 + mapping 里已存在的会话键。
        返回每个 agent 的 branch_uid（"" = root）、分支名、活跃会话文件、
        是否正在流式输出、是否实际交流过（has_history）。
        """
        agents: dict[str, dict] = {}
        # root agent
        root_sf = self._mapping.get(map_key)
        root_sess = self._sessions.get(root_sf) if root_sf else None
        agents[""] = {
            "branch_uid": "",
            "handle": "root",
            "deleted": False,
            "label": "",
            "display_label": "",
            "session_file": root_sf,
            "has_history": self._session_has_history(root_sf),
            "streaming": root_sess is not None and root_sess._in_turn,
        }
        # 各分支 agent（来自 mapping 键 map_key::branch_uid）
        for skey, sf in list(self._mapping.items()):  # 快照：避免并发修改抛 RuntimeError
            mkey, b = split_session_key(skey)
            if mkey != map_key or not b:
                continue
            sess = self._sessions.get(sf) if sf else None
            full = _branch_label(map_key, b, self._map_state.get(map_key), self._lang_pref.get(skey, "zh"))
            agents[b] = {
                "branch_uid": b,
                "handle": agent_handle(map_key, b),
                "deleted": _branch_deleted(map_key, b, self._map_state.get(map_key)),
                "label": full,
                "display_label": _display_label(full),
                "session_file": sf,
                "has_history": self._session_has_history(sf),
                "streaming": sess is not None and sess._in_turn,
            }
        return sorted(agents.values(), key=lambda a: (a["branch_uid"] != "", a["label"]))

    def resolve_agent(self, map_key: str, handle: str = "", branch_uid: str = "") -> dict:
        """把短码（或 branch_uid）解回一个 agent（含节点路径与聊天记录摘要）。

    用途：人说“@ns0e0 那个助理”、外部 AI 传 handle 时，能一键定位到具体分支。
        """
        want = (handle or "").strip().lstrip("@")
        target = (branch_uid or "").strip()
        if not target and want:
            if want == "root":
                target = ""
            else:
                for ag in self.list_agents(map_key):
                    if ag.get("handle") == want:
                        target = ag.get("branch_uid") or ""
                        break
                else:
                    return {"error": f"找不到 handle @{want}（先用 list_agents 看当前有哪些助理）"}
        for ag in self.list_agents(map_key):
            if (ag.get("branch_uid") or "") == target:
                out = dict(ag)
                out["map_key"] = map_key
                if target:
                    root = disk_root(map_key)
                    path = _find_path(root, target) if isinstance(root, dict) else None
                    out["node_path"] = " > ".join(path or [])
                else:
                    out["node_path"] = "(整张图)"
                return out
        return {"error": f"该图中没有 branch_uid={target or '(root)'} 的助理"}

    def agent_history(self, map_key: str, handle: str = "", branch_uid: str = "",
                       limit: int = 30) -> dict:
        """读某个助理（按 handle/branch_uid）的聊天记录，供快速“看它聊了什么”。"""
        agent = self.resolve_agent(map_key, handle, branch_uid)
        if "error" in agent:
            return agent
        sf = agent.get("session_file") or ""
        if not sf or not Path(sf).is_file():
            return {**agent, "messages": [], "note": "该助理还没有聊天记录"}
        msgs = []
        try:
            for line in Path(sf).read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                m = ev.get("message")
                if not isinstance(m, dict):
                    continue
                c = m.get("content")
                if isinstance(c, str):
                    text = c
                elif isinstance(c, list):
                    text = "".join(x.get("text", "") for x in c if isinstance(x, dict))
                else:
                    text = ""
                if not text.strip():
                    continue
                msgs.append({"role": m.get("role") or ev.get("type") or "?", "text": text.strip()})
        except OSError as exc:
            return {"error": f"读会话文件失败：{exc}"}
        total = len(msgs)
        return {**agent, "total_messages": total, "messages": msgs[-max(1, min(int(limit or 30), 200)):]}

    def switch_session(self, map_key: str, session_file: str, branch_uid: str = "") -> bool:
        """Switch to a different session file for a (map, branch).

        切换只更新 mapping（前端查看的活跃文件），**不 kill 任何进程**——
        切走的 session 的 pi 进程继续在后台跑完当前回合，切回来时
        get_or_spawn 按 session_file 找到原进程直接复用（SSE replay 接上进度）。
        """
        path = Path(session_file)
        if not path.is_file():
            return False
        # Only allow switching to files that belong to this map key (+branch).
        prefix = safe_key_slug(map_key) + "__"
        if path.parent != SESSION_DIR or not path.name.startswith(prefix):
            return False
        if not _is_valid_pi_session_file(path):
            return False
        skey = session_key(map_key, branch_uid)
        with self._lock:
            # 幂等：目标就是当前活跃会话 → 只更新 mapping 即可
            self._mapping[skey] = session_file
            self._save_mapping()
        return True

    # ─── 模型管理 ───

    def _rpc_request(self, sess: ChatSession, cmd: dict, timeout: float = 15) -> dict | None:
        """Send an RPC command and wait for its response event."""
        q = sess.subscribe()
        try:
            sess.send(cmd)
            deadline = time.time() + timeout
            while True:
                remain = deadline - time.time()
                if remain <= 0:
                    return None
                try:
                    line = q.get(timeout=remain)
                except Empty:
                    return None
                if line is None:
                    return None
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if ev.get("type") == "response" and ev.get("command") == cmd.get("type"):
                    return ev
        finally:
            sess.unsubscribe(q)

    def get_models(self, map_key: str, branch_uid: str = "") -> dict:
        """Available models + current model + thinking level for this map's session."""
        sess = self.get_or_spawn(map_key, branch_uid)
        ev = self._rpc_request(sess, {"type": "get_available_models"})
        models = []
        if ev and ev.get("success"):
            models = (ev.get("data") or {}).get("models", [])
        st = self._rpc_request(sess, {"type": "get_state"})
        current = None
        thinking_level = DEFAULT_THINKING_LEVEL
        if st and st.get("success"):
            current = (st.get("data") or {}).get("model")
            thinking_level = (st.get("data") or {}).get("thinkingLevel", DEFAULT_THINKING_LEVEL)
        return {
            "models": models,
            "current": current,
            "thinkingLevel": thinking_level,
            "thinkingLock": self.get_thinking_lock(),
        }

    def set_model(self, map_key: str, provider: str, model_id: str, branch_uid: str = "") -> bool:
        sess = self.get_or_spawn(map_key, branch_uid)
        ev = self._rpc_request(sess, {
            "type": "set_model", "provider": provider, "modelId": model_id,
        })
        ok = bool(ev and ev.get("success"))
        if ok:
            self._model_pref[map_key] = {"provider": provider, "modelId": model_id}
            self._save_json(MODELS_PATH, self._model_pref)
        return ok

    # ─── 会话用量统计（pi 1.x get_session_stats）───
    # 一次 RPC 拿到全量：tokens（含缓存读写）/ cost / contextUsage（上下文占用）。
    # 前端用它在面板底部显示成本与上下文水位，避免"聊到爆上下文却不知道"。
    def get_session_stats(self, map_key: str, branch_uid: str = "") -> dict:
        """当前分支会话用量。

        优先查活跃 pi 进程（RPC，含 contextUsage）；没活跃会话时不 spawn（避免
        只是切分支看一眼就拉起一个 pi 进程），直接读 session 文件累加。
        """
        skey = session_key(map_key, branch_uid)
        sf = self._mapping.get(skey)
        sess = self._sessions.get(sf) if sf else None
        if sess is not None:
            ev = self._rpc_request(sess, {"type": "get_session_stats"})
            if ev and ev.get("success"):
                return ev.get("data") or {}
        part = usage_from_session_file(sf or "")
        tk = part["tokens"]
        if not (tk["total"] or tk["input"]):
            return {}
        return {"tokens": tk, "cost": part["cost"], "sessionSource": "file"}

    # ─── 外部委派（MCP 客户端 → 节点助理）───
    # 外部 AI（Codex/Copilot）只读脑图，写入交给这里：把任务发给指定分支的助理，
    # 等它跑完一轮，把回复文本 + 用到的工具 + 耗时回传。
    def call_ctx_for(self, map_key: str, branch_uid: str = "") -> dict | None:
        """取某助理当前的调用链上下文（它正在执行被委派的任务时才有）。"""
        return self._call_ctxs.get(session_key(map_key, branch_uid))

    def run_task(self, map_key: str, branch_uid: str, message: str,
                 timeout: float = 300, lang: str | None = None,
                 call_ctx: dict | None = None,
                 caller_skey: str = "") -> dict:
        """同步委派给某个分支的 AI 助理，返回本轮回复 + 结构化回执。

        调用链防护（环/层数/超时）在这里做，不依赖模型自觉：
        外部客户端传 call_ctx 或不传（后端自己开一条根链）；助理之间的嵌套委派
        由后端从 _call_ctxs 自动续接，模型想填也填不进来。
        """
        skey = session_key(map_key, branch_uid)
        if not message or not message.strip():
            return {"error": "message 不能为空"}

        if caller_skey and caller_skey == skey:
            return {"error": "检测到循环委派：目标助理不能委派给自己", "code": "cycle_detected",
                    "stack": [caller_skey]}

        # ── 调用链防护 ──
        parent_ctx = call_ctx or None
        if parent_ctx:
            stack = list(parent_ctx.get("stack") or [])
            if skey in stack:
                return {"error": "检测到循环委派：目标助理已在本调用链上", "code": "cycle_detected",
                        "stack": stack}
            if int(parent_ctx.get("depth") or 0) >= MAX_CALL_DEPTH:
                return {"error": "委派层数超限（最多 %d 层），请自行汇总" % MAX_CALL_DEPTH,
                        "code": "depth_exceeded"}
            tid = parent_ctx.get("trace_id")
            with _TRACE_LOCK:
                cur_hops = max(int(parent_ctx.get("hops") or 0), _TRACE_HOPS.get(tid, 0) if tid else 0)
            if cur_hops >= MAX_CALL_HOPS:
                return {"error": "单链委派次数超限（最多 %d 次），请自行汇总" % MAX_CALL_HOPS,
                        "code": "hops_exceeded"}
            remain = float(parent_ctx.get("deadline_ts") or 0) - time.time() - 5.0
            if remain < MIN_CHILD_TIMEOUT:
                return {"error": "上游剩余时间不足（< %d 秒），请自行汇总" % int(MIN_CHILD_TIMEOUT),
                        "code": "deadline_exceeded", "remain_sec": round(remain, 1)}
            timeout = min(float(timeout or 300), remain)

        lock = self._task_locks.setdefault(skey, threading.Lock())
        if not lock.acquire(blocking=False):
            return {"error": "该助理正在处理另一个外部任务，稍后再试", "busy": True,
                    "retryable": True}
        prev_ctx = self._call_ctxs.get(skey)
        ctx = None
        try:
            sess = self.get_or_spawn(map_key, branch_uid)
            if getattr(sess, "_in_turn", False):
                return {"error": "该助理正在回复中（网页端或其他任务），稍后再试", "busy": True,
                        "retryable": True}
            if parent_ctx:
                tid = parent_ctx.get("trace_id")
                with _TRACE_LOCK:
                    cur_hops = max(int(parent_ctx.get("hops") or 0), _TRACE_HOPS.get(tid, 0) if tid else 0)
                if cur_hops >= MAX_CALL_HOPS:
                    return {"error": "单链委派次数超限（最多 %d 次），请自行汇总" % MAX_CALL_HOPS,
                            "code": "hops_exceeded"}
                ctx = child_call_ctx(parent_ctx, skey, timeout)
            else:
                ctx = new_call_ctx(timeout)
                # 发起方是网页端会话时（不在 run_task 里，_call_ctxs 没有它），
                # 必须把它自己放进初始 stack——否则 B 反调 A 时环检测放行，
                # 接着撞 A 的 _in_turn → busy → 重试 → 两个进程互等超时。
                seed = [caller_skey] if caller_skey and caller_skey != skey else []
                ctx["stack"] = seed + [skey]
            q = sess.subscribe()
            # 登记调用链：本助理这一轮内再委派时，后端据此续接 stack
            self._call_ctxs[skey] = ctx
            started = time.time()
            parts: list[str] = []
            tools: list[str] = []
            done = False
            timed_out = False
            seen_start = False
            try:
                if lang:
                    self._lang_pref[skey] = lang
                self._send_prompt_to_sess(sess, map_key, branch_uid, message)
                deadline = min(started + max(10.0, float(timeout or 300)), ctx["deadline_ts"])
                while True:
                    remain = deadline - time.time()
                    if remain <= 0:
                        timed_out = True
                        break
                    try:
                        line = q.get(timeout=min(remain, 5.0))
                    except Empty:
                        # 队列空不代表结束；靠 _in_turn 兜底（已开跑又已结束 = 完成）。
                        # 但**必须见过 agent_start**再兜底：冷启动 >5s 时还没开跑，
                        # 此时 not _in_turn 为真，会把一个还没开始的任务误判成完成。
                        if not getattr(sess, "_in_turn", False) and (time.time() - started) > 2:
                            done = True
                        if done and not seen_start and (time.time() - started) < COLD_START_GRACE:
                            done = False  # 还在冷启动，继续等
                        if done:
                            break
                        continue
                    if line is None:
                        break
                    try:
                        ev = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    et = ev.get("type")
                    if et == "message_update":
                        d = ev.get("assistantMessageEvent") or {}
                        if d.get("type") == "text_delta":
                            parts.append(d.get("delta") or "")
                    elif et == "tool_execution_start":
                        tools.append(ev.get("toolName") or "")
                    elif et in ("agent_start", "turn_start"):
                        seen_start = True
                    elif et in ("agent_end", "agent_settled"):
                        done = True
                        break
            finally:
                sess.unsubscribe(q)
            # 超时必须主动中止：否则被委派的 pi 进程会继续跑完、继续改图，
            # 而父已经拿到 done=False 去汇总了——两边状态就对不上。
            if timed_out and not done:
                try:
                    self.abort(map_key, branch_uid)
                except Exception:
                    pass
            label = "root"
            if branch_uid:
                label = _branch_label(map_key, branch_uid, self._map_state.get(map_key))

            # ── 回执提取：强制结构化，拿不到就如实标 false ──
            text = "".join(parts).strip()
            receipt, clean = extract_receipt(text)
            receipt_valid = receipt is not None
            if receipt is None:
                # 兜底不能替模型声称成功：没回执就只能是 partial。
                # summary 取**尾部**（小模型习惯先寒暄，结论在最后）。
                tail = text[-400:] if len(text) > 400 else text
                write_tools = [t for t in dict.fromkeys(tools)
                               if t in ("update_mindmap", "replace_mindmap", "set_image")]
                receipt = {
                    "status": "partial",
                    "summary": tail,
                    "changes": (["（无回执）本轮调用了：" + "、".join(write_tools)]
                                if write_tools else []),
                    "evidence": [],
                    "open_questions": [],
                }
            reply = clean if receipt_valid else text
            if len(reply) > MAX_REPLY_CHARS:
                reply = reply[:MAX_REPLY_CHARS] + "…（已截断）"
            return {
                "ok": True,
                "map_key": map_key,
                "branch_uid": branch_uid,
                "agent": label,
                "done": done,
                "timed_out": timed_out,
                "elapsed_sec": round(time.time() - started, 1),
                # receipt 放 reply 前面：调用方（MCP/扩展）按字数截断时先保回执
                "receipt": receipt,
                "receipt_valid": receipt_valid,
                "reply": reply,
                "tools_used": tools,
                "trace_id": ctx.get("trace_id"),
                "depth": ctx.get("depth"),
                "hops": ctx.get("hops"),
            }
        finally:
            # 清理调用链登记（恢复上一层，嵌套委派不互相污染）
            if ctx is not None:
                if prev_ctx is None:
                    self._call_ctxs.pop(skey, None)
                else:
                    self._call_ctxs[skey] = prev_ctx
                # 根链结束 → 清 trace 计数，防 _TRACE_HOPS 常驻
                if not prev_ctx and int(ctx.get("depth") or 0) == 0:
                    forget_trace(ctx.get("trace_id"))
            lock.release()

    # ─── 并行委派（agy/Codex 一次派多份活）───
    # 关键设计：每个子任务都开**独立调用链**（不传 call_ctx），
    # 否则一份批量请求里的 N 个子任务会互相累加 hops，六份就撞 hops_exceeded。
    # 防滥用靠 max_workers 上限 + 每个助理自己的 _task_locks（同助理并发仍会 busy）。
    def run_tasks_parallel(self, tasks: list, timeout: float = 300,
                           max_workers: int = 8) -> dict:
        """并行把多份任务交给不同助理，一次返回全部回执。"""
        from concurrent.futures import ThreadPoolExecutor, as_completed
        if not isinstance(tasks, list) or not tasks:
            return {"error": "tasks 必须是非空数组"}
        if len(tasks) > max_workers:
            return {"error": "一次最多 %d 个并行任务（当前 %d）" % (max_workers, len(tasks))}
        started = time.time()
        results: list = [None] * len(tasks)

        def _one(idx: int, t: dict) -> dict:
            try:
                map_key = str(t.get("map_key") or "").strip()
                if not map_key:
                    return {"index": idx, "error": "缺少 map_key"}
                branch = str(t.get("branch_uid") or "").strip()
                handle = str(t.get("handle") or "").strip().lstrip("@")
                if handle and not branch:
                    ag = self.resolve_agent(map_key, handle=handle)
                    if "error" in ag:
                        return {"index": idx, "error": ag["error"]}
                    branch = ag.get("branch_uid") or ""
                msg = str(t.get("message") or t.get("ask") or "").strip()
                if not msg:
                    return {"index": idx, "error": "缺少 message"}
                r = self.run_task(map_key, branch, msg, timeout=timeout)  # 不传 call_ctx → 独立链
                r["index"] = idx
                r["handle"] = handle or None
                return r
            except Exception as exc:  # 单个任务异常不能拖垮整批
                return {"index": idx, "error": "任务异常：%s" % exc}

        with ThreadPoolExecutor(max_workers=min(len(tasks), max_workers)) as pool:
            futures = [pool.submit(_one, i, t) for i, t in enumerate(tasks)]
            for fut in as_completed(futures):
                r = fut.result()
                results[int(r.get("index", 0))] = r

        ok = sum(1 for r in results if r and r.get("ok"))
        return {
            "ok": ok == len(tasks),
            "total": len(tasks),
            "succeeded": ok,
            "failed": len(tasks) - ok,
            "elapsed_sec": round(time.time() - started, 1),
            "results": results,
        }

    def get_map_stats(self, map_key: str) -> dict:
        """整图用量：当前 mapping 里该图**所有分支**会话累加。

        活跃会话走 RPC（准到字节）；已驱逐的读 session 文件累加（口径一致）。
        这样面板上的“整图总量”不会因为切分支/驱逐而跳变。
        """
        totals = {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0, "total": 0}
        cost = 0.0
        branches = 0
        prefix = map_key + "::"
        for skey, session_file in list(self._mapping.items()):
            if skey != map_key and not skey.startswith(prefix):
                continue
            branches += 1
            sess = self._sessions.get(session_file or "")
            if sess is not None:
                ev = self._rpc_request(sess, {"type": "get_session_stats"}, timeout=2)
                data = (ev or {}).get("data") or {}
                tk, c = data.get("tokens") or {}, data.get("cost")
            else:
                part = usage_from_session_file(session_file or "")
                tk, c = part["tokens"], part["cost"]
            try:
                cost += float(c or 0)
            except (TypeError, ValueError):
                pass
            for k in totals:
                try:
                    totals[k] += int(tk.get(k) or 0)
                except (TypeError, ValueError):
                    pass
        return {"tokens": totals, "cost": round(cost, 6), "branches": branches}

    def get_thinking_levels(self, map_key: str, branch_uid: str = "") -> dict:
        """Get available thinking levels for the current model."""
        sess = self.get_or_spawn(map_key, branch_uid)
        ev = self._rpc_request(sess, {"type": "get_available_thinking_levels"})
        levels = []
        if ev and ev.get("success"):
            levels = (ev.get("data") or {}).get("levels", [])
        return {"levels": levels}

    def set_thinking_level(self, map_key: str, level: str, branch_uid: str = "") -> bool:
        sess = self.get_or_spawn(map_key, branch_uid)
        ev = self._rpc_request(sess, {"type": "set_thinking_level", "level": level})
        return bool(ev and ev.get("success"))

    # ─── 思考等级锁定（全局：新建脑图/新会话的默认思考等级）───

    def get_thinking_lock(self) -> dict:
        return dict(self._thinking_lock)

    def set_thinking_lock(self, locked: bool, level: str = "") -> dict:
        """锁定/解锁默认思考等级。level 为空时沿用已存等级。"""
        level = (level or "").strip() or self._thinking_lock.get("level") or DEFAULT_THINKING_LEVEL
        self._thinking_lock = {"locked": bool(locked), "level": level}
        self._save_json(THINKING_LOCK_PATH, self._thinking_lock)
        return dict(self._thinking_lock)

    def effective_thinking_level(self) -> str:
        """新 spawn 会话的 --thinking 值：锁定 → 锁定等级；未锁定 → 默认 max。"""
        if self._thinking_lock.get("locked"):
            return self._thinking_lock.get("level") or DEFAULT_THINKING_LEVEL
        return DEFAULT_THINKING_LEVEL

    def _apply_model_pref(self, sess: ChatSession, pref: dict) -> None:
        try:
            self._rpc_request(sess, {
                "type": "set_model",
                "provider": pref["provider"],
                "modelId": pref["modelId"],
            }, timeout=10)
        except Exception:
            pass

    # ─── 面板开关状态（服务端持久化，不依赖浏览器缓存）───

    def get_status(self, map_key: str, branch_uid: str = "") -> dict:
        """Return session streaming status for frontend state recovery."""
        skey = session_key(map_key, branch_uid)
        sess = self._sessions.get(self._mapping.get(skey, "")) if self._mapping.get(skey) else None
        if sess and sess.alive:
            return {"alive": True, "streaming": sess._in_turn}
        return {"alive": False, "streaming": False}

    def get_panel_open(self, map_key: str) -> bool:
        return bool(self._panel_state.get(map_key, False))

    def set_panel_open(self, map_key: str, open_: bool) -> None:
        self._panel_state[map_key] = bool(open_)
        self._save_json(UISTATE_PATH, self._panel_state)

    def restart_all(self) -> int:
        """Key 变更后重启所有空闲的 pi 子进程，让新 key 立即生效。

        进行中（_in_turn）的会话不打断，本回合结束后下次访问自然重建。
        返回重启的会话数。
        """
        with self._lock:
            to_kill = [k for k, s in self._sessions.items() if not s._in_turn]
            for k in to_kill:
                sess = self._sessions.pop(k)
                sess.kill()
            return len(to_kill)

    def _reap_loop(self) -> None:
        while not self._stop_event.wait(60):
            try:
                now = time.time()
                to_kill = []
                with self._lock:
                    for k, s in list(self._sessions.items()):
                        if not s._in_turn and (s._detached or now - s.last_active > IDLE_TIMEOUT or not s.alive):
                            to_kill.append(self._sessions.pop(k))
                for sess in to_kill:
                    try:
                        sess.kill()
                        logger.info("reaped idle session %s", sess.map_key)
                    except Exception:
                        pass
            except Exception as exc:
                logger.warning("reap loop error: %s", exc)

    def on_map_deleted(self, map_key: str) -> None:
        """Clean up in-memory state and active sessions when a map is deleted."""
        prefix = f"{map_key}::"
        to_kill = []
        with self._lock:
            for k in [k for k, s in self._sessions.items() if s.map_key == map_key]:
                to_kill.append(self._sessions.pop(k))
            for k in [k for k in self._mapping if k == map_key or k.startswith(prefix)]:
                self._mapping.pop(k, None)
            for d in (self._turn_before, self._turn_ops, self._call_ctxs, self._lang_pref,
                      self._model_pref, self._panel_state, self._map_snapshot):
                for k in [k for k in d if k == map_key or k.startswith(prefix)]:
                    d.pop(k, None)
            self._map_state.pop(map_key, None)
            self._map_ver.pop(map_key, None)
            self._human_editing.pop(map_key, None)
            self._save_mapping()
        for sess in to_kill:
            try:
                sess.kill()
            except Exception:
                pass

    def on_map_renamed(self, old_key: str, new_key: str) -> None:
        """Migrate in-memory state and mapping keys when a map is renamed."""
        if old_key == new_key:
            return
        old_prefix = f"{old_key}::"
        new_prefix = f"{new_key}::"
        to_kill = []
        with self._lock:
            for k in [k for k, s in self._sessions.items() if s.map_key == old_key]:
                to_kill.append(self._sessions.pop(k))
            for k in [k for k in self._mapping if k == old_key or k.startswith(old_prefix)]:
                val = self._mapping.pop(k)
                nk = new_key if k == old_key else new_prefix + k[len(old_prefix):]
                self._mapping[nk] = val
            for d in (self._model_pref, self._panel_state, self._lang_pref):
                for k in [k for k in d if k == old_key or k.startswith(old_prefix)]:
                    val = d.pop(k)
                    nk = new_key if k == old_key else new_prefix + k[len(old_prefix):]
                    d[nk] = val
            if old_key in self._map_ver:
                self._map_ver[new_key] = self._map_ver.pop(old_key)
            if old_key in self._map_state:
                self._map_state[new_key] = self._map_state.pop(old_key)
            self._human_editing.pop(old_key, None)
            for k in [k for k in self._map_snapshot if k == old_key or k.startswith(old_prefix)]:
                self._map_snapshot.pop(k, None)
            for d in (self._turn_before, self._turn_ops, self._call_ctxs):
                for k in [k for k in d if k == old_key or k.startswith(old_prefix)]:
                    d.pop(k, None)
            self._save_mapping()
        for sess in to_kill:
            try:
                sess.kill()
            except Exception:
                pass

    # ─── 轮次回滚（按对话轮次线性回滚：脑图 + pi session 一起回到那一刻）───

    def record_turn_start(self, map_key: str, branch_uid: str, message: str,
                          sess: ChatSession | None = None) -> None:
        """prompt 时记录轮次起点：用户消息 + jsonl 中 user 消息序号 + 初始化 ops 收集器。

        diff 不再用快照对比推断——改为 mutation 现场直接记录（_turn_ops），
        天然按 session 隔离，不会混入用户手动编辑或其他分支的改动。
        """
        skey = session_key(map_key, branch_uid)
        if sess is None:
            sess = self._sessions.get(self._mapping.get(skey, "")) if self._mapping.get(skey) else None
        if not sess or not sess.session_file:
            return
        self._turn_before[skey] = {
            "user_msg": message or "",
            "ts": time.time(),
            "user_msg_idx": _user_message_count(Path(sess.session_file)) + 1,
        }
        self._turn_ops[skey] = []

    def finalize_turn(self, map_key: str, branch_uid: str) -> None:
        """agent_end 时把本轮 diff 追加进轮次记录（脑图回滚的数据源）。

        diff 来自 _turn_ops（mutation 现场记录），不再事后快照对比。
        """
        skey = session_key(map_key, branch_uid)
        rec = self._turn_before.pop(skey, None)
        diff = self._turn_ops.pop(skey, [])
        sess = self._sessions.get(self._mapping.get(skey, "")) if self._mapping.get(skey) else None
        if not rec or not sess or not sess.session_file:
            return
        sf = Path(sess.session_file)
        if not sf.is_file():
            return
        turns = _load_turns(sess.session_file)
        turns.append({
            "turn_id": uuid.uuid4().hex,
            "user_msg": rec.get("user_msg", ""),
            "ts": rec.get("ts", time.time()),
            "user_msg_idx": rec.get("user_msg_idx", 0),
            "diff": diff,
        })
        _save_turns(sess.session_file, turns)

    def list_turns(self, map_key: str, branch_uid: str = "") -> list[dict]:
        """当前 session 的轮次列表（前端回滚列表用）。

        轮次清单权威来源 = jsonl 的 user 消息（所有 session 天然有，含旧会话）；
        turns.json 的 diff 按 user_msg_idx 附加（有 diff 的轮次脑图可精确回滚）。
        """
        skey = session_key(map_key, branch_uid)
        sess = self._sessions.get(self._mapping.get(skey, "")) if self._mapping.get(skey) else None
        session_file = sess.session_file if sess and sess.session_file else self._mapping.get(skey)
        if not session_file or not Path(session_file).is_file():
            return []
        turns = _load_turns(session_file)
        diff_by_idx = {t.get("user_msg_idx"): (t.get("diff") or []) for t in turns}
        msg_by_idx = {t.get("user_msg_idx"): t.get("user_msg", "") for t in turns}
        out = []
        for um in _user_messages_from_jsonl(Path(session_file)):
            diff = diff_by_idx.get(um["user_msg_idx"], [])
            summary = {"add": 0, "delete": 0, "update_text": 0, "move": 0}
            for x in diff:
                a = x.get("action", "")
                summary[a] = summary.get(a, 0) + 1
            out.append({
                "user_msg_idx": um["user_msg_idx"],
                "user_msg": msg_by_idx.get(um["user_msg_idx"], um["user_msg"]),
                "quoted_list": um.get("quoted_list") or [],
                "quoted": um.get("quoted"),
                "ts": um["ts"],
                "diff_summary": summary,
                "has_diff": bool(diff),
            })
        return out

    def rollback(self, map_key: str, branch_uid: str, user_msg_idx: int) -> dict:
        """回滚到指定轮次（用户发那句话之前）：
        kill pi → 截断 session jsonl → 清轮次记录 → 脑图反向 diff → 保持 mapping。

        轮次 = jsonl 里的 user 消息序号（权威）；diff 可选——有 diff 的轮次
        脑图精确回滚，无 diff（旧会话/未记录）只回滚对话并提示。

        返回 {"ok", "skipped", "user_msg", "map_restored"}。
        """
        skey = session_key(map_key, branch_uid)
        sess = self._sessions.get(self._mapping.get(skey, "")) if self._mapping.get(skey) else None
        session_file = sess.session_file if sess and sess.session_file else self._mapping.get(skey)
        if not session_file or not Path(session_file).is_file():
            return {"ok": False, "error": "session 不存在"}
        before_state = self._map_state.get(map_key)
        turns = _load_turns(session_file)
        # 1. 先定位目标轮次消息再 kill pi —— 找不到目标轮次时不能误杀活跃会话
        lines = Path(session_file).read_text(encoding="utf-8", errors="replace").splitlines()
        cut = None
        user_count = 0
        for i, line in enumerate(lines):
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except Exception:
                continue
            if e.get("type") == "message" and (e.get("message") or {}).get("role") == "user":
                user_count += 1
                if user_count == user_msg_idx:
                    cut = i
                    break
        if cut is None:
            return {"ok": False, "error": "找不到目标轮次消息（session 文件已变化）"}
        # 2. 直接 kill pi（回滚语义 = 回到那轮之前，正在进行的回复本就该丢弃）
        # 注意：先不 pop _sessions——_apply_reverse → _commit_map 要广播
        # mindmap_update 给本 session 的 SSE 订阅者，pop 早了前端画布收不到
        # （toast 成功但界面不刷新）。改图广播完成后才移出活跃池。
        if sess and sess.alive:
            sess.kill()
        self._turn_before.pop(skey, None)
        self._turn_ops.pop(skey, None)
        target_msg = ""
        target_quoted_list = []
        target_quote = None
        ums = _user_messages_from_jsonl(Path(session_file))
        for um in ums:
            if um["user_msg_idx"] == user_msg_idx:
                target_msg = um["user_msg"]
                target_quoted_list = um.get("quoted_list") or []
                target_quote = um.get("quote")
                break
        keep = lines[:cut]
        _atomic_write(Path(session_file), "\n".join(keep) + ("\n" if keep else ""))
        # 3. 收集目标轮及之后的脑图 diff（该轮用户消息之后的 AI 改动都要撤销），
        #    清掉这些轮次记录（目标轮消息已被截断回输入框，不再存在）
        later_diffs = [d for t in turns if (t.get("user_msg_idx") or 0) >= user_msg_idx
                       for d in (t.get("diff") or [])]
        # 分支隔离：旧 turns 数据可能混入其他分支的改动（并发污染 bug）——
        # 回滚只撤销本分支内的改动，避免误删/误改其他分支的节点
        if branch_uid and later_diffs:
            cur_root = _state_root(before_state) if before_state else None
            cur_parents = _index_with_parent(cur_root) if cur_root else {}
            later_diffs = _filter_diff_to_branch(later_diffs, branch_uid, cur_parents)
        turns = [t for t in turns if (t.get("user_msg_idx") or 0) < user_msg_idx]
        _save_turns(session_file, turns)
        # 4. 脑图反向应用（只撤销该 session 的 AI 改动，冲突节点跳过）
        map_restored = bool(later_diffs)
        skipped = _apply_reverse(self, map_key, later_diffs, branch_uid) if later_diffs else []
        # 4.5 广播完成（_commit_map 已发 mindmap_update 给本 session 的 SSE 订阅者），
        #     现在才把 session 移出活跃池——旧 SSE 连接由前端 connectSSE() 重连替换
        self._sessions.pop(session_file, None)
        # 5. mapping 指向同一 session 文件——前端 SSE 重连时 get_or_spawn 加载截断文件
        self._mapping[skey] = session_file
        self._save_mapping()
        # 6. 检查目标轮各引用节点在回滚后的树中是否存在（供前端决定是否放回 chip）
        quoted_list_exists = []
        new_root = None
        try:
            st = self._map_state.get(map_key)
            if st:
                new_root = _state_root(st)
            if new_root is None:
                # 服务重启后未 sync 的脑图：_map_state 为空，从磁盘兜底（回滚已落盘）
                _, file_md, _, _ = _load_doc_for_write(self, map_key)
                new_root = file_md.get("root", file_md)
            uid_index = _index_by_uid(new_root) if new_root else {}
        except Exception:
            uid_index = {}
        for q in target_quoted_list:
            quoted_list_exists.append(bool(q.get("uid") and q["uid"] in uid_index))
        return {
            "ok": True,
            "skipped": skipped,
            "user_msg": target_msg,
            "quoted_list": target_quoted_list,
            "quoted": target_quoted_list[0] if target_quoted_list else None,
            "quote": target_quote,
            "quoted_list_exists": quoted_list_exists,
            "map_restored": map_restored,
            # 回滚后的完整树：_commit_map 已更新 _map_state 为反向应用后的树。
            # 前端用它直接 setData 刷新画布——SSE 广播在 kill 后靠 EventSource
            # 自动重连不可靠（重连晚于广播，旧 queue 已 unsub），响应带树最稳。
            "tree": new_root if map_restored else None,
            "ver": self._map_ver.get(map_key, 0),
            # 回滚净变化（相对回滚前），前端用来展示 "+N -M" 动画
            "stats": _map_uid_stats(before_state, self._map_state.get(map_key)),
        }


def parse_session(path: Path) -> list[dict]:
    """Parse pi session JSONL (v3 tree), return user/assistant messages."""
    entries = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        entries.append(entry)

    # Build tree: find active branch (follow leaf to root)
    by_id: dict[str, dict] = {}
    children: dict[str, list[str]] = {}
    for e in entries:
        eid = e.get("id")
        if not eid:
            continue
        by_id[eid] = e
        pid = e.get("parentId")
        if pid:
            children.setdefault(pid, []).append(eid)

    # Find the leaf (last entry with no children)
    leaf_id = None
    for e in reversed(entries):
        eid = e.get("id")
        if eid and eid not in children:
            leaf_id = eid
            break

    if not leaf_id:
        return []

    # Walk from leaf to root
    branch_ids = set()
    cur = leaf_id
    while cur:
        branch_ids.add(cur)
        cur = by_id.get(cur, {}).get("parentId")

    # Collect messages in order. pi session entries have type "message";
    # the actual role lives in entry["message"]["role"]
    # (user / assistant / toolResult). Assistant content parts are typed
    # "text" / "thinking" / "toolCall" (camelCase, with name + arguments).
    messages = []
    for e in entries:
        eid = e.get("id")
        if eid not in branch_ids:
            continue
        if e.get("type") != "message":
            continue
        msg = e.get("message", {})
        role = msg.get("role")
        if role == "user":
            text = ""
            content = msg.get("content", "")
            if isinstance(content, str):
                text = content
            elif isinstance(content, list):
                text = " ".join(
                    c.get("text", "") for c in content
                    if isinstance(c, dict) and c.get("type") == "text"
                )
            messages.append({"role": "user", "text": text})
        elif role == "assistant":
            content = msg.get("content", [])
            text_parts = []
            tool_calls = []
            if isinstance(content, list):
                for c in content:
                    if isinstance(c, dict):
                        if c.get("type") == "text":
                            text_parts.append(c.get("text", ""))
                        elif c.get("type") == "toolCall":
                            tool_calls.append({
                                "name": c.get("name", ""),
                                "args": c.get("arguments", {}),
                            })
            messages.append({
                "role": "assistant",
                "text": "\n".join(text_parts),
                "tool_calls": tool_calls if tool_calls else None,
            })

    return messages


# ─── Mind-map state sync / diff / apply ───

_HTML_TAG_RE = re.compile(r"<[^>]+>")


def _strip_html(text: str) -> str:
    return _HTML_TAG_RE.sub("", text or "").strip()


def slim_tree(
    node: dict,
    depth: int = 0,
    lines: list[str] | None = None,
    text_limit: int = 0,
    note_limit: int = 0,
    show_child_count: bool = False,
) -> str:
    """Render a mind-map node tree as indented plain text with uids.

    Every node's data.uid (if present) is shown as ``#uid`` so the AI can
    address nodes precisely. HTML tags are stripped from node text.
    节点的备注/超链接/标签/图片也一并展示——它们是内容，不只是元数据。

    渐进式披露参数：
    - text_limit > 0：节点文本截断到该长度（加 … 省略号）
    - note_limit > 0：备注截断；-1：备注只显示〔含备注〕标记，不显示内容
    - show_child_count：行尾追加子节点数 [N]，骨架导航用
    """
    if lines is None:
        lines = []
    data = node.get("data", {}) if isinstance(node, dict) else {}
    text = _strip_html(data.get("text", ""))
    if text_limit and len(text) > text_limit:
        text = text[:text_limit] + "…"
    uid = data.get("uid", "")
    prefix = "  " * depth
    suffix = f"  #{uid}" if uid else ""
    extras = []
    note = _strip_html(data.get("note", ""))
    if note:
        if note_limit == -1:
            extras.append("含备注")
        elif note_limit and len(note) > note_limit:
            extras.append(f"备注: {note[:note_limit]}…")
        else:
            extras.append(f"备注: {note[:500]}")
    if data.get("hyperlink"):
        extras.append(f"链接: {data['hyperlink']}")
    if data.get("tag"):
        tag = data["tag"]
        extras.append(f"标签: {tag if isinstance(tag, str) else json.dumps(tag, ensure_ascii=False)}")
    if data.get("image"):
        size = data.get("imageSize") or {}
        w, h = size.get("width"), size.get("height")
        extras.append(f"含图片 {w}x{h}" if w and h else "含图片")
    extra_str = (f"  〔{'；'.join(extras)}〕") if extras else ""
    count_str = ""
    if show_child_count:
        n = len(node.get("children", []) or [])
        if n:
            count_str = f"  [{n}子]"
    lines.append(f"{prefix}- {text}{suffix}{count_str}{extra_str}")
    for child in node.get("children", []) or []:
        slim_tree(child, depth + 1, lines, text_limit, note_limit, show_child_count)
    return "\n".join(lines)


def _index_by_uid(node: dict, out: dict[str, dict] | None = None) -> dict[str, dict]:
    """Flatten tree → {uid: node} for nodes that carry data.uid."""
    if out is None:
        out = {}
    if isinstance(node, dict):
        data = node.get("data", {})
        uid = data.get("uid")
        if uid:
            out[uid] = node
        for child in node.get("children", []) or []:
            _index_by_uid(child, out)
    return out


def _index_with_parent(node: dict, parent_uid: str = "", out: dict | None = None) -> dict:
    """Flatten tree → {uid: parent_uid}，用于检测节点移动。"""
    if out is None:
        out = {}
    if isinstance(node, dict):
        uid = node.get("data", {}).get("uid")
        if uid:
            out[uid] = parent_uid
        for child in node.get("children", []) or []:
            _index_with_parent(child, uid, out)
    return out


def _node_summary(node: dict) -> dict:
    data = node.get("data", {}) if isinstance(node, dict) else {}
    return {"uid": data.get("uid", ""), "text": _strip_html(data.get("text", ""))}


def _snapshot_project(root: dict | None) -> dict:
    """提取用于 diff 对比的轻量投影：仅保留 {uid: {text, note, parent}}，跳过 imgMap 等大负载。"""
    if not isinstance(root, dict):
        return {"_proj": True, "nodes": {}}
    idx = _index_by_uid(root)
    par = _index_with_parent(root)
    nodes: dict[str, dict[str, str]] = {}
    for uid, node in idx.items():
        data = node.get("data", {}) if isinstance(node, dict) else {}
        if not isinstance(data, dict):
            data = {}
        nodes[uid] = {
            "text": _strip_html(data.get("text", "")),
            "note": _strip_html(data.get("note", "")),
            "parent": par.get(uid, ""),
        }
    return {"_proj": True, "nodes": nodes}


def _snapshot_nodes(snapshot: dict | None, branch_uid: str = "") -> dict[str, dict[str, str]]:
    """兼容轻量投影快照与旧版原始树快照，返回 {uid: {text, note, parent}}。"""
    if isinstance(snapshot, dict) and snapshot.get("_proj") and isinstance(snapshot.get("nodes"), dict):
        return snapshot["nodes"]
    old_root = _state_root(snapshot)
    if branch_uid and isinstance(old_root, dict) and old_root.get("data", {}).get("uid") != branch_uid:
        old_scope = _extract_branch_root(old_root, branch_uid)
        old_root = old_scope if old_scope is not None else {"data": {}, "children": []}
    return _snapshot_project(old_root if isinstance(old_root, dict) else None)["nodes"]


def _ensure_map_state(manager: ChatSessionManager, key: str) -> None:
    """_map_state 为空时从磁盘文件加载 mindMapData（服务重启兜底）。

    正常情况下前端 sync 会推最新 UI 状态；重启后没有 sync 时，
    读取路径（outline/diff/subtree）用磁盘上最近落盘的数据兜底，
    避免 AI 拿到 "no map state synced yet" 报错。
    """
    if manager._map_state.get(key):
        return
    fpath = Path(PROJECT_CWD) / key
    if key.endswith(".smm.json") and fpath.is_file():
        try:
            doc = json.loads(fpath.read_text(encoding="utf-8"))
            md = doc.get("mindMapData") or {}
            if md:
                manager._map_state[key] = md
                # 清掉该脑图所有快照（root 键 key + 分支键 key::branch）：
                # 磁盘兜底加载意味着状态可能整体变化，旧快照会误报 diff
                for sk in list(manager._map_snapshot):
                    if sk == key or sk.startswith(key + "::"):
                        manager._map_snapshot.pop(sk, None)
        except Exception:
            pass


def _extract_branch_root(root: dict, branch_uid: str) -> dict | None:
    """从全树提取以 branch_uid 为根的子树节点（含全部后代）。

    收紧隔离后分支 agent 的读视野 = 该子树：get_mindmap / get_subtree /
    diff 都以它作为"根"。分支被删除后返回 None（前端 _branch_deleted 标记）。
    """
    if not branch_uid:
        return root
    if not isinstance(root, dict):
        return None
    if (root.get("data") or {}).get("uid") == branch_uid:
        return root
    for c in root.get("children", []) or []:
        r = _extract_branch_root(c, branch_uid)
        if r is not None:
            return r
    return None


def outline_tree(manager: ChatSessionManager, key: str, branch_uid: str = "") -> dict:
    """骨架模式：完整结构 + 截断文本 + 子节点数，保证大图也不会爆 token。

    渐进式披露的入口——AI 用骨架导航定位分支，细节再调 subtree_slim。
    分支收紧（2026-09-03）：branch_uid 非空时视野 = 以分支根为根的子树
    （只返回分支内容，不再返回整张脑图）。root agent（空）保持全图。
    """
    _ensure_map_state(manager, key)
    current = manager._map_state.get(key)
    if current is None:
        return {"error": "no map state synced yet; frontend must POST /api/chat/{key}/sync first"}
    root = _state_root(current)
    if not isinstance(root, dict):
        return {"error": "脑图为空"}
    if branch_uid:
        scope = _extract_branch_root(root, branch_uid)
        if scope is None:
            return {"error": "你的分支不存在或已被删除（根节点 uid 不在脑图中）"}
        return {
            "mode": "outline",
            "scope": "branch",
            "branch_uid": branch_uid,
            "node_count": len(_index_by_uid(scope)),
            "tree": slim_tree(scope, text_limit=60, note_limit=-1, show_child_count=True),
            "hint": "这是你分支「" + _strip_html(scope.get("data", {}).get("text", "")) + "」的骨架（仅你的分支内容）。需要分支内某节点的完整内容时调 get_subtree(uid)。",
        }
    return {
        "mode": "outline",
        "node_count": len(_index_by_uid(root)),
        "tree": slim_tree(root, text_limit=60, note_limit=-1, show_child_count=True),
        "hint": "骨架：文本截断 60 字符、备注只显示标记。定位目标分支后调 get_subtree(uid) 取完整内容。",
    }


def _find_path(root: dict, uid: str, path: list[str] | None = None) -> list[str] | None:
    """返回从根到 uid 节点的文本路径（不含目标自身）。找不到返回 None。"""
    if path is None:
        path = []
    if not isinstance(root, dict):
        return None
    data = root.get("data", {}) if isinstance(root, dict) else {}
    if data.get("uid") == uid:
        return path
    text = _strip_html(data.get("text", "")) or "(空)"
    for child in root.get("children", []) or []:
        res = _find_path(child, uid, path + [text])
        if res is not None:
            return res
    return None


def node_image(manager: ChatSessionManager, key: str, uid: str, branch_uid: str = "") -> dict:
    """读取节点图片（base64 + 真实尺寸），供 agent 的 get_node_image 工具看图。

    分支收紧与 subtree 一致：分支 agent 只能读自己分支内的节点；但 imgMap 在
    全图根节点上，所以 key 解析始终用全图根（否则分支内节点图片查不到数据）。
    """
    _ensure_map_state(manager, key)
    current = manager._map_state.get(key)
    if current is None:
        return {"error": "no map state synced yet; frontend must POST /api/chat/{key}/sync first"}
    full_root = _state_root(current)
    if not isinstance(full_root, dict):
        return {"error": "脑图为空"}
    if branch_uid:
        scope = _extract_branch_root(full_root, branch_uid)
        if scope is None:
            return {"error": "你的分支不存在或已被删除（根节点 uid 不在脑图中）"}
        node = _index_by_uid(scope).get(uid)
        if node is None:
            return {"error": f"uid {uid} 不在你的分支内（你只能读取分支根 {branch_uid} 及其子孙节点）"}
    else:
        node = _index_by_uid(full_root).get(uid)
        if node is None:
            return {"error": f"uid {uid} 不存在（脑图已变化？重新调 get_mindmap 拿最新骨架）"}
    data = node.get("data") or {}
    src = _node_image_src(node, full_root)
    if not src:
        if data.get("image"):
            return {"error": "该节点的图片数据已丢失（引用的 imgMap key 不存在），可能是历史数据损坏"}
        return {"error": "该节点没有图片（get_mindmap / get_subtree 里带〔含图片〕的节点才有）"}
    payload, err = _image_payload(src)
    if payload is None:
        return {"error": f"图片读取失败：{err}"}
    size = data.get("imageSize") or {}
    return {
        "uid": uid,
        "text": _strip_html(data.get("text", ""))[:200],
        "mime": payload["mime"],
        "width": int(size.get("width") or payload["width"] or 0),
        "height": int(size.get("height") or payload["height"] or 0),
        "bytes": payload["bytes"],
        "data": payload["b64"],
    }


def subtree_slim(manager: ChatSessionManager, key: str, uid: str, branch_uid: str = "") -> dict:
    """取某个节点下的完整子树（含备注/链接，文本不截断），带面包屑路径。

    渐进式披露的第二层：AI 用骨架定位 uid 后，这里拿该分支的完整内容。
    分支收紧（2026-09-03）：branch_uid 非空时只允许读取分支内的节点
    （uid 必须在分支子树内），分支外的 uid 一律拒绝——不能通过
    get_subtree 窥探其他分支内容。
    """
    _ensure_map_state(manager, key)
    current = manager._map_state.get(key)
    if current is None:
        return {"error": "no map state synced yet; frontend must POST /api/chat/{key}/sync first"}
    full_root = _state_root(current)
    if not isinstance(full_root, dict):
        return {"error": "脑图为空"}
    if branch_uid:
        # 分支 agent：只能读分支子树内的节点
        scope = _extract_branch_root(full_root, branch_uid)
        if scope is None:
            return {"error": "你的分支不存在或已被删除（根节点 uid 不在脑图中）"}
        idx = _index_by_uid(scope)
        node = idx.get(uid)
        if node is None:
            # uid 可能在脑图其他分支（骨架里不该出现，防御直接拒绝）
            return {"error": f"uid {uid} 不在你的分支内（你只能读取分支根 {branch_uid} 及其子孙节点）"}
        path = _find_path(scope, uid) or []
    else:
        idx = _index_by_uid(full_root)
        node = idx.get(uid)
        if node is None:
            return {"error": f"uid {uid} 不存在（脑图已变化？重新调 get_mindmap 拿最新骨架）"}
        path = _find_path(full_root, uid) or []
    self_text = _strip_html(node.get("data", {}).get("text", "")) or "(空)"
    return {
        "uid": uid,
        "path": " > ".join([p for p in path] + [self_text]),
        "node_count": len(_index_by_uid(node)),
        "tree": slim_tree(node, text_limit=0, note_limit=500),
    }


# ─── 跨图 / 整图只读（peer read）───
# 与 agent 自己的分支视野分开：这里**只读磁盘**，不经过 _map_state，
# 也不提供任何写能力（写仍然只能走 apply_ops / apply，它们限本图本分支）。
# 用途：agent 想参考别的分支 / 别的脑图做判断时，读一份不会脏的副本。

def disk_root(map_key: str) -> dict | None:
    """从磁盘读脑图根节点（只读）。文件不存在/解析失败返回 None。"""
    if not map_key or not map_key.endswith(".smm.json"):
        return None
    fpath = Path(PROJECT_CWD) / map_key
    if not fpath.is_file():
        return None
    try:
        doc = json.loads(fpath.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("peek read %s failed: %s", map_key, exc)
        return None
    return _state_root(doc.get("mindMapData") or {})


def peek_outline(map_key: str, branch_uid: str = "") -> dict:
    """只读骨架：整张图（或其中某个分支子树）。跨图、跨分支都走这里。"""
    root = disk_root(map_key)
    if not isinstance(root, dict):
        return {"error": f"脑图 {map_key} 不存在或无法读取（先用 list_maps 确认文件名）"}
    scope = _extract_branch_root(root, branch_uid) if branch_uid else root
    if not isinstance(scope, dict):
        return {"error": f"分支 {branch_uid} 在 {map_key} 中不存在"}
    label = _strip_html(scope.get("data", {}).get("text", "")) or "(空)"
    return {
        "mode": "outline",
        "readonly": True,
        "map_key": map_key,
        "scope": "branch" if branch_uid else "map",
        "branch_uid": branch_uid or "",
        "node_count": len(_index_by_uid(scope)),
        "tree": slim_tree(scope, text_limit=60, note_limit=-1, show_child_count=True),
        "hint": f"只读视图（{map_key} / {label}）。定位到目标节点后用 get_subtree(uid, map_key=...) 拿完整内容；这里的内容不能修改。",
    }


def peek_subtree(map_key: str, uid: str, branch_uid: str = "") -> dict:
    """只读详细子树（跨图 / 跨分支）。与 subtree_slim 输出格式一致。"""
    root = disk_root(map_key)
    if not isinstance(root, dict):
        return {"error": f"脑图 {map_key} 不存在或无法读取"}
    scope = _extract_branch_root(root, branch_uid) if branch_uid else root
    if not isinstance(scope, dict):
        return {"error": f"分支 {branch_uid} 在 {map_key} 中不存在"}
    node = _index_by_uid(scope).get(uid)
    if node is None:
        return {"error": f"uid {uid} 不在 {map_key} 的该范围内（重新调 get_mindmap 拿最新骨架）"}
    path = _find_path(scope, uid) or []
    self_text = _strip_html(node.get("data", {}).get("text", "")) or "(空)"
    return {
        "uid": uid,
        "readonly": True,
        "map_key": map_key,
        "path": " > ".join([p for p in path] + [self_text]),
        "node_count": len(_index_by_uid(node)),
        "tree": slim_tree(node, text_limit=0, note_limit=500),
    }


_READABLE_MAPS_CACHE: dict[str, tuple[int, int, int]] = {}


def list_readable_maps() -> list[dict]:
    """列出可读的脑图文件：文件名 + 节点数（只读跨图时用来确认目标）。"""
    out = []
    base = Path(PROJECT_CWD)
    if not base.is_dir():
        return out
    for fpath in sorted(base.glob("*.smm.json")):
        try:
            st = fpath.stat()
        except OSError:
            continue
        cache_key = str(fpath)
        sig = (st.st_mtime_ns, st.st_size)
        cached = _READABLE_MAPS_CACHE.get(cache_key)
        if cached is not None and cached[:2] == sig:
            nodes = cached[2]
        else:
            root = disk_root(fpath.name)
            nodes = len(_index_by_uid(root)) if isinstance(root, dict) else 0
            _READABLE_MAPS_CACHE[cache_key] = (st.st_mtime_ns, st.st_size, nodes)
        out.append({
            "map_key": fpath.name,
            "nodes": nodes,
            "size_kb": round(st.st_size / 1024),
            "mtime": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
        })
    out.sort(key=lambda m: -m["nodes"])
    return out


def search_nodes(query: str, map_key: str = "", limit: int = 20) -> dict:
    """按文本搜索节点（只读）。map_key 为空则搜所有脑图（有上限）。

    用途：只知道节点名字、不知道 uid 时定位（如 Codex “图 B 里找接口字段”）。
    返回命中节点的 uid / 所在图 / 路径 / 文本片段，供消歧后再用 peek_subtree 展开。
    """
    q = (query or "").strip().lower()
    if not q:
        return {"error": "query 不能为空"}
    try:
        limit = max(1, min(int(limit or 20), 100))
    except (TypeError, ValueError):
        limit = 20
    if map_key:
        maps = [map_key]
    else:
        base = Path(PROJECT_CWD)
        maps = [p.name for p in sorted(base.glob("*.smm.json"))] if base.is_dir() else []
    hits = []
    scanned = 0
    for mk in maps:
        root = disk_root(mk)
        if not isinstance(root, dict):
            continue
        idx = _index_by_uid(root)
        scanned += len(idx)
        for uid, node in idx.items():
            data = node.get("data") if isinstance(node, dict) else None
            if not isinstance(data, dict):
                continue
            text = _strip_html(data.get("text", ""))
            if q not in text.lower():
                continue
            path = _find_path(root, uid) or []
            hits.append({
                "map_key": mk,
                "uid": uid,
                "text": text[:80],
                "path": " > ".join(path[-4:]),
                "children": len(node.get("children") or []),
            })
            if len(hits) >= limit:
                return {"readonly": True, "query": query, "scanned": scanned,
                        "hits": hits, "truncated": True,
                        "hint": "结果已截断：缩小关键词或指定 map_key"}
    return {"readonly": True, "query": query, "scanned": scanned, "hits": hits, "truncated": False}


def _state_root(current):
    """从 _map_state 值中安全取根节点树。

    _map_state 期望标准 mindMapData 结构 {root, theme?, ...}，但历史数据/前端
    异常可能存成纯节点树 {data, children, root?}（root 是 copyRenderTree 复制
    出来的冗余字段，值是旧快照）。这里统一防御：
    - root 存在且是节点树（有 data key）→ 取 root
    - 否则认为 current 本身就是节点树
    """
    if isinstance(current, dict):
        r = current.get("root")
        if isinstance(r, dict) and isinstance(r.get("data"), dict):
            return r
    return current


def sync_map(manager: ChatSessionManager, key: str, data: dict) -> None:
    """Frontend pushes the latest mindMapData for a map key.

    前端 syncMap() 调 mindMap.getData()（无参），返回的是纯节点树
    {data, children}，没有 root key。但 _commit_map 等下游代码期望
    _map_state 里是标准 mindMapData 结构 {root, theme?, ...}。
    这里统一规范化：如果传入的 data 有 'data' key（节点树），就包装成
    {root: data}。

    注意：不能只用 "root" not in data 判断——copyRenderTree 会把渲染根节点
    的非 data/children 字段（包括可能存在的 root 冗余字段）复制进输出，
    导致节点树自带 root key，规范化被绕过（AI 读到旧快照，看不到新节点）。
    判断依据改为"data['data'] 是 dict（节点树特征）"，并顺带清掉冗余字段。
    """
    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        node = dict(data)
        node.pop("root", None)
        node.pop("smmVersion", None)
        data = {"root": node}
    manager._map_state[key] = data


def diff_map(manager: ChatSessionManager, key: str, branch_uid: str = "") -> dict:
    """Diff current map state vs the AI-synced snapshot (by uid).

    快照按 (map, branch) 隔离：每个 agent 的 diff 快照独立前移，
    避免 A 调过 get_mindmap_diff 后 B 的增量感知被清空（多 agent 并行关键）。

    分支收紧（2026-09-03）：branch_uid 非空时，快照和对比都限定在
    **分支子树**内——分支 agent 只能感知自己分支的变化，其他分支的
    增删改对它完全不可见（首轮 full 也返回分支子树而非整图）。

    First call (no snapshot): returns the full slim tree and creates the
    snapshot. Subsequent calls return added/removed/changed lists and then
    update the snapshot to the current state.
    """
    _ensure_map_state(manager, key)
    current = manager._map_state.get(key)
    if current is None:
        return {"error": "no map state synced yet; frontend must POST /api/chat/{key}/sync first"}
    full_root = _state_root(current)
    snap_key = session_key(key, branch_uid)
    snapshot = manager._map_snapshot.get(snap_key)

    if branch_uid:
        # 分支 agent：视图 = 分支子树；快照也按分支子树投影存
        scope = _extract_branch_root(full_root, branch_uid) if isinstance(full_root, dict) else None
        if scope is None:
            return {"error": "你的分支不存在或已被删除（根节点 uid 不在脑图中）"}
        if snapshot is None:
            manager._map_snapshot[snap_key] = _snapshot_project(scope)
            return {
                "full": True,
                "scope": "branch",
                "branch_uid": branch_uid,
                "tree": slim_tree(scope, text_limit=60, note_limit=-1, show_child_count=True),
                "node_count": len(_index_by_uid(scope)),
                "hint": "首轮返回你分支的骨架（仅你的分支内容）。需要分支内某节点完整内容时调 get_subtree(uid)。",
            }
        root = scope
    else:
        root = full_root
        if snapshot is None:
            manager._map_snapshot[snap_key] = _snapshot_project(root if isinstance(root, dict) else None)
            return {
                "full": True,
                "tree": slim_tree(root, text_limit=60, note_limit=-1, show_child_count=True) if isinstance(root, dict) else "",
                "node_count": len(_index_by_uid(root)) if isinstance(root, dict) else 0,
                "hint": "首轮返回骨架（文本截断 60 字符、备注只显示标记）。需要某分支完整内容时调 get_subtree(uid)。",
            }

    cur_nodes = _snapshot_project(root if isinstance(root, dict) else None)["nodes"]
    old_nodes = _snapshot_nodes(snapshot, branch_uid)
    added, removed, changed = [], [], []
    for uid, cur_info in cur_nodes.items():
        old_info = old_nodes.get(uid)
        if old_info is None:
            added.append({"uid": uid, "text": cur_info["text"]})
            continue
        old_text = old_info.get("text", "")
        new_text = cur_info["text"]
        old_note = old_info.get("note", "")
        new_note = cur_info["note"]
        old_parent = old_info.get("parent", "")
        new_parent = cur_info["parent"]
        moved = old_parent != new_parent
        if old_text != new_text or old_note != new_note or moved:
            entry: dict = {"uid": uid, "old_text": old_text, "new_text": new_text}
            if old_note != new_note:
                entry["old_note"] = old_note
                entry["new_note"] = new_note
            if moved:
                entry["moved"] = True
                entry["old_parent"] = old_parent
                entry["new_parent"] = new_parent
            changed.append(entry)
    for uid, old_info in old_nodes.items():
        if uid not in cur_nodes:
            removed.append({"uid": uid, "text": old_info.get("text", "")})
    # Snapshot moves forward with every diff — per (map, branch) 使用轻量投影（不含 imgMap 等大负载）
    manager._map_snapshot[snap_key] = {"_proj": True, "nodes": cur_nodes}
    return {"full": False, "added": added, "removed": removed, "changed": changed}


def _validate_tree(node, path: str = "root") -> str | None:
    if not isinstance(node, dict):
        return f"{path}: node must be an object"
    if "data" not in node or not isinstance(node["data"], dict):
        return f"{path}: missing/invalid 'data' object"
    children = node.get("children", [])
    if not isinstance(children, list):
        return f"{path}: 'children' must be a list"
    for i, child in enumerate(children):
        err = _validate_tree(child, f"{path}.children[{i}]")
        if err:
            return err
    return None


def _load_doc_for_write(manager: ChatSessionManager, key: str):
    """加载脑图用于写入。返回 (doc, mindMapData, old_by_uid, fpath)。

    信封（theme/layout/view 等）和节点树都以磁盘文件为准。
    如果 _map_state 中包含磁盘上不存在的新节点（用户在 UI 中新增
    但尚未保存），把它们合并到 uid 索引中，确保 apply_ops 能操作。
    """
    doc, file_md = {}, {}
    fpath = Path(PROJECT_CWD) / key
    if key.endswith(".smm.json") and fpath.is_file():
        try:
            doc = json.loads(fpath.read_text(encoding="utf-8"))
            file_md = doc.get("mindMapData") or {}
        except Exception as exc:
            logger.warning("read %s failed: %s", key, exc)
    if not file_md:
        # 磁盘文件不存在/为空时退化为内存状态（深拷贝，避免提交前修改污染 _map_state）
        current = manager._map_state.get(key) or {}
        file_md = copy.deepcopy(current) if isinstance(current, dict) else {}

    # 用磁盘树构建 uid 索引
    disk_root = file_md.get("root", file_md)
    old_by_uid = _index_by_uid(disk_root if isinstance(disk_root, dict) else {})

    # 把 _map_state 中磁盘上没有的节点补进索引（用户 UI 新增未落盘的节点）
    mem_state = manager._map_state.get(key)
    if mem_state and isinstance(mem_state, dict):
        mem_root = mem_state.get("root", mem_state)
        if isinstance(mem_root, dict):
            mem_index = _index_by_uid(mem_root)
            for uid, node in mem_index.items():
                if uid not in old_by_uid:
                    old_by_uid[uid] = node

    return doc, file_md, old_by_uid, fpath


def _replace_with_retry(tmp_path: Path, path: Path) -> None:
    """Atomically replace target path, retrying briefly on Windows sharing violations."""
    attempts = 3 if os.name == "nt" else 1
    for idx in range(attempts):
        try:
            os.replace(tmp_path, path)
            return
        except PermissionError:
            if idx == attempts - 1:
                raise
            time.sleep(0.02 * (idx + 1))


def _atomic_write(path: Path, text: str) -> None:
    """原子写盘：写同目录唯一临时文件再 os.replace，避免并发写盘损坏或 Windows 冲突。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as f:
            tmp_path = Path(f.name)
            f.write(text)
        _replace_with_retry(tmp_path, path)
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
        raise


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """原子写二进制文件（如 .xmind）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as f:
            tmp_path = Path(f.name)
            f.write(data)
        _replace_with_retry(tmp_path, path)
    except Exception:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
        raise


def _collect_uids(root: dict, out: set) -> None:
    uid = (root.get("data") or {}).get("uid")
    if uid:
        out.add(uid)
    for c in root.get("children", []) or []:
        _collect_uids(c, out)


def _front_covers_disk(front_root: dict, disk_root: dict) -> bool:
    """前端画布是否包含磁盘所有节点（uid 集合）。是 → 前端是完整视图，
    用户删除/移动/顺序都是真实意图，保存直接覆盖（零副作用，不 merge）。"""
    f, d = set(), set()
    _collect_uids(front_root, f)
    _collect_uids(disk_root, d)
    return d <= f


def _merge_save_tree(disk_root: dict, front_root: dict) -> dict:
    """前端保存 merge（仅当前端落后于磁盘、含 AI 未同步改动时调用）。

    背景（2026-08-02 movexbot 多 session 并发）：前端 saveMindMapData 用
    画布整树覆盖写盘，如果画布没同步 AI 的改动（SSE 未连/未刷新），
    AI 刚写盘的节点会被覆盖丢失。merge 规则（用户意图优先）：
    - children 顺序以**前端**为准（用户移动/排序不丢）
    - 同 uid → 取前端 data，子节点递归 merge
    - 磁盘独有节点（AI 新增、前端未同步）→ 追加到末尾（保留 AI 改动）
    代价：用户删除的节点若磁盘仍有会复活（AI 协作场景防丢为主）。
    """
    if not isinstance(disk_root, dict) or "data" not in disk_root:
        return front_root
    if not isinstance(front_root, dict) or "data" not in front_root:
        return disk_root
    front_children = front_root.get("children", []) or []
    disk_by_uid = {}
    for c in disk_root.get("children", []) or []:
        uid = (c.get("data") or {}).get("uid")
        if uid:
            disk_by_uid[uid] = c
    merged_children = []
    for c in front_children:
        uid = (c.get("data") or {}).get("uid")
        if uid and uid in disk_by_uid:
            merged_children.append(_merge_save_tree(disk_by_uid.pop(uid), c))
        else:
            merged_children.append(c)  # 前端独有（用户新增）
    for c in disk_by_uid.values():
        merged_children.append(c)  # 磁盘独有（AI 新增）追加
    return {
        "data": front_root.get("data", disk_root.get("data", {})),
        "children": merged_children,
    }


def _lca_uid(uids: list[str], root: dict | None) -> str:
    """给定一批节点 uid，返回它们的最小公共祖先（含自身）的 uid；找不到返回空。

    用于切换 session 时对焦到『最近一次改图那批节点的根节点』：
    - 单节点 → 它自己
    - 同一分支内多个节点 → 包含它们的最小子树根
    - 节点已被删除 / 不在树里 → 跳过（全跳过则返回空）
    """
    if not uids or root is None:
        return ""
    parent: dict[str, str] = {}

    def walk(n: dict, p: str) -> None:
        uid = (n.get("data") or {}).get("uid") or ""
        if uid:
            parent[uid] = p
        for c in n.get("children") or []:
            walk(c, uid)

    walk(root, "")
    chains: list[list[str]] = []
    for u in uids:
        chain, cur = [], u
        while cur and cur in parent:
            chain.append(cur)
            cur = parent[cur]
        if chain:
            chains.append(chain)
    if not chains:
        return ""
    base = chains[0]
    others = [set(c) for c in chains[1:]]
    for n in base:  # 自身 → 根，第一个同时出现在所有链里的就是最深公共祖先
        if all(n in s for s in others):
            return n
    return ""


def _map_uid_stats(old_state, new_state) -> dict:
    """对比两次 mindMapData 状态的 uid 集合，统计 added/removed/updated 数量。

    前端 mindmap_update 用它显示 "+N -M" 动画提示；updated 按 data.text 变化粗算。
    """
    old_root = _state_root(old_state) if old_state else None
    new_root = _state_root(new_state)
    old_idx = _index_by_uid(old_root) if old_root else {}
    new_idx = _index_by_uid(new_root)
    old_uids = set(old_idx)
    new_uids = set(new_idx)
    added = len(new_uids - old_uids)
    removed = len(old_uids - new_uids)
    updated = 0
    for uid in old_uids & new_uids:
        ot = (old_idx.get(uid) or {}).get("data", {}).get("text")
        nt = (new_idx.get(uid) or {}).get("data", {}).get("text")
        if ot != nt:
            updated += 1
    return {"added": added, "removed": removed, "updated": updated}


def _broadcast_map_update(manager: ChatSessionManager, key: str, new_data: dict, old_state: dict | None, source: str = "ai", branch_uid: str = "") -> None:
    """广播 mindmap_update 给同脑图的所有 SSE 会话（root + 各分支）。

    当前只由 AI 写盘（_commit_map）调用：让并行工作的其他 agent 前端
    实时看到结构变化。带 ver 供前端对齐画布版本，带 stats 供前端播放
    修改提示，带 branch（写者分支）供前端区分「本会话自己的改图」vs
    「其他分支的改图」——气泡提示只在来源匹配当前选中会话时显示。
    ⚠️ 不要给前端人类保存广播（v0.1.25 实测：广播回自己会触发 updateData
    重建画布，折叠弹开/Tab 节点被删）。
    """
    stats = _map_uid_stats(old_state, new_data)
    event = json.dumps(
        {"type": "mindmap_update", "tree": new_data.get("root"),
         "ver": manager._map_ver[key], "stats": stats, "source": source,
         "branch": branch_uid},
        ensure_ascii=False,
    )
    for sess in list(manager._sessions.values()):
        if sess.map_key == key:
            # 缓存最近一次改图广播：SSE 重连时 subscribe(replay) 重放兜底
            with sess.lock:
                sess.last_map_event = event
                listeners = list(sess.listeners)
            for q in listeners:
                _put_queue(q, event, critical=True)


def _ensure_map_ver_cs(manager: ChatSessionManager, key: str) -> int:
    """返回脑图当前写版本。内存中没有时从磁盘 _comind_ver 恢复（服务重启场景）。"""
    ver = manager._map_ver.get(key)
    if ver is not None:
        return ver
    fpath = Path(PROJECT_CWD) / key
    disk_ver = 0
    if fpath.is_file():
        try:
            doc = json.loads(fpath.read_text(encoding="utf-8"))
            raw_ver = doc.get("_comind_ver", 0)
            disk_ver = raw_ver if isinstance(raw_ver, int) and not isinstance(raw_ver, bool) else 0
        except Exception:
            pass
    manager._map_ver[key] = disk_ver
    return disk_ver


def _commit_map(manager: ChatSessionManager, key: str, doc: dict, new_data: dict, branch_uid: str = "") -> None:
    """提交新 mindMapData：更新内存、备份、落盘、SSE 广播。

    branch_uid 是写者（哪个 agent 提交的）。写者自己的 diff 快照前移
    （自己改的不会重复出现在自己的 diff 里）；其他 agent 的快照不动，
    这样它们下一次 get_mindmap_diff 能看到本次变化（多 agent 协作关键）。
    """
    old_state = manager._map_state.get(key)
    manager._map_state[key] = new_data
    manager._map_ver[key] = _ensure_map_ver_cs(manager, key) + 1
    writer_key = session_key(key, branch_uid)
    if branch_uid:
        # 分支写者：diff 快照只前移自己的分支子树投影（分支收紧 2026-09-03）——
        # 避免把其他分支的并发改动误算进自己分支的 diff，也不拷贝 imgMap 大负载
        wscope = _extract_branch_root(_state_root(new_data), branch_uid) if isinstance(new_data, dict) else None
        manager._map_snapshot[writer_key] = _snapshot_project(
            wscope if wscope is not None else _state_root(new_data)
        )
    else:
        manager._map_snapshot[writer_key] = _snapshot_project(_state_root(new_data))
    # 落盘（原子写）
    fpath = Path(PROJECT_CWD) / key
    if key.endswith(".smm.json"):
        try:
            if fpath.is_file():
                backup = fpath.with_suffix(fpath.suffix + ".aibak")
                shutil.copyfile(fpath, backup)
            doc["mindMapData"] = new_data
            doc["_comind_ver"] = manager._map_ver[key]
            _atomic_write(fpath, json.dumps(doc, ensure_ascii=False, indent=2))
        except Exception as exc:
            # 写盘失败绝不能静默：apply_ops 会返回成功而磁盘没写（假成功），
            # agent 以为更新了实际丢失——用 error 级别留痕
            logger.error("persist %s failed: %s", key, exc)
    # 广播 mindmap_update 给同脑图的所有 agent 会话（root + 各分支），
    # 让并行工作的其他 agent 前端实时看到结构变化；带 ver 供前端对齐画布版本，
    # 带 stats 供前端播放 "+N -M" 修改动画（不闪的增量更新提示）
    _broadcast_map_update(manager, key, new_data, old_state, source="ai", branch_uid=branch_uid)


def apply_map(manager: ChatSessionManager, key: str, tree: dict, branch_uid: str = "") -> str | None:
    """AI pushes a full new root tree. Returns validation error or None.

    硬约束：
    - 信封（theme/layout/view 等）永远以磁盘文件为准，不信内存、不信 AI
    - 已有节点（按 uid）只接受 AI 对 text 的修改，其余字段一律保留原值
    - 新节点（无 uid）自动补 uid/richText/expand/isActive 默认值
    - 写盘前自动备份 .aibak
    - 多 agent：只有 root agent（branch_uid 空）允许整树替换；分支 agent
      整树提交会覆盖其他分支的结构，直接拒绝
    - 同一脑图的写操作串行化（per-map 锁），防并发写互相覆盖
    """
    if branch_uid:
        return "分支 agent 不允许 replace_mindmap（整树替换会覆盖其他分支）；请用 update_mindmap 增量修改自己分支内的节点"
    err = _validate_tree(tree)
    if err:
        return err
    lock = manager._write_locks.setdefault(key, threading.Lock())
    with lock:
        doc, file_md, old_by_uid, _ = _load_doc_for_write(manager, key)
        old_root = file_md.get("root", file_md)
        merged_root = _merge_ai_tree(tree, old_by_uid)
        # 新节点带图（本地路径/URL）→ 解析成 imgMap + key；有错就整次替换失败
        img_errs = _resolve_new_tree_images(merged_root)
        if img_errs:
            return "；".join(img_errs)
        new_data = dict(file_md)
        new_data["root"] = merged_root
        # 轮次 ops 记录：整树替换没有逐条 op，用 old/new diff 补充记录
        skey = session_key(key, branch_uid)
        turn_ops = manager._turn_ops.get(skey)
        if turn_ops is not None and old_root and merged_root:
            turn_ops.extend(_compute_net_diff(old_root, merged_root))
        _commit_map(manager, key, doc, new_data)
    return None


_HTML_TAG_HINT = re.compile(
    r"<(p|br|span|div|b|i|u|strong|em|a|img|code|pre|ul|ol|li|table|tr|td|th|font|h[1-6])\b",
    re.I,
)


def _escape_plain_text(text: str) -> str:
    """纯文本里的 < > & 要转义，否则写进去的 `<15s` 会被富文本当成标签吃掉。

    真实事故：助理要写「剩余<15s 拒派」，落盘后节点只剩「剩余」。
    判定规则：已经是 HTML（含常见标签）或调用方已转义过的 → 原样保留，
    否则当纯文本转义。避免把 <p>…</p> 又转义成字面量。
    """
    if not text:
        return text
    if _HTML_TAG_HINT.search(text):
        return text
    if "&lt;" in text or "&gt;" in text or "&amp;" in text:
        return text
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _merge_ai_tree(node: dict, old_by_uid: dict) -> dict:
    """合并 AI 提交的新树：已有节点只接受 text 变更，新节点补默认字段。"""
    data = node.get("data", {}) if isinstance(node.get("data"), dict) else {}
    uid = data.get("uid")
    if uid and uid in old_by_uid:
        # 已有节点：以文件原值为准，AI 只能改 text
        merged = dict(old_by_uid[uid].get("data", {}))
        if "text" in data:
            t_upd = data["text"]
            if merged.get("richText") and isinstance(t_upd, str) and t_upd and not _HTML_TAG_HINT.search(t_upd):
                merged["text"] = f"<p>{_escape_plain_text(t_upd)}</p>"
            else:
                merged["text"] = t_upd
        data = merged
    else:
        data = dict(data)
        data.setdefault("uid", str(uuid.uuid4()))
        data.setdefault("richText", True)
        data.setdefault("expand", True)
        data.setdefault("isActive", False)
        t = data.get("text", "")
        if data.get("richText") and isinstance(t, str) and t and not _HTML_TAG_HINT.search(t):
            data["text"] = f"<p>{_escape_plain_text(t)}</p>"
    return {
        "data": data,
        "children": [_merge_ai_tree(c, old_by_uid) for c in node.get("children", [])],
    }


def _new_node(text: str) -> dict:
    return {
        "data": {
            "text": f"<p>{_escape_plain_text(text)}</p>",
            "uid": str(uuid.uuid4()),
            "richText": True,
            "expand": True,
            "isActive": False,
        },
        "children": [],
    }


# ---------------------------------------------------------------- 节点图片
# 存储约定（与前端 NodeBase64ImageStorage 插件一致）：
# - base64/data URL/本地文件 → 去重存进根节点 data.imgMap[key]，节点 data.image 只留 key
# - http(s) 外链 → 原样存在节点 data.image
# 这样同一张图被多个节点引用时只存一份，脑图文件也不会重复膨胀。
IMAGE_MAX_BYTES = 8 * 1024 * 1024  # 单张图片原始字节上限
_IMAGE_KEY_PREFIX = "smm_img_key_"


def _image_mime_from_bytes(buf: bytes) -> str | None:
    if buf.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if buf.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if buf[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if buf[:4] == b"RIFF" and buf[8:12] == b"WEBP":
        return "image/webp"
    if buf[:2] == b"BM":
        return "image/bmp"
    return None


def _image_size_from_bytes(buf: bytes) -> tuple[int, int]:
    """读 png/jpeg/gif/webp/bmp 的像素宽高；读不出返回 (0, 0)，由前端按默认尺寸渲染。"""
    try:
        if buf.startswith(b"\x89PNG\r\n\x1a\n"):
            w, h = struct.unpack(">II", buf[16:24])
            return int(w), int(h)
        if buf[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", buf[6:10])
            return int(w), int(h)
        if buf[:2] == b"BM":
            w, h = struct.unpack("<ii", buf[18:26])
            return abs(int(w)), abs(int(h))
        if buf[:4] == b"RIFF" and buf[8:12] == b"WEBP":
            kind = buf[12:16]
            if kind == b"VP8X":
                return (int.from_bytes(buf[24:27], "little") + 1,
                        int.from_bytes(buf[27:30], "little") + 1)
            if kind == b"VP8 ":
                return (int.from_bytes(buf[26:28], "little") & 0x3FFF,
                        int.from_bytes(buf[28:30], "little") & 0x3FFF)
            if kind == b"VP8L":
                b = buf[21:25]
                return (1 + (((b[1] & 0x3F) << 8) | b[0]),
                        1 + (((b[3] & 0x0F) << 10) | (b[2] << 2) | ((b[1] & 0xC0) >> 6)))
        if buf[:2] == b"\xff\xd8":
            i = 2
            while i + 9 < len(buf):
                if buf[i] != 0xFF:
                    i += 1
                    continue
                marker = buf[i + 1]
                if marker in (0xD8, 0xD9):
                    i += 2
                    continue
                if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                    h = int.from_bytes(buf[i + 5:i + 7], "big")
                    w = int.from_bytes(buf[i + 7:i + 9], "big")
                    return w, h
                i += 2 + int.from_bytes(buf[i + 2:i + 4], "big")
    except Exception:
        pass
    return 0, 0


def _read_image_source(source: str) -> tuple[bytes | None, str, str]:
    """读取图片源（本地文件路径 / data URL / http(s) URL）→ (原始字节, mime, 错误)。"""
    src = (source or "").strip()
    if not src:
        return None, "", "图片源为空"
    if src.startswith("data:"):
        m = re.match(r"^data:([^;,]+);base64,(.*)$", src, re.S)
        if not m:
            return None, "", "不支持的 data URL（只接受 base64 编码的图片）"
        try:
            raw = base64.b64decode(m.group(2), validate=False)
        except Exception:
            return None, "", "data URL 的 base64 解码失败"
    elif src.startswith(("http://", "https://")):
        try:
            req = urllib.request.Request(src, headers={"User-Agent": "comind-agent/1.0"})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw = resp.read(IMAGE_MAX_BYTES + 1)
        except Exception as exc:
            return None, "", f"下载图片失败：{exc}"
    else:
        path = Path(src).expanduser()
        if not path.is_file():
            return None, "", f"图片文件不存在：{src}"
        try:
            raw = path.read_bytes()
        except Exception as exc:
            return None, "", f"读取图片失败：{exc}"
    if len(raw) > IMAGE_MAX_BYTES:
        return None, "", (f"图片过大（{len(raw) // 1024} KB），上限 {IMAGE_MAX_BYTES // 1024} KB；"
                          "请先压缩/缩小尺寸（例如 matplotlib 用 dpi=100、figsize 不大于 8x5）")
    mime = _image_mime_from_bytes(raw)
    if not mime:
        return None, "", "不是受支持的图片格式（仅支持 png/jpeg/gif/webp/bmp）"
    return raw, mime, ""


def _image_payload(source: str) -> tuple[dict | None, str]:
    """解析图片源为可直接下发的 payload；失败返回 (None, 错误文本)。"""
    raw, mime, err = _read_image_source(source)
    if raw is None:
        return None, err
    width, height = _image_size_from_bytes(raw)
    b64 = base64.b64encode(raw).decode("ascii")
    return {
        "dataurl": f"data:{mime};base64,{b64}",
        "b64": b64,
        "mime": mime,
        "width": width,
        "height": height,
        "bytes": len(raw),
    }, ""


def _img_map(root: dict) -> dict:
    root_data = root.setdefault("data", {})
    img_map = root_data.get("imgMap")
    if not isinstance(img_map, dict):
        img_map = {}
        root_data["imgMap"] = img_map
    return img_map


def _node_image_src(node: dict, root: dict) -> str:
    """节点图片的真实地址：imgMap key → data URL；其余（外链/内联 base64）原样返回。"""
    src = (node.get("data") or {}).get("image") or ""
    if src.startswith(_IMAGE_KEY_PREFIX):
        return _img_map(root).get(src) or ""
    return src


def _migrate_inline_image(root: dict, node: dict) -> None:
    """把节点里内联的 base64 图片迁进根节点 imgMap。

    回滚 diff 要记录图片前后值；内联 base64 动辄几百 KB，直接进 turns.json 会把
    轮次文件撑爆。迁移成短 key 后 diff 只存 key + 单条 imgMap 数据。
    """
    data = node.get("data") or {}
    src = data.get("image") or ""
    if not src.startswith("data:"):
        return
    img_map = _img_map(root)
    key = next((k for k, v in img_map.items() if v == src), "")
    if not key:
        key = _IMAGE_KEY_PREFIX + uuid.uuid4().hex[:12]
        img_map[key] = src
    data["image"] = key


def _set_node_image(root: dict, node: dict, source: str, title: str = "") -> str:
    """给节点写入图片。source 支持本地路径 / data URL / http(s) URL，空串 = 删除。

    成功返回空串，失败返回错误文本（调用方必须把错误报给 agent，不能假成功）。
    """
    data = node.setdefault("data", {})
    src = (source or "").strip()
    if not src:
        for k in ("image", "imageSize", "imageTitle"):
            data.pop(k, None)
        return ""
    payload, err = _image_payload(src)
    if payload is None:
        return err
    img_map = _img_map(root)
    key = next((k for k, v in img_map.items() if v == payload["dataurl"]), "")
    if not key:
        key = _IMAGE_KEY_PREFIX + uuid.uuid4().hex[:12]
        img_map[key] = payload["dataurl"]
    data["image"] = key
    # custom=False：由前端按主题 imgMaxWidth/imgMaxHeight 等比缩放，图不会被撑爆
    data["imageSize"] = {
        "width": payload["width"] or 200,
        "height": payload["height"] or 200,
        "custom": False,
    }
    if title:
        data["imageTitle"] = title
    else:
        data.pop("imageTitle", None)
    return ""


def _restore_node_image(root: dict, node: dict, before: dict) -> None:
    """回滚用：把节点图片字段恢复成 before 记录（image/imageSize/imageTitle/imgMap）。"""
    data = node.setdefault("data", {})
    before = before or {}
    img = before.get("image") or ""
    if not img:
        for k in ("image", "imageSize", "imageTitle"):
            data.pop(k, None)
        return
    if img.startswith(_IMAGE_KEY_PREFIX):
        img_map = _img_map(root)
        for k, v in (before.get("imgMap") or {}).items():
            if v:
                img_map[k] = v
        if img not in img_map:
            # 图片数据已经丢了（imgMap 被清理），不恢复一个渲染空白的 key
            data.pop("image", None)
            return
    data["image"] = img
    if before.get("imageSize"):
        data["imageSize"] = deepcopy(before["imageSize"])
    if before.get("imageTitle"):
        data["imageTitle"] = before["imageTitle"]
    else:
        data.pop("imageTitle", None)


def _resolve_new_tree_images(root: dict) -> list[str]:
    """replace_mindmap 的收尾：新节点上给的是文件路径/URL 时，转成 imgMap + key。

    replace_mindmap 允许新节点自带 image 字段；若 AI 写的是本地路径，直接落盘会
    变成渲染不出来的坏链接。这里统一解析（失败返回错误，整次替换不提交）。
    已有节点（uid 相同）在合并阶段只继承 text，不会走到这里。
    """
    errs: list[str] = []

    def walk(node: dict) -> None:
        data = node.get("data")
        if isinstance(data, dict):
            img = data.get("image")
            if (isinstance(img, str) and img
                    and not img.startswith(("data:", "http://", "https://", _IMAGE_KEY_PREFIX))):
                holder = {"data": data, "children": []}
                err = _set_node_image(root, holder, img, data.get("imageTitle") or "")
                if err:
                    errs.append(err)
                    data.pop("image", None)
                    data.pop("imageSize", None)
        for c in node.get("children") or []:
            if isinstance(c, dict):
                walk(c)

    walk(root)
    return errs


def _node_from_spec(spec: dict, root: dict | None = None, errs: list[str] | None = None) -> dict:
    """从 op 描述递归构建子树（text/note/image + children）。"""
    node = _new_node(spec.get("text", ""))
    data = node["data"]
    if spec.get("note"):
        data["note"] = spec["note"]
    if spec.get("hyperlink"):
        data["hyperlink"] = spec["hyperlink"]
    if root is not None and "image" in spec and (spec.get("image") or ""):
        err = _set_node_image(root, node, spec.get("image") or "", spec.get("imageTitle") or spec.get("title") or "")
        if err and errs is not None:
            errs.append(err)
    node["children"] = [_node_from_spec(c, root, errs) for c in spec.get("children", []) or []]
    return node


def _contains_uid(node: dict, uid: str) -> bool:
    if node.get("data", {}).get("uid") == uid:
        return True
    return any(_contains_uid(c, uid) for c in node.get("children", []) or [])


def _register_subtree(node: dict, index: dict) -> None:
    uid = node.get("data", {}).get("uid")
    if uid:
        index[uid] = node
    for c in node.get("children", []) or []:
        _register_subtree(c, index)


def _unregister_subtree(node: dict, index: dict) -> None:
    """把整棵子树从 uid 索引中移除（删除节点时用，防止同批次后续 op
    命中已脱离树的"幽灵节点"——修改假成功、实际不生效）。"""
    uid = node.get("data", {}).get("uid")
    if uid:
        index.pop(uid, None)
    for c in node.get("children", []) or []:
        _unregister_subtree(c, index)


def _belongs_to_branch(uid: str, branch_uid: str, parents: dict) -> bool:
    """节点是否在以 branch_uid 为根的子树内（含分支根自身）。

    Ian 方案（2026-08-02）：不预计算白名单集合，而是沿 parent 链向上爬，
    祖先链中存在 branch_uid 即属于该分支。实时位置即真相：
    - 同批次新建节点天然满足（挂在分支内父节点下）
    - move 移入/移出分支后归属实时变化，无需维护过期集合
    """
    if not branch_uid:
        return True
    cur = uid or ""
    guard = 0
    while cur:
        if cur == branch_uid:
            return True
        cur = parents.get(cur) or ""  # 根节点的 parent 是 ""，爬到头自然终止
        guard += 1
        if guard > 100000:  # 防环保险
            return False
    return False


def _register_parents(node: dict, parent_uid: str, parents: dict) -> None:
    """把新节点子树注册进 parent 索引（add 后调用）。"""
    uid = node.get("data", {}).get("uid")
    if uid:
        parents[uid] = parent_uid
    for c in node.get("children", []) or []:
        _register_parents(c, uid, parents)


def _unregister_parents(node: dict, parents: dict) -> None:
    """把删除节点的子树从 parent 索引移除（delete 后调用）。"""
    uid = node.get("data", {}).get("uid")
    if uid:
        parents.pop(uid, None)
    for c in node.get("children", []) or []:
        _unregister_parents(c, parents)


def apply_ops(manager: ChatSessionManager, key: str, ops: list, branch_uid: str = "") -> dict:
    """增量改图：小改动的首选路径，AI 不用生成整棵树。

    支持的 op：
    - {"action":"update_text","uid","text"}        改节点文本（其余字段保留）
    - {"action":"add","parent_uid"|"parent_ref","text","children"?,"index"?,"ref"?}
        新增子节点/子树；ref 给新节点起临时名，同批次后续 op 可引用
    - {"action":"delete","uid"}                    删除节点（根节点除外）
    - {"action":"move","uid","new_parent_uid"|"new_parent_ref","index"?}
        移动节点（保留子树和全部字段；禁止移到自己/自己的子树下）
    返回 {"applied": n, "errors": [...], "created": {ref: uid}}。

    多 agent 约束：
    - 分支 agent（branch_uid 非空）：所有 op 的目标 uid 必须在分支内，
      越界 op 报错拒绝；写操作串行化（per-map 锁）防并发覆盖
    - root agent（branch_uid 空）：不限分支，但仍受写锁保护
    """
    if not isinstance(ops, list) or not ops:
        return {"applied": 0, "errors": ["ops 必须是非空数组"]}
    lock = manager._write_locks.setdefault(key, threading.Lock())
    with lock:
        return _apply_ops_locked(manager, key, ops, branch_uid)


def _apply_ops_locked(manager: ChatSessionManager, key: str, ops: list, branch_uid: str) -> dict:
    doc, file_md, old_by_uid, _ = _load_doc_for_write(manager, key)
    root = file_md.get("root", file_md)
    if not root or not isinstance(root, dict) or "data" not in root:
        return {"applied": 0, "errors": ["脑图为空或不存在"]}
    # parent 链索引：uid → parent_uid。分支归属用祖先链判断（见 _belongs_to_branch），
    # 不预计算白名单——add/move 后归属自动正确，无需手动维护集合
    parents = _index_with_parent(root)
    applied, errors, created, refs = 0, [], {}, {}
    skipped_human: list[str] = []     # 被人类编辑锁跳过的 uid
    root_uid = root.get("data", {}).get("uid")

    # 轮次 ops 收集器：mutation 现场直接记录 diff，按 session 隔离
    skey = session_key(key, branch_uid)
    turn_ops = manager._turn_ops.get(skey)  # None = 不在 turn 中，不记录

    # 人类编辑锁：检查是否有人正在编辑某节点（60 秒超时自动失效）
    human_lock = manager._human_editing.get(key)
    human_locked_uid = ""
    if human_lock and (time.time() - human_lock.get("ts", 0)) < 60:
        human_locked_uid = human_lock.get("uid", "")

    def insert_child(parent: dict, node: dict, idx) -> None:
        children = parent.setdefault("children", [])
        if isinstance(idx, int) and 0 <= idx <= len(children):
            children.insert(idx, node)
        else:
            children.append(node)

    def check_allowed(uid: str, op_idx: int, what: str) -> bool:
        """分支越界校验：branch_uid 空（root agent）不限制。"""
        if not branch_uid:
            return True
        if _belongs_to_branch(uid, branch_uid, parents):
            return True
        errors.append(f"op[{op_idx}]: {what} uid {uid} 不在你的分支内（分支根 {branch_uid}）；其他分支由其他 agent 负责")
        return False

    for i, op in enumerate(ops):
        action = op.get("action")
        uid = op.get("uid", "")
        # P3: 人类编辑锁——目标节点正被人编辑时跳过该 op（不整批失败）
        if human_locked_uid and uid and uid == human_locked_uid and action in ("update_text", "delete", "move", "set_image"):
            skipped_human.append(uid)
            continue
        if action == "update_text":
            if not check_allowed(uid, i, "目标节点"):
                continue
            node = old_by_uid.get(uid)
            if not node:
                errors.append(f"op[{i}]: uid {uid} 不存在")
                continue
            old_text = node["data"].get("text", "")
            old_note = node["data"].get("note", "")
            t = _escape_plain_text(op.get("text", ""))
            if isinstance(t, str) and t and "<" not in t and node["data"].get("richText"):
                t = f"<p>{t}</p>"
            node["data"]["text"] = t
            applied += 1
            if turn_ops is not None:
                turn_ops.append({
                    "uid": uid, "action": "update_text",
                    "before": {"text": old_text, "note": old_note},
                    "after": {"text": t, "note": node["data"].get("note", "")},
                })
        elif action == "add":
            parent_uid = op.get("parent_uid", "")
            parent = old_by_uid.get(parent_uid)
            if parent is None and op.get("parent_ref"):
                parent = old_by_uid.get(refs.get(op["parent_ref"], ""))
            if not parent:
                errors.append(f"op[{i}]: 父节点不存在（parent_uid/parent_ref）")
                continue
            # add 的父节点必须在分支内；新增子节点天然挂在分支内
            if not check_allowed(parent.get("data", {}).get("uid", ""), i, "父节点"):
                continue
            node = _node_from_spec(op, root, spec_errs := [])
            if spec_errs:
                # 图片解析失败就整条 add 失败：不能只加文字、悄悄丢图（假成功）
                errors.extend(f"op[{i}]: {e}" for e in spec_errs)
                continue
            insert_child(parent, node, op.get("index"))
            _register_subtree(node, old_by_uid)
            # 新节点挂在分支内父节点下，天然属于本分支；注册进 parent 链，
            # 同批次后续 op 用 ref 引用它（往新节点下加子节点等）时归属判断自动通过
            actual_parent_uid = parent.get("data", {}).get("uid", "")
            _register_parents(node, actual_parent_uid, parents)
            if op.get("ref"):
                refs[op["ref"]] = node["data"]["uid"]
                created[op["ref"]] = node["data"]["uid"]
            applied += 1
            if turn_ops is not None:
                turn_ops.append({
                    "uid": node["data"]["uid"], "action": "add",
                    "before": None,
                    "after": {"node": deepcopy(node), "parent_uid": actual_parent_uid},
                })
        elif action == "delete":
            if uid == root_uid:
                errors.append(f"op[{i}]: 不允许删除根节点")
                continue
            if branch_uid and uid == branch_uid:
                errors.append(f"op[{i}]: 不允许删除你自己的分支根节点（删除它会毁掉整个分支）；如确需删除请让 root agent 处理")
                continue
            if not check_allowed(uid, i, "目标节点"):
                continue
            node = old_by_uid.get(uid)
            if not node or not _delete_by_uid(root, uid):
                errors.append(f"op[{i}]: uid {uid} 不存在")
                continue
            deleted_parent_uid = parents.get(uid, "")
            _unregister_subtree(node, old_by_uid)
            _unregister_parents(node, parents)
            applied += 1
            if turn_ops is not None:
                turn_ops.append({
                    "uid": uid, "action": "delete",
                    "before": {"node": deepcopy(node), "parent_uid": deleted_parent_uid},
                    "after": None,
                })
        elif action == "move":
            if not check_allowed(uid, i, "目标节点"):
                continue
            node = old_by_uid.get(uid)
            if not node:
                errors.append(f"op[{i}]: uid {uid} 不存在")
                continue
            if uid == root_uid:
                errors.append(f"op[{i}]: 不允许移动根节点")
                continue
            if branch_uid and uid == branch_uid:
                errors.append(f"op[{i}]: 不允许移动你自己的分支根节点（移动会改变分支归属）；如确需移动请让 root agent 处理")
                continue
            new_parent = old_by_uid.get(op.get("new_parent_uid", ""))
            if new_parent is None and op.get("new_parent_ref"):
                new_parent = old_by_uid.get(refs.get(op["new_parent_ref"], ""))
            if not new_parent:
                errors.append(f"op[{i}]: 目标父节点不存在")
                continue
            np_uid = new_parent.get("data", {}).get("uid", "")
            if not check_allowed(np_uid, i, "目标父节点"):
                continue
            if np_uid == uid or _contains_uid(node, np_uid):
                errors.append(f"op[{i}]: 不能移动到自己或自己的子树下")
                continue
            old_parent_uid = parents.get(uid, "")
            _delete_by_uid(root, uid)
            insert_child(new_parent, node, op.get("index"))
            parents[uid] = np_uid  # move 后 parent 链更新（子树内部关系不变）
            applied += 1
            if turn_ops is not None:
                turn_ops.append({
                    "uid": uid, "action": "move",
                    "before": {"parent_uid": old_parent_uid},
                    "after": {"parent_uid": np_uid},
                })
        elif action == "set_image":
            if not check_allowed(uid, i, "目标节点"):
                continue
            node = old_by_uid.get(uid)
            if not node:
                errors.append(f"op[{i}]: uid {uid} 不存在")
                continue
            # 先把内联 base64 迁成 imgMap key，回滚 diff 才不会塞进几百 KB 的图
            _migrate_inline_image(root, node)
            old_data = node.get("data") or {}
            before = {"image": old_data.get("image", "")}
            for k in ("imageSize", "imageTitle"):
                if k in old_data:
                    before[k] = deepcopy(old_data[k])
            if before["image"].startswith(_IMAGE_KEY_PREFIX):
                before["imgMap"] = {before["image"]: _node_image_src(node, root)}
            source = op.get("source", op.get("image", ""))
            title = op.get("imageTitle", op.get("title", "")) or ""
            err = _set_node_image(root, node, source, title)
            if err:
                errors.append(f"op[{i}]: {err}")
                continue
            applied += 1
            if turn_ops is not None:
                new_data = node.get("data") or {}
                after = {"image": new_data.get("image", "")}
                for k in ("imageSize", "imageTitle"):
                    if k in new_data:
                        after[k] = deepcopy(new_data[k])
                if after["image"].startswith(_IMAGE_KEY_PREFIX):
                    after["imgMap"] = {after["image"]: _node_image_src(node, root)}
                turn_ops.append({
                    "uid": uid, "action": "set_image",
                    "before": before, "after": after,
                })
        else:
            errors.append(f"op[{i}]: 未知 action {action!r}")
    if applied:
        new_data = dict(file_md)
        new_data["root"] = root
        _commit_map(manager, key, doc, new_data, branch_uid)
    result: dict = {"applied": applied, "errors": errors, "created": created}
    if skipped_human:
        result["skipped_human_editing"] = skipped_human
    return result


def _delete_by_uid(node: dict, uid: str) -> bool:
    children = node.get("children", [])
    for i, c in enumerate(children):
        if c.get("data", {}).get("uid") == uid:
            children.pop(i)
            return True
        if _delete_by_uid(c, uid):
            return True
    return False


# ─── 轮次回滚：turns 存储 / 净 diff / 反向应用 ───

def _turns_path(session_file: str) -> Path:
    return Path(session_file).with_suffix(".turns.json")


def _load_turns(session_file: str) -> list[dict]:
    p = _turns_path(session_file)
    if p.is_file():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return []


def _save_turns(session_file: str, turns: list[dict]) -> None:
    _atomic_write(_turns_path(session_file), json.dumps(turns, ensure_ascii=False, indent=1))


def _user_message_count(path: Path) -> int:
    """session jsonl 里 user 消息条数（轮次记录的 user_msg_idx 依据）。"""
    return len(_user_messages_from_jsonl(path))


def _user_messages_from_jsonl(path: Path) -> list[dict]:
    """从 session jsonl 提取全部轮次（user 消息）——轮次清单的权威来源。

    所有 session 天然有轮次（对话历史），不依赖 turns.json 的 diff 记录。
    返回 [{user_msg_idx, user_msg, ts, quoted, quote}]；
    user_msg 剥离 NODE_ASSIST 前缀（含备注行）和 [QUOTE] 引用块，quoted 是
    解析出的节点引用信息 {uid, text, note}（非引用轮次为 None），quote 是
    微信式引用块 {role, text}（未引用消息为 None）。
    """
    out = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return out
    idx = 0
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        if e.get("type") != "message":
            continue
        msg = e.get("message") or {}
        if msg.get("role") != "user":
            continue
        idx += 1
        text = ""
        content = msg.get("content", "")
        if isinstance(content, str):
            text = content
        elif isinstance(content, list):
            text = " ".join(
                c.get("text", "") for c in content
                if isinstance(c, dict) and c.get("type") == "text"
            )
        quote, rest_text = _split_quote(text)
        quoted_list, body = _parse_node_assist(rest_text)
        ts = msg.get("timestamp") or e.get("timestamp") or 0
        if ts and ts > 1e12:
            ts = ts / 1000.0
        out.append({
            "user_msg_idx": idx,
            "user_msg": body,
            "quoted_list": quoted_list,
            "quoted": quoted_list[0] if quoted_list else None,
            "quote": quote,
            "ts": ts,
        })
    return out


_RE_QUOTE = re.compile(r"^\[QUOTE role=([^\]]*)\]([\s\S]*?)\[\/QUOTE\][ \t]*\n?")


def _split_quote(text: str) -> tuple[dict | None, str]:
    """拆出消息开头的 [QUOTE role=x]...[/QUOTE] 引用块（微信式引用历史消息）。

    prompt() 拼装的格式：首行 [QUOTE role=assistant]引文[/QUOTE]，
    其后是（可选的 NODE_ASSIST 协议段和）用户问题原文。
    返回 ({role, text} | None, 去掉引用块后的剩余文本)。
    """
    if not text or not text.startswith("[QUOTE"):
        return None, text
    m = _RE_QUOTE.match(text)
    if not m:
        return None, text
    return ({"role": m.group(1).strip() or "assistant", "text": m.group(2).strip()},
            text[m.end():].lstrip("\n"))


def _parse_node_assist(text: str) -> tuple[list[dict], str]:
    """从 jsonl user 消息原文解析 NODE_ASSIST 引用信息。

    新格式（prompt() 拼装，多引用）：
        [NODE_ASSIST uid=xxx] 用户在节点「text」上求助
        [该节点的备注内容：note]（可选，第一个引用的）
        引用节点（消息中的 [引用N] 占位符指代这里的节点）：
        [引用1] uid=xxx 「text1」（备注：note1）
        [引用2] uid=yyy 「text2」
        用户消息原文（含 [引用N] 占位符）

    旧格式（单引用，向后兼容）：
        [NODE_ASSIST uid=xxx] 用户在节点「text」上求助
        [该节点的备注内容：note]（可选）
        用户消息原文

    返回 (quoted_list, body)：
        quoted_list: [{uid, text, note}, ...] 按消息中引用出现顺序
        body: 用户消息原文（剥离前缀/备注/引用列表段，保留 [引用N] 占位符）
        非引用消息返回 ([], text)。
    """
    if not text or not text.startswith("[NODE_ASSIST"):
        return [], text
    lines = text.split("\n")
    m = re.match(r"^\[NODE_ASSIST(?: uid=([^\]]*))?\]\s*用户在节点「(.+)」上求助$", lines[0])
    if not m:
        return [], text
    quoted_list = [{"uid": m.group(1) or "", "text": m.group(2), "note": ""}]
    # 首行后的内容：备注行（第一个引用的）/ 引用列表段 / 用户消息原文
    body_lines = []
    ref_re = re.compile(r"^\[引用(\d+)\] uid=([^\s「」]*) 「(.+)」(?:（备注：(.+)）)?$")
    for ln in lines[1:]:
        ln = ln.strip()
        if not ln:
            continue
        if ln.startswith("[该节点的备注内容：") and len(quoted_list) == 1:
            note = ln[len("[该节点的备注内容："):]
            if note.endswith("]"):
                note = note[:-1]
            quoted_list[0]["note"] = note
            continue
        rm = ref_re.match(ln)
        if rm:
            ref = {
                "uid": rm.group(2),
                "text": rm.group(3),
                "note": rm.group(4) or "",
            }
            idx = int(rm.group(1))
            while len(quoted_list) < idx:
                quoted_list.append({"uid": "", "text": "", "note": ""})
            quoted_list[idx - 1] = ref
            continue
        if ln.startswith("引用节点"):
            continue  # 引用列表段标题
        body_lines.append(ln)
    body = "\n".join(body_lines).strip()
    return quoted_list, body


def _diff_uid_in_branch(d: dict, branch_uid: str, parents: dict) -> bool:
    """单条 diff 的 uid 是否属于该分支（用给定 parent 链判断）。

    uid 不在树里（已被删除）时用 diff 记录的父节点（before.parent_uid）判断；
    父也不在 / 无法判定 → 保守返回 False（宁可跳过，不误伤其他分支）。
    """
    if not branch_uid:
        return True
    uid = d.get("uid", "")
    if not uid:
        return False
    if uid in parents:
        return _belongs_to_branch(uid, branch_uid, parents)
    p = ((d.get("before") or {}).get("parent_uid") or "")
    if p and p in parents:
        return _belongs_to_branch(p, branch_uid, parents)
    return False


def _filter_diff_to_branch(diff: list[dict], branch_uid: str, parents: dict) -> list[dict]:
    """diff 按分支隔离：只保留属于本分支的改动。

    多 session 并发时，轮前/轮后全图对比会混入其他分支的改动（A 的 turn
    进行中 B 提交）；分支 agent 被约束只能改自己分支（apply_ops
    check_allowed / apply_map 拒绝越界），按归属过滤即等价于按 session 隔离。
    """
    if not branch_uid or not diff:
        return diff
    return [d for d in diff if _diff_uid_in_branch(d, branch_uid, parents)]


def _compute_net_diff(before_root: dict, after_root: dict) -> list[dict]:
    """轮前 vs 轮后 → 节点级净 diff（回滚的数据源）。

    同一节点多 op 合并：add/delete 只记顶层变化（父也变的由父带出整子树）；
    update_text 记录前后文本；move 记录前后父节点。
    """
    if not isinstance(before_root, dict) or not isinstance(after_root, dict):
        return []
    before_idx = _index_by_uid(before_root)
    after_idx = _index_by_uid(after_root)
    before_parents = _index_with_parent(before_root)
    after_parents = _index_with_parent(after_root)
    deleted = {u for u in before_idx if u not in after_idx}
    added = {u for u in after_idx if u not in before_idx}
    diffs = []
    for uid in deleted:
        if before_parents.get(uid) in deleted:  # 父也被删 → 由父的恢复带出
            continue
        node = before_idx[uid]
        diffs.append({
            "uid": uid, "action": "delete",
            "before": {"node": node, "parent_uid": before_parents.get(uid) or ""},
            "after": None,
        })
    for uid in added:
        if after_parents.get(uid) in added:  # 父也新增 → 由父的 add 带出
            continue
        diffs.append({
            "uid": uid, "action": "add",
            "before": None,
            "after": {"node": after_idx[uid], "parent_uid": after_parents.get(uid) or ""},
        })
    for uid in after_idx:
        if uid not in before_idx:
            continue
        old_d = before_idx[uid].get("data") or {}
        new_d = after_idx[uid].get("data") or {}
        if (old_d.get("text") != new_d.get("text")
                or old_d.get("note") != new_d.get("note")
                or old_d.get("image") != new_d.get("image")):
            diffs.append({
                "uid": uid, "action": "update_text",
                "before": {"text": old_d.get("text", ""), "note": old_d.get("note", ""),
                           "image": old_d.get("image", "")},
                "after": {"text": new_d.get("text", ""), "note": new_d.get("note", ""),
                          "image": new_d.get("image", "")},
            })
        if before_parents.get(uid) != after_parents.get(uid):
            diffs.append({
                "uid": uid, "action": "move",
                "before": {"parent_uid": before_parents.get(uid) or ""},
                "after": {"parent_uid": after_parents.get(uid) or ""},
            })
    return diffs


def _build_reverse_ops(later_diffs: list[dict], current_idx: dict, current_parents: dict):
    """把目标轮之后的 AI 改动转成反向 ops（含逆序状态模拟与冲突预校验）。

    返回 (ops, skipped)；skipped 是用户已手动改过/删除，无法安全反向的节点。
    """
    sim_exists: dict[str, bool] = {uid: True for uid in current_idx}
    sim_text: dict[str, str] = {}
    sim_img: dict[str, str] = {}
    sim_parent: dict[str, str] = dict(current_parents)
    for uid, n in current_idx.items():
        d = (n or {}).get("data") or {}
        sim_text[uid] = d.get("text", "")
        sim_img[uid] = d.get("image") or ""

    def _register_sim_subtree(node: dict, parent_uid: str) -> None:
        if not isinstance(node, dict):
            return
        d = node.get("data") or {}
        nuid = d.get("uid") or ""
        if nuid:
            sim_exists[nuid] = True
            sim_text[nuid] = d.get("text", "")
            sim_img[nuid] = d.get("image") or ""
            sim_parent[nuid] = parent_uid
        for c in node.get("children") or []:
            _register_sim_subtree(c, nuid or parent_uid)

    ops, skipped = [], []
    # 逆序遍历：多轮/同节点多次修改时，先校验最新一轮并模拟回退状态，再校验更早一轮
    for d in reversed(later_diffs):
        uid = d.get("uid", "")
        action = d.get("action")
        if action == "add":
            # 反向 = 删除 AI 新增节点；校验 uid 当前存在（用户可能删了）
            if sim_exists.get(uid):
                anc = []
                cur = sim_parent.get(uid)
                guard = 0
                while cur:
                    anc.append(cur)
                    cur = sim_parent.get(cur) or ""
                    guard += 1
                    if guard > 100000:
                        break
                ops.append({"action": "delete", "uid": uid, "ancestors": anc})
                sim_exists[uid] = False
            else:
                skipped.append({"uid": uid, "why": "节点已不存在"})
        elif action == "delete":
            # 反向 = 恢复被删节点（原 uid 整子树）；校验 uid 不存在 + 父存在
            parent_uid = (d.get("before") or {}).get("parent_uid", "")
            if sim_exists.get(uid):
                skipped.append({"uid": uid, "why": "节点已存在（可能是你重建的）"})
            elif parent_uid and not sim_exists.get(parent_uid):
                skipped.append({"uid": uid, "why": "父节点已不存在"})
            else:
                node_obj = d["before"]["node"]
                ops.append({
                    "action": "restore", "uid": uid,
                    "node": node_obj, "parent_uid": parent_uid,
                })
                _register_sim_subtree(node_obj, parent_uid)
        elif action == "update_text":
            after_obj = d.get("after") or {}
            after_text = after_obj.get("text", "")
            if not sim_exists.get(uid):
                skipped.append({"uid": uid, "why": "节点已不存在"})
            elif sim_text.get(uid, "") != after_text:
                skipped.append({"uid": uid, "why": "你已手动修改过该节点"})
            elif "image" in after_obj and sim_img.get(uid, "") != (after_obj.get("image") or ""):
                skipped.append({"uid": uid, "why": "你已手动修改过该节点的图片"})
            else:
                before_obj = d.get("before") or {}
                op = {
                    "action": "update_text", "uid": uid,
                    "text": before_obj.get("text", ""),
                    "note": before_obj.get("note", ""),
                }
                if "image" in before_obj:
                    op["image"] = before_obj.get("image", "")
                    sim_img[uid] = before_obj.get("image") or ""
                sim_text[uid] = before_obj.get("text", "")
                ops.append(op)
        elif action == "set_image":
            after_img = (d.get("after") or {}).get("image") or ""
            if not sim_exists.get(uid):
                skipped.append({"uid": uid, "why": "节点已不存在"})
            elif sim_img.get(uid, "") != after_img:
                skipped.append({"uid": uid, "why": "你已手动修改过该节点的图片"})
            else:
                before_obj = d.get("before") or {}
                ops.append({
                    "action": "set_image", "uid": uid,
                    "before": before_obj,
                })
                sim_img[uid] = before_obj.get("image") or ""
        elif action == "move":
            after_parent = (d.get("after") or {}).get("parent_uid", "")
            if not sim_exists.get(uid):
                skipped.append({"uid": uid, "why": "节点已不存在"})
            elif sim_parent.get(uid) != after_parent:
                skipped.append({"uid": uid, "why": "你已手动移动过该节点"})
            else:
                before_parent = (d.get("before") or {}).get("parent_uid", "")
                ops.append({
                    "action": "move", "uid": uid,
                    "parent_uid": before_parent,
                })
                sim_parent[uid] = before_parent

    # 本批要删除的新增节点，其自身先前的文本/移动/图片反向操作无需再执行
    delete_uids = {o["uid"] for o in ops if o.get("action") == "delete"}
    if delete_uids:
        ops = [
            o for o in ops
            if not (o.get("uid") in delete_uids and o.get("action") in ("update_text", "set_image", "move"))
        ]
    # 顺序：先恢复被删（父先于子），再删 AI 新增，再文本/图片/移动（同类保留逆序以回到最早 before）
    order = {"restore": 0, "delete": 1, "update_text": 2, "set_image": 2, "move": 3}
    ops.sort(key=lambda o: order.get(o.get("action"), 9))
    return ops, skipped


def _apply_reverse(manager: ChatSessionManager, key: str, later_diffs: list[dict], branch_uid: str) -> list[dict]:
    """脑图回滚：把目标轮之后的 AI 改动反向应用（只撤销该 session 的改动）。

    复用写锁/原子写/版本号/人类编辑锁；冲突节点跳过并返回 skipped。
    """
    if not later_diffs:
        return []
    lock = manager._write_locks.setdefault(key, threading.Lock())
    with lock:
        doc, file_md, old_by_uid, _ = _load_doc_for_write(manager, key)
        root = file_md.get("root", file_md)
        if not root or not isinstance(root, dict) or "data" not in root:
            return [{"uid": "?", "why": "脑图为空"}]
        parents = _index_with_parent(root)
        ops, skipped = _build_reverse_ops(later_diffs, old_by_uid, parents)
        # 本批要删除的 uid 集合（用于识别"被祖先删除带走"的非冲突场景）
        delete_targets = {op.get("uid") for op in ops if op.get("action") == "delete"}
        human_lock = manager._human_editing.get(key)
        human_locked_uid = ""
        if human_lock and (time.time() - human_lock.get("ts", 0)) < 60:
            human_locked_uid = human_lock.get("uid", "")
        applied_count = 0
        for op in ops:
            uid = op.get("uid", "")
            if human_locked_uid and uid and uid == human_locked_uid:
                skipped.append({"uid": uid, "why": "节点正在被编辑"})
                continue
            if op["action"] == "restore":
                if uid in old_by_uid:
                    skipped.append({"uid": uid, "why": "节点已存在"})
                    continue
                parent = old_by_uid.get(op.get("parent_uid", ""))
                if not parent:
                    skipped.append({"uid": uid, "why": "父节点不存在"})
                    continue
                node = op["node"]
                parent.setdefault("children", []).append(node)
                _register_subtree(node, old_by_uid)
                _register_parents(node, op.get("parent_uid", ""), parents)
                applied_count += 1
            elif op["action"] == "delete":
                node = old_by_uid.get(uid)
                if not node:
                    # 祖先也在本批删除中？被父节点删除连带带走，属正常回滚非冲突
                    if any(a in delete_targets for a in op.get("ancestors", [])):
                        continue
                    skipped.append({"uid": uid, "why": "节点已不存在"})
                    continue
                parent_uid = parents.get(uid) or ""
                parent = old_by_uid.get(parent_uid) if parent_uid else None
                if parent:
                    parent["children"] = [c for c in parent.get("children", []) or []
                                          if (c.get("data") or {}).get("uid") != uid]
                _unregister_subtree(node, old_by_uid)
                _unregister_parents(node, parents)
                applied_count += 1
            elif op["action"] == "update_text":
                node = old_by_uid.get(uid)
                if not node:
                    skipped.append({"uid": uid, "why": "节点已不存在"})
                    continue
                t = op.get("text", "")
                if t and "<" not in t and node["data"].get("richText"):
                    t = f"<p>{t}</p>"
                node["data"]["text"] = t
                if "note" in op:
                    node["data"]["note"] = op.get("note") or ""
                if "image" in op:
                    _restore_node_image(root, node, {"image": op.get("image") or ""})
                applied_count += 1
            elif op["action"] == "set_image":
                node = old_by_uid.get(uid)
                if not node:
                    skipped.append({"uid": uid, "why": "节点已不存在"})
                    continue
                _restore_node_image(root, node, op.get("before") or {})
                applied_count += 1
            elif op["action"] == "move":
                node = old_by_uid.get(uid)
                new_parent = old_by_uid.get(op.get("parent_uid", ""))
                if not node or not new_parent:
                    skipped.append({"uid": uid, "why": "节点或父节点不存在"})
                    continue
                cur_parent_uid = parents.get(uid) or ""
                cur_parent = old_by_uid.get(cur_parent_uid) if cur_parent_uid else None
                if cur_parent:
                    cur_parent["children"] = [c for c in cur_parent.get("children", []) or []
                                              if (c.get("data") or {}).get("uid") != uid]
                new_parent.setdefault("children", []).append(node)
                parents[uid] = op.get("parent_uid", "")
                applied_count += 1
        if applied_count > 0:
            new_data = dict(file_md)
            new_data["root"] = root
            _commit_map(manager, key, doc, new_data, branch_uid)
        return skipped
