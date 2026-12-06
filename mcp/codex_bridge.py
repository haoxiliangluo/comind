#!/usr/bin/env python3
"""Codex bridge MCP server —— 让 CoMind 的节点助理把卡点交给本机 Codex 处理。

反面设计：**不要**把整个会话上下文丢给 Codex（又贵又慢还容易跑偏）。
这里要求传一份**结构化交接包（brief）**：目标、已试过什么、卡在哪、证据、我的假设、要它做什么。

零依赖：Python 标准库 + 本机 `codex` CLI（`codex exec`，用 ChatGPT/Codex 订阅）。

环境变量：
- CODEX_BIN                  codex 可执行文件（默认 `codex`）
- CODEX_BRIDGE_DEFAULT_CWD   默认工作目录（默认当前目录）
- CODEX_BRIDGE_TIMEOUT       单次最长等待秒数（默认 900）
- CODEX_BRIDGE_MODEL         强制使用的模型（默认交给 codex 自己选）
- CODEX_BRIDGE_ALLOW_BYPASS  设为 1 才允许调用方传 bypass_sandbox（默认禁用，防提示注入提权）

用法（路径换成你本机的 mcp 目录）：
    pi mcp add codex -- python3 <CoMind>/mcp/codex_bridge.py
"""

import json
import os
import sys

if __package__:
    from . import _mcp_common as common
else:
    import _mcp_common as common

SERVER_NAME = "codex-bridge"
SERVER_VERSION = "1.1.0"
CODEX_BIN = os.environ.get("CODEX_BIN") or "codex"
DEFAULT_CWD = os.environ.get("CODEX_BRIDGE_DEFAULT_CWD") or os.getcwd()
MAX_BRIEF_CHARS = 8000  # 防止把整个会话上下文倒过去
DEFAULT_TIMEOUT = common.env_float("CODEX_BRIDGE_TIMEOUT", 900.0)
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

_fail = common.fail_json


def _codex_bin() -> str | None:
    return common.resolve_bin(CODEX_BIN)


def _strip_banner(text: str) -> str:
    """只在确认存在 codex exec 头部横幅时才剥离（首个非空行以 OpenAI Codex 开头，
    到第二条 -------- 分隔线之间）。没有横幅就原样返回——正文里的 Markdown 分隔线不能被误吃。"""
    lines = text.splitlines()
    first = next((ln.strip() for ln in lines if ln.strip()), "")
    if not (first.lower().startswith("openai codex") or first.startswith("--------")):
        return text.strip()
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
    for needle, hint in ERROR_HINTS.items():
        if needle in low:
            return hint
    # ERROR: 开头的行才算硬错（排除已识别的警告行）
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("ERROR:") and not any(w in s.lower() for w in WARNING_PATTERNS):
            return "codex 报错（见 raw_output）"
    return None


def tool_ask_codex(args: dict) -> str:
    brief, err = common.compose_brief(args)
    if err:
        return _fail(err)
    truncated = len(brief) > MAX_BRIEF_CHARS
    if truncated:
        brief = brief[:MAX_BRIEF_CHARS]

    binary = _codex_bin()
    if not binary:
        return _fail(ERROR_HINTS["command not found"], codex_bin=CODEX_BIN)

    workdir = common.need_str(args, "workdir") or DEFAULT_CWD or os.getcwd()
    if not os.path.isdir(workdir):
        return _fail("workdir 不存在：%s" % workdir)
    timeout = common.clamp_timeout(args.get("timeout"), DEFAULT_TIMEOUT)

    cmd = [binary, "exec", "--skip-git-repo-check", "-C", workdir]
    model = common.need_str(args, "model") or FORCED_MODEL
    if model:
        cmd += ["-m", model]
    if args.get("bypass_sandbox"):
        if not common.env_flag("CODEX_BRIDGE_ALLOW_BYPASS"):
            return _fail("bypass_sandbox 默认禁用：需在 MCP server 环境里显式设置 CODEX_BRIDGE_ALLOW_BYPASS=1")
        cmd.append("--dangerously-bypass-approvals-and-sandbox")

    try:
        # brief 走 stdin：避免命令行长度与转义问题
        res = common.run_cli(cmd, input_text=brief, timeout=timeout)
    except Exception as exc:
        return _fail("调用 codex 失败：%s" % exc)

    raw = res.stdout + (("\n" + res.stderr) if res.stderr else "")
    if res.timed_out:
        return _fail("codex 超时（%.0fs 未返回）" % timeout, timeout_sec=timeout,
                     raw_output=raw[-2000:], elapsed_sec=round(res.elapsed, 1))

    reply = _strip_banner(res.stdout)
    failed_exit = res.returncode != 0
    # 仅在 stderr 或失败/空回复时扫描错误关键词：成功回复正文里提到 "usage limit" 等不能判失败
    err_hint = _detect_error(res.stderr) if res.stderr else None
    if err_hint is None and (failed_exit or not reply):
        err_hint = _detect_error(raw)
    if err_hint is None and failed_exit:
        err_hint = "codex 非零退出（exit %s，见 raw_output）" % res.returncode
    if err_hint is None and not reply:
        err_hint = "codex 未返回内容（见 raw_output）"

    result = {
        "ok": not failed_exit and err_hint is None,
        "codex_brief_chars": len(brief),
        "elapsed_sec": round(res.elapsed, 1),
        "exit_code": res.returncode,
        "reply": reply,
    }
    if truncated:
        result["brief_truncated"] = True
        result["note"] = "brief 超过 %d 字符已截断——交接包应该精炼，别把整个上下文倒过去" % MAX_BRIEF_CHARS
    if err_hint:
        result["ok"] = False
        result["error"] = err_hint
        result["raw_output"] = raw[-2000:]
    return json.dumps(result, ensure_ascii=False)


def tool_codex_status(args: dict) -> str:
    """快速自检：codex 是否在、什么版本、登录方式。"""
    found = _codex_bin()
    if not found:
        return _fail(ERROR_HINTS["command not found"], codex_bin=CODEX_BIN)
    info = {"ok": True, "codex_bin": found, "path": found}
    for key, extra in (("version", ["--version"]), ("login", ["login", "status"])):
        try:
            r = common.run_cli([found] + extra, timeout=30)
            info[key] = ((r.stdout or r.stderr).strip())[:200]
        except Exception as exc:
            info[key + "_error"] = str(exc)
    info["default_cwd"] = DEFAULT_CWD
    return json.dumps(info, ensure_ascii=False)


TOOLS = [
    {
        "name": "ask_codex",
        "description": (
            "把卡点交给本机 Codex（能力比本机 agent 强）处理，同步等它返回。"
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
                    "description": "允许 Codex 跳过沙箱执行命令（危险；server 端需设 CODEX_BRIDGE_ALLOW_BYPASS=1 才生效）",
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

INSTRUCTIONS = (
    "Codex 桥接：把你自己搞不定的卡点交给本机 Codex。"
    "调用前先用 codex_status 确认可用；ask_codex 必须传结构化 brief"
    "（目标/已试过/卡在哪/证据/假设/要它做什么/别重复），不要倒整个对话上下文。"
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
