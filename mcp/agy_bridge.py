#!/usr/bin/env python3
"""Antigravity (agy) bridge MCP server —— 让 CoMind 的节点助理把活派给本机 agy。

与 codex_bridge.py 对称：
- 结构化 brief 进，结构化回执出（不传上下文）
- 零依赖：标准库 + 本机 `agy` CLI（默认 ~/.local/bin/agy，PATH 里常常没有它）

⚠️ agy 的坑（实测）：
1. **出错时 exit code 仍是 0** —— 不能靠返回码判断，必须解析 --output-format json 的 status 字段
2. 额度用尽时输出 `AGY_ERROR: {...}` + 最后一行 JSON 里 `"status":"ERROR"` / `"error":"...quota..."`
3. 调 comind MCP 需要在 ~/.gemini/antigravity-cli/settings.json 的 permissions.allow 里有 `mcp(comind/*)`

环境变量：
- AGY_BIN                  agy 可执行文件（默认自动找 ~/.local/bin/agy）
- AGY_BRIDGE_DEFAULT_CWD   默认工作目录
- AGY_BRIDGE_TIMEOUT       单次最长等待秒数（默认 900）
- AGY_BRIDGE_MODEL         强制模型（默认交给 agy 会话配置）

用法：
    pi mcp add agy -- python3 /home/movexbot/CoMind/mcp/agy_bridge.py
"""

import json
import os
import shutil
import subprocess
import sys
import time

SERVER_NAME = "agy-bridge"
SERVER_VERSION = "1.0.0"
DEFAULT_CWD = os.environ.get("AGY_BRIDGE_DEFAULT_CWD") or os.getcwd()
MAX_BRIEF_CHARS = 8000
DEFAULT_TIMEOUT = float(os.environ.get("AGY_BRIDGE_TIMEOUT", "900"))
FORCED_MODEL = os.environ.get("AGY_BRIDGE_MODEL") or ""


def _agy_bin() -> str | None:
    env = os.environ.get("AGY_BIN")
    if env and os.path.isfile(env):
        return env
    found = shutil.which("agy")
    if found:
        return found
    # PATH 里通常没有 ~/.local/bin —— 本机实测 agy 就装在这里
    fallback = os.path.expanduser("~/.local/bin/agy")
    return fallback if os.path.isfile(fallback) else None


def _fail(msg: str, **extra) -> str:
    out = {"ok": False, "error": msg}
    out.update(extra)
    return json.dumps(out, ensure_ascii=False)


def _parse_result(stdout: str) -> dict | None:
    """agy --output-format json 的最后一行是结果 JSON；前面可能有横幅/错误行。"""
    for line in reversed(stdout.splitlines()):
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict) and ("status" in obj or "response" in obj):
            return obj
    return None


def _explain_error(status_text: str) -> str | None:
    low = (status_text or "").lower()
    if "quota" in low or "resource_exhausted" in low or "429" in low:
        return "agy 额度用尽（等配额刷新，或升级订阅 / 换账号）"
    if "not logged" in low or "unauthenticated" in low or "401" in low:
        return "agy 未登录：在终端跑 `agy` 走一次登录"
    if "permission" in low or "denied" in low:
        return "agy 权限被拒：检查 ~/.gemini/antigravity-cli/settings.json 的 permissions.allow"
    if "model" in low and ("not found" in low or "unsupported" in low):
        return "agy 模型不可用：`agy models` 看可用模型，或用 --model 指定"
    return None


def tool_ask_agy(args: dict) -> str:
    brief = (args or {}).get("brief") or (args or {}).get("task") or (args or {}).get("prompt")
    if not isinstance(brief, str) or not brief.strip():
        return _fail("需要 brief（结构化交接包）：目标 / 已试过 / 卡在哪 / 证据 / 假设 / 要它做什么 / 别重复")
    brief = brief.strip()
    truncated = False
    if len(brief) > MAX_BRIEF_CHARS:
        brief = brief[:MAX_BRIEF_CHARS]
        truncated = True

    binary = _agy_bin()
    if not binary:
        return _fail("找不到 agy：装好后设 AGY_BIN，或确认 ~/.local/bin/agy 存在")

    workdir = (args.get("workdir") or DEFAULT_CWD or os.getcwd()).strip()
    if not os.path.isdir(workdir):
        return _fail("workdir 不存在：%s" % workdir)
    try:
        timeout = float(args.get("timeout") or DEFAULT_TIMEOUT)
    except (TypeError, ValueError):
        timeout = DEFAULT_TIMEOUT
    timeout = max(30.0, min(timeout, 1800.0))

    # 不传 --print-timeout：默认 0s = 等这一轮跑完；超时由 subprocess 自己控。
    # （实测传 "60" 会被 agy 当成子命令，参数解析失败后只打印 help）
    cmd = [binary, "-p", brief, "--output-format", "json"]
    mode = (args.get("mode") or "").strip()
    if mode in ("plan", "accept-edits", "auto"):
        cmd += ["--mode", mode]
    effort = (args.get("effort") or "").strip()
    if effort in ("low", "medium", "high", "xhigh", "max"):
        cmd += ["--effort", effort]
    model = (args.get("model") or FORCED_MODEL or "").strip()
    if model:
        cmd += ["--model", model]
    if args.get("skip_permissions"):
        cmd.append("--dangerously-skip-permissions")

    started = time.time()
    try:
        proc = subprocess.run(
            cmd, cwd=workdir, text=True, capture_output=True, timeout=timeout + 30,
        )
    except subprocess.TimeoutExpired:
        return _fail("agy 超时（%.0fs 未返回）" % timeout, timeout_sec=timeout)
    except Exception as exc:
        return _fail("调用 agy 失败：%s" % exc)

    raw = (proc.stdout or "") + (("\n" + proc.stderr) if proc.stderr else "")
    parsed = _parse_result(proc.stdout or "") or _parse_result(raw)
    elapsed = round(time.time() - started, 1)

    if not parsed:
        # 没有可解析的 JSON：说明启动就失败了（参数/权限/二进制损坏）
        hint = _explain_error(raw) or "agy 未返回可解析结果"
        return _fail(hint, raw_output=raw[-2000:], elapsed_sec=elapsed, exit_code=proc.returncode)

    status = str(parsed.get("status") or "")
    err_text = str(parsed.get("error") or "")
    reply = str(parsed.get("response") or "")
    usage = parsed.get("usage") or {}
    ok = status.upper() not in ("ERROR", "FAILED") and not err_text

    result = {
        "ok": ok,
        "status": status,
        "brief_chars": len(brief),
        "elapsed_sec": elapsed,
        "reply": reply,
        "usage": usage,
        "conversation_id": parsed.get("conversation_id") or "",
        "num_turns": parsed.get("num_turns"),
        "finished_reason": parsed.get("finished_reason") or "",
    }
    if truncated:
        result["brief_truncated"] = True
        result["note"] = "brief 超 %d 字符已截断——交接包要精炼" % MAX_BRIEF_CHARS
    if err_text:
        result["error"] = _explain_error(err_text) or err_text
        result["raw_error"] = err_text
    return json.dumps(result, ensure_ascii=False)


def tool_agy_status(args: dict) -> str:
    """自检：agy 在不在、版本、可用模型、已接的 MCP。不消耗额度。"""
    binary = _agy_bin()
    if not binary:
        return _fail("找不到 agy：设 AGY_BIN 或确认 ~/.local/bin/agy")
    info = {"ok": True, "agy_bin": binary, "default_cwd": DEFAULT_CWD}
    try:
        v = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=60)
        info["version"] = (v.stdout or v.stderr or "").strip()[:80]
    except Exception as exc:
        info["version_error"] = str(exc)
    try:
        m = subprocess.run([binary, "--help"], capture_output=True, text=True, timeout=60)
        info["print_mode"] = ("--print" in (m.stdout or "")) or ("Run a single prompt non-interactively" in (m.stdout or ""))
    except Exception:
        pass
    try:
        mc = subprocess.run([binary, "mcp", "list"], capture_output=True, text=True, timeout=90)
        info["mcp"] = (mc.stdout or "").strip()[:600]
    except Exception as exc:
        info["mcp_error"] = str(exc)
    return json.dumps(info, ensure_ascii=False)


TOOLS = [
    {
        "name": "ask_agy",
        "description": (
            "把卡点交给本机 Antigravity（agy，Gemini 系）处理，同步等它返回。"
            "适合：需要另一条独立思路/另一家模型的判断，或让 agy 用它自己的 MCP（含 comind 脑图）干活。"
            "**必须传结构化 brief，别倒上下文**："
            "【目标】｜【已试过】｜【卡在哪】｜【证据】｜【假设】｜【要它做什么】｜【别重复】"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "brief": {"type": "string", "description": "结构化交接包（≤8000 字符）"},
                "workdir": {"type": "string", "description": "agy 的工作目录（默认当前项目）"},
                "mode": {"type": "string", "description": "执行模式：plan / accept-edits / auto（可选）"},
                "effort": {"type": "string", "description": "推理强度：low / medium / high / xhigh / max（可选）"},
                "model": {"type": "string", "description": "指定模型（agy models 看列表）"},
                "timeout": {"type": "number", "description": "最长等待秒数，默认 900，上限 1800"},
                "skip_permissions": {"type": "boolean", "description": "跳过工具权限确认（危险，仅在需要它实际操作时）"},
            },
            "required": ["brief"],
            "additionalProperties": False,
        },
    },
    {
        "name": "agy_status",
        "description": "检查 agy 是否可用：路径、版本、print 模式、已接的 MCP。不消耗额度，交接前先确认。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
]

HANDLERS = {
    "ask_agy": tool_ask_agy,
    "agy_status": tool_agy_status,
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
                "Antigravity 桥接：把卡点交给本机 agy（Gemini 系）。"
                "先 agy_status 确认可用；ask_agy 必须传结构化 brief，不要倒上下文。"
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
