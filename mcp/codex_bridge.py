#!/usr/bin/env python3
"""Codex bridge MCP server —— 让 CoMind 的节点助理把卡点交给本机 Codex（gpt-6.x）处理。

反面设计：**不要**把整个会话上下文丢给 Codex（又贵又慢还容易跑偏）。
这里要求传一份**结构化交接包（brief）**：目标、已试过什么、卡在哪、证据、我的假设、要它做什么。

对应地，Codex 帮助后回传**回执（receipt）**：结论、改了什么、依据、未决问题。

零依赖：Python 标准库 + 本机 `codex` CLI（`codex exec`，用 ChatGPT/Codex 订阅）。

环境变量：
- CODEX_BIN             codex 可执行文件（默认 `codex`）
- CODEX_BRIDGE_DEFAULT_CWD  默认工作目录（默认当前目录）
- CODEX_BRIDGE_TIMEOUT 单次最长等待秒数（默认 900）
- CODEX_BRIDGE_MODEL   强制使用的模型（默认交给 codex 自己选）

用法：
    pi mcp add codex -- python3 /home/movexbot/CoMind/mcp/codex_bridge.py
"""

import json
import os
import shutil
import subprocess
import sys
import time

SERVER_NAME = "codex-bridge"
SERVER_VERSION = "1.0.0"
CODEX_BIN = os.environ.get("CODEX_BIN") or "codex"
DEFAULT_CWD = os.environ.get("CODEX_BRIDGE_DEFAULT_CWD") or os.getcwd()
MAX_BRIEF_CHARS = 8000  # 防止把整个会话上下文倒过去
DEFAULT_TIMEOUT = float(os.environ.get("CODEX_BRIDGE_TIMEOUT", "900"))
FORCED_MODEL = os.environ.get("CODEX_BRIDGE_MODEL") or ""

ERROR_HINTS = {
    "you've hit your usage limit": "Codex 订阅额度已用尽（等额度刷新，或在 codex 里换 API key 模式）",
    "usage limit": "Codex 订阅额度已用尽（等额度刷新，或在 codex 里换 API key 模式）",
    "not logged in": "codex 未登录：在终端跑 `codex login`",
    "command not found": "找不到 codex 可执行文件：确认 PATH 或设置 CODEX_BIN",
    "model_not_found": "配置的模型不可用：检查 ~/.codex/config.toml 的 model（当前账号可能不支持该模型）",
    "unsupported model": "配置的模型不可用：检查 ~/.codex/config.toml 的 model",
}

# 这些只是警告，不影响结果，不能当错误（否则 bubblewrap 警告会把正常回执标成失败）
WARNING_PATTERNS = ("codex's linux sandbox uses bubblewrap", "needs access to create user namespaces")


def _fail(msg: str, **extra) -> str:
    out = {"ok": False, "error": msg}
    out.update(extra)
    return json.dumps(out, ensure_ascii=False)


def _strip_banner(text: str) -> str:
    """去掉 codex exec 的头部横幅（首行 OpenAI Codex 到第二条 -------- 之间）。"""
    lines = text.splitlines()
    if not lines:
        return ""
    # 找第二条 ---------- 分隔线，之后才是正文
    seen = 0
    for i, line in enumerate(lines):
        if line.strip().startswith("--------"):
            seen += 1
            if seen >= 2:
                return "\n".join(lines[i + 1:]).strip()
    return text.strip()


def _detect_error(text: str) -> str | None:
    """只认真正的失败；沙箱/命名空间这类只是警告，不影响回执。"""
    low = text.lower()
    warns = list(WARNING_PATTERNS)
    for needle, hint in ERROR_HINTS.items():
        if needle in low:
            return hint
    # ERROR: 开头的行才算硬错（排除已识别的警告行）
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("ERROR:") and not any(w in s.lower() for w in warns):
            return "codex 报错（见 raw_output）"
    return None


CODEX_BRIEF_FIELDS = (
    ("goal", "目标"),
    ("tried", "已试过"),
    ("blocker", "卡在哪"),
    ("evidence", "证据"),
    ("assumption", "假设"),
    ("ask", "要它做什么"),
    ("avoid", "别重复"),
)


def _compose_brief(args: dict) -> str:
    """优先用结构化字段拼 brief；没填结构化字段时退回自由文本 brief/task/prompt。"""
    parts = []
    for key, label in CODEX_BRIEF_FIELDS:
        val = str((args or {}).get(key) or "").strip()
        if val:
            parts.append("【%s】%s" % (label, val))
    if parts:
        return "\n".join(parts)
    raw = (args or {}).get("brief") or (args or {}).get("task") or (args or {}).get("prompt")
    return raw.strip() if isinstance(raw, str) else ""


def tool_ask_codex(args: dict) -> str:
    brief = _compose_brief(args)
    if not brief:
        return _fail(
            "需要结构化交接包：goal（目标）+ ask（要它做什么）必填，"
            "可选 tried / blocker / evidence / assumption / avoid。"
            "不要倒整个上下文。"
        )
    hint_truncated = False
    if len(brief) > MAX_BRIEF_CHARS:
        brief = brief[:MAX_BRIEF_CHARS]
        hint_truncated = True

    if shutil.which(CODEX_BIN) is None:
        return _fail(ERROR_HINTS["command not found"], codex_bin=CODEX_BIN)

    workdir = (args.get("workdir") or DEFAULT_CWD or os.getcwd()).strip()
    if not os.path.isdir(workdir):
        return _fail("workdir 不存在：%s" % workdir)
    try:
        timeout = float(args.get("timeout") or DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    timeout = max(30.0, min(timeout, 1800.0))

    cmd = [CODEX_BIN, "exec", "--skip-git-repo-check", "-C", workdir]
    model = (args.get("model") or FORCED_MODEL or "").strip()
    if model:
        cmd += ["-m", model]
    if args.get("bypass_sandbox"):
        # 只有用户明确要求在受限环境里做写操作时才用
        cmd.append("--dangerously-bypass-approvals-and-sandbox")

    started = time.time()
    try:
        proc = subprocess.run(
            cmd,
            input=brief,          # brief 走 stdin：避免命令行长度与转义问题
            text=True,
            capture_output=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return _fail("codex 超时（%.0fs 未返回）" % timeout, timeout_sec=timeout)
    except Exception as exc:
        return _fail("调用 codex 失败：%s" % exc)

    raw = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
    reply = _strip_banner(proc.stdout or "")
    err = _detect_error(raw)
    result = {
        "ok": proc.returncode == 0 and not err,
        "codex_brief_chars": len(brief),
        "elapsed_sec": round(time.time() - started, 1),
        "exit_code": proc.returncode,
        "reply": reply,
    }
    if hint_truncated:
        result["brief_truncated"] = True
        result["note"] = "brief 超过 %d 字符已截断——交接包应该精炼，别把整个上下文倒过去" % MAX_BRIEF_CHARS
    if err:
        result["error"] = err
        result["raw_output"] = raw[-2000:]
    return json.dumps(result, ensure_ascii=False)


def tool_codex_status(args: dict) -> str:
    """快速自检：codex 是否在、什么版本、登录方式。"""
    found = shutil.which(CODEX_BIN)
    if not found:
        return _fail(ERROR_HINTS["command not found"], codex_bin=CODEX_BIN)
    info = {"ok": True, "codex_bin": found, "path": found}
    try:
        ver = subprocess.run([CODEX_BIN, "--version"], capture_output=True, text=True, timeout=30)
        info["version"] = (ver.stdout or ver.stderr or "").strip()[:120]
    except Exception as exc:
        info["version_error"] = str(exc)
    try:
        st = subprocess.run([CODEX_BIN, "login", "status"], capture_output=True, text=True, timeout=30)
        info["login"] = (st.stdout or st.stderr or "").strip()[:200]
    except Exception as exc:
        info["login_error"] = str(exc)
    info["default_cwd"] = DEFAULT_CWD
    return json.dumps(info, ensure_ascii=False)


TOOLS = [
    {
        "name": "ask_codex",
        "description": (
            "把卡点交给本机 Codex（gpt-6.x，能力比本机 agent 强）处理，同步等它返回。"
            "**交接包结构化，不要倒整个上下文**：必填 goal（要解决什么）+ ask（判断/写代码/给方案），"
            "可选 tried（已试过什么及结果）/ blocker（报错原文、现象、复现步骤）/ "
            "evidence（文件:行、日志、节点 uid）/ assumption（你的怀疑）/ avoid（已排除的路径）。"
            "适合：本地 agent 反复试错仍无进展、需要更强推理、需要写一段它搞不定的代码。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "goal": {"type": "string", "description": "要解决什么（一句话）"},
                "ask": {"type": "string", "description": "要它做什么：判断 / 写代码 / 给方案"},
                "tried": {"type": "string", "description": "做过哪些尝试、各自结果"},
                "blocker": {"type": "string", "description": "具体的报错原文 / 现象 / 复现步骤"},
                "evidence": {"type": "string", "description": "文件:行、日志片段、节点 uid、命令"},
                "assumption": {"type": "string", "description": "你怀疑的原因（可以多条）"},
                "avoid": {"type": "string", "description": "已经排除的路径，别再重复"},
                "brief": {
                    "type": "string",
                    "description": "（兼容旧写法）自由文本交接包；新代码请用上面的结构化字段",
                },
                "workdir": {"type": "string", "description": "Codex 的工作目录（默认当前项目目录）"},
                "model": {"type": "string", "description": "指定 Codex 模型（可选，默认交给 codex 选择）"},
                "timeout": {"type": "number", "description": "最长等待秒数，默认 900，上限 1800"},
                "bypass_sandbox": {
                    "type": "boolean",
                    "description": "允许 Codex 跳过沙箱执行命令（危险，仅在需要它实际改动系统时）",
                },
            },
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "codex_status",
        "description": "检查本机 Codex 是否可用：路径、版本、登录状态、默认工作目录。交接前先确认它可用。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]

HANDLERS = {
    "ask_codex": tool_ask_codex,
    "codex_status": tool_codex_status,
}


def _result(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _error(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle(req: dict) -> dict | None:
    method = req.get("method") or ""
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        ver = params.get("protocolVersion") or "2024-11-05"
        return _result(req_id, {
            "protocolVersion": ver,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": (
                "Codex 桥接：把你自己搞不定的卡点交给本机 Codex。"
                "调用前先用 codex_status 确认可用；ask_codex 必须传结构化 brief"
                "（目标/已试过/卡在哪/证据/假设/要它做什么/别重复），不要倒整个对话上下文。"
            ),
        })
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None
    if method == "ping":
        return _result(req_id, {})
    if method == "tools/list":
        return _result(req_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name") or ""
        args = params.get("arguments") or {}
        fn = HANDLERS.get(name)
        if fn is None:
            return _error(req_id, -32602, "未知工具：%s" % name)
        text = fn(args if isinstance(args, dict) else {})
        is_error = False
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict) and parsed.get("error"):
                is_error = True
        except Exception:
            pass
        return _result(req_id, {"content": [{"type": "text", "text": text}], "isError": is_error})
    if method in ("resources/list", "prompts/list"):
        return _result(req_id, {"resources": []} if method == "resources/list" else {"prompts": []})
    if req_id is None:
        return None
    return _error(req_id, -32601, "不支持的方法：%s" % method)


def main() -> None:
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            sys.stdout.write(json.dumps(_error(None, -32700, "JSON 解析失败")) + "\n")
            sys.stdout.flush()
            continue
        try:
            resp = handle(req)
        except Exception as exc:
            resp = _error(req.get("id"), -32603, "内部错误：%s" % exc)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
