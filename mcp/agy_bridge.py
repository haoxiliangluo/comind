#!/usr/bin/env python3
"""Antigravity (agy) bridge MCP server —— 让 CoMind 的节点助理把活派给本机 agy。

与 codex_bridge.py 对称（共用 _mcp_common）：
- 结构化 brief 进，结构化回执出（不传上下文）
- 零依赖：标准库 + 本机 `agy` CLI（PATH 里常常没有它，会尝试常见安装位置）

⚠️ agy 的坑（实测）：
1. **出错时 exit code 仍可能是 0** —— 不能只靠返回码判断，必须解析 --output-format json 的 status 字段
2. 额度用尽时输出 `AGY_ERROR: {...}` + 最后一行 JSON 里 `"status":"ERROR"` / `"error":"...quota..."`
3. 调 comind MCP 需要在 ~/.gemini/antigravity-cli/settings.json 的 permissions.allow 里有 `mcp(comind/*)`

环境变量：
- AGY_BIN                          agy 可执行文件（默认自动查找）
- AGY_BRIDGE_DEFAULT_CWD           默认工作目录
- AGY_BRIDGE_TIMEOUT               单次最长等待秒数（默认 900）
- AGY_BRIDGE_MODEL                 强制模型（默认交给 agy 会话配置）
- AGY_BRIDGE_ALLOW_SKIP_PERMISSIONS 设为 1 才允许调用方传 skip_permissions（默认禁用）

用法（路径换成你本机的 mcp 目录）：
    pi mcp add agy -- python3 <CoMind>/mcp/agy_bridge.py
"""

import json
import os
import sys

if __package__:
    from . import _mcp_common as common
else:
    import _mcp_common as common

SERVER_NAME = "agy-bridge"
SERVER_VERSION = "1.1.0"
DEFAULT_CWD = os.environ.get("AGY_BRIDGE_DEFAULT_CWD") or os.getcwd()
MAX_BRIEF_CHARS = 8000
# Windows 经 .cmd 垫片启动时整条命令行上限 8191 字符；超出会被截断/失败
WIN_CMD_BRIEF_LIMIT = 6000
DEFAULT_TIMEOUT = common.env_float("AGY_BRIDGE_TIMEOUT", 900.0)
FORCED_MODEL = os.environ.get("AGY_BRIDGE_MODEL") or ""

_FAIL_STATUS = ("ERROR", "FAILED", "FAILURE", "TIMEOUT", "CANCELLED", "CANCELED", "ABORTED")

_fail = common.fail_json


def _agy_bin() -> str | None:
    env = os.environ.get("AGY_BIN")
    if env:
        found = common.resolve_bin(env)
        if found:
            return found
    candidates = ("~/.local/bin/agy",)
    if os.name == "nt":
        candidates = (
            "%LOCALAPPDATA%\\Programs\\agy\\agy.exe",
            "%LOCALAPPDATA%\\agy\\agy.exe",
            "%APPDATA%\\npm\\agy.cmd",
            "~\\.local\\bin\\agy.exe",
        )
    return common.resolve_bin("agy", candidates)


def _parse_result(stdout: str) -> dict | None:
    """解析 agy --output-format json 的结果：优先整段 JSON，再逐行/多行回溯找 JSON。"""
    text = (stdout or "").strip()

    def _ok(obj):
        return isinstance(obj, dict) and ("status" in obj or "response" in obj)

    if text.startswith("{"):
        try:
            obj = json.loads(text)
            if _ok(obj):
                return obj
        except json.JSONDecodeError:
            pass
    lines = text.splitlines()
    # 单行 JSON（最后一行优先）
    for line in reversed(lines):
        s = line.strip()
        if s.startswith("{"):
            try:
                obj = json.loads(s)
            except json.JSONDecodeError:
                continue
            if _ok(obj):
                return obj
    # 多行 pretty JSON：从每个以 "{" 开头的行起，尝试解析到末尾
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].lstrip().startswith("{"):
            try:
                obj = json.loads("\n".join(lines[i:]))
            except json.JSONDecodeError:
                continue
            if _ok(obj):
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
    brief, err = common.compose_brief(args)
    if err:
        return _fail(err)
    truncated = len(brief) > MAX_BRIEF_CHARS
    if truncated:
        brief = brief[:MAX_BRIEF_CHARS]

    binary = _agy_bin()
    if not binary:
        return _fail("找不到 agy：装好后设 AGY_BIN，或确认它在 PATH / ~/.local/bin 下")

    if os.name == "nt" and binary.lower().endswith((".cmd", ".bat")) and len(brief) > WIN_CMD_BRIEF_LIMIT:
        return _fail(
            "Windows 下经 .cmd 垫片调用 agy 时命令行上限约 8191 字符，当前 brief 过长（%d）；"
            "请精简到 %d 字符内" % (len(brief), WIN_CMD_BRIEF_LIMIT)
        )

    workdir = common.need_str(args, "workdir") or DEFAULT_CWD or os.getcwd()
    if not os.path.isdir(workdir):
        return _fail("workdir 不存在：%s" % workdir)
    timeout = common.clamp_timeout(args.get("timeout"), DEFAULT_TIMEOUT)

    # brief 以 "-" 开头（Markdown 列表等）可能被 CLI 解析成选项：加一个中性前缀
    prompt = brief if not brief.startswith("-") else "【交接包】\n" + brief
    # 不传 --print-timeout：默认 0s = 等这一轮跑完；超时由我们自己控。
    # （实测传 "60" 会被 agy 当成子命令，参数解析失败后只打印 help）
    cmd = [binary, "-p", prompt, "--output-format", "json"]
    mode = common.need_str(args, "mode") or ""
    if mode in ("plan", "accept-edits", "auto"):
        cmd += ["--mode", mode]
    effort = common.need_str(args, "effort") or ""
    if effort in ("low", "medium", "high", "xhigh", "max"):
        cmd += ["--effort", effort]
    model = common.need_str(args, "model") or FORCED_MODEL
    if model:
        cmd += ["--model", model]
    if args.get("skip_permissions"):
        if not common.env_flag("AGY_BRIDGE_ALLOW_SKIP_PERMISSIONS"):
            return _fail("skip_permissions 默认禁用：需在 MCP server 环境里显式设置 AGY_BRIDGE_ALLOW_SKIP_PERMISSIONS=1")
        cmd.append("--dangerously-skip-permissions")

    try:
        res = common.run_cli(cmd, cwd=workdir, timeout=timeout)
    except Exception as exc:
        return _fail("调用 agy 失败：%s" % exc)

    raw = res.stdout + (("\n" + res.stderr) if res.stderr else "")
    elapsed = round(res.elapsed, 1)
    if res.timed_out:
        return _fail("agy 超时（%.0fs 未返回）" % timeout, timeout_sec=timeout,
                     raw_output=raw[-2000:], elapsed_sec=elapsed)

    parsed = _parse_result(res.stdout) or _parse_result(raw)
    if not parsed:
        # 没有可解析的 JSON：说明启动就失败了（参数/权限/二进制损坏）
        hint = _explain_error(raw) or "agy 未返回可解析结果"
        return _fail(hint, raw_output=raw[-2000:], elapsed_sec=elapsed, exit_code=res.returncode)

    status = str(parsed.get("status") or "")
    err_text = str(parsed.get("error") or "")
    reply = str(parsed.get("response") or "")
    usage = parsed.get("usage") or {}
    status_failed = status.upper() in _FAIL_STATUS
    ok = not status_failed and not err_text and res.returncode == 0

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
        "exit_code": res.returncode,
    }
    if truncated:
        result["brief_truncated"] = True
        result["note"] = "brief 超 %d 字符已截断——交接包要精炼" % MAX_BRIEF_CHARS
    if not ok:
        # 失败必须带 error，MCP 才会标 isError
        detail = err_text or ("agy 状态 %s" % status if status_failed else "agy 非零退出（exit %s）" % res.returncode)
        result["error"] = _explain_error(detail) or detail
        result["raw_error"] = detail
        if not reply:
            result["raw_output"] = raw[-2000:]
    return json.dumps(result, ensure_ascii=False)


def tool_agy_status(args: dict) -> str:
    """自检：agy 在不在、版本、可用模型、已接的 MCP。不消耗额度。"""
    binary = _agy_bin()
    if not binary:
        return _fail("找不到 agy：设 AGY_BIN 或确认它在 PATH / ~/.local/bin 下")
    info = {"ok": True, "agy_bin": binary, "default_cwd": DEFAULT_CWD}
    try:
        v = common.run_cli([binary, "--version"], timeout=60)
        info["version"] = ((v.stdout or v.stderr).strip())[:80]
    except Exception as exc:
        info["version_error"] = str(exc)
    try:
        m = common.run_cli([binary, "--help"], timeout=60)
        info["print_mode"] = ("--print" in m.stdout) or ("Run a single prompt non-interactively" in m.stdout)
    except Exception:
        pass
    try:
        mc = common.run_cli([binary, "mcp", "list"], timeout=90)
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
            "**必须传结构化交接包，别倒上下文**：必填 goal + ask，可选 tried / blocker / evidence / assumption / avoid。"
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
                "brief": {"type": "string", "description": "（兼容旧写法）自由文本交接包（≤8000 字符）"},
                "workdir": {"type": "string", "description": "agy 的工作目录（默认当前项目）"},
                "mode": {"type": "string", "description": "执行模式：plan / accept-edits / auto（可选）"},
                "effort": {"type": "string", "description": "推理强度：low / medium / high / xhigh / max（可选）"},
                "model": {"type": "string", "description": "指定模型（agy models 看列表）"},
                "timeout": {"type": "number", "description": "最长等待秒数，默认 900，上限 1800"},
                "skip_permissions": {
                    "type": "boolean",
                    "description": "跳过工具权限确认（危险；server 端需设 AGY_BRIDGE_ALLOW_SKIP_PERMISSIONS=1 才生效）",
                },
            },
            "required": [],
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

INSTRUCTIONS = (
    "Antigravity 桥接：把卡点交给本机 agy（Gemini 系）。"
    "先 agy_status 确认可用；ask_agy 必须传结构化交接包（goal + ask 必填），不要倒上下文。"
)


def handle(req: dict) -> dict | None:
    return common.handle_request(
        req,
        server_name=SERVER_NAME,
        server_version=SERVER_VERSION,
        instructions=INSTRUCTIONS,
        tools=TOOLS,
        handlers=HANDLERS,
    )


def main() -> int:
    return common.run_stdio(handle)


if __name__ == "__main__":
    sys.exit(main())
