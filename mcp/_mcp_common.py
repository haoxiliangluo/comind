"""CoMind MCP 公共层（零依赖，仅标准库）。

三个 MCP server（comind_mcp / codex_bridge / agy_bridge）共用：
- JSON-RPC 分发（`handle_request`）与 stdio 循环（`run_stdio`，含 Windows UTF-8 修正）
- 参数/环境变量的安全解析（`env_float` / `need_str` / `clamp_timeout`）
- 结构化交接包拼装（`compose_brief`）
- 跨平台外部 CLI 执行（`run_cli`：stdin 隔离、UTF-8 解码、超时杀整棵进程树）

放一份，避免三份实现各自漂移。
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from typing import Callable

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")


# ─── 基础工具 ────────────────────────────────────────────────────────────────
def env_float(name: str, default: float) -> float:
    """读取浮点型环境变量；空串/非法值回退默认值，不在 import 时崩溃。"""
    raw = os.environ.get(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def need_str(args: dict | None, key: str) -> str | None:
    """取非空字符串参数；调用方传 int/list/空白都当作缺失，不抛 AttributeError。"""
    val = (args or {}).get(key)
    if val is None or isinstance(val, (dict, list)):
        return None
    s = str(val).strip()
    return s or None


def clamp_timeout(value, default: float, lo: float = 30.0, hi: float = 1800.0) -> float:
    try:
        t = float(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        t = default
    if t != t:  # NaN
        t = default
    return max(lo, min(t, hi))


def fail_json(msg: str, **extra) -> str:
    out = {"ok": False, "error": msg}
    out.update(extra)
    return json.dumps(out, ensure_ascii=False)


def env_flag(name: str) -> bool:
    return (os.environ.get(name) or "").strip().lower() in ("1", "true", "yes", "on")


# 交接包字段（codex / agy 共用）：(key, 中文标签)
BRIEF_FIELDS = (
    ("goal", "目标"),
    ("tried", "已试过"),
    ("blocker", "卡在哪"),
    ("evidence", "证据"),
    ("assumption", "假设"),
    ("ask", "要它做什么"),
    ("avoid", "别重复"),
)


def compose_brief(args: dict | None) -> tuple[str, str | None]:
    """拼交接包。返回 (brief, 错误信息)。

    结构化字段优先：只要填了任一结构化字段，就必须同时有 goal 与 ask；
    都没填时才退回自由文本 brief/task/prompt（兼容旧写法）。
    """
    args = args or {}
    parts = []
    present = set()
    for key, label in BRIEF_FIELDS:
        val = need_str(args, key)
        if val:
            present.add(key)
            parts.append("【%s】%s" % (label, val))
    if parts:
        if "goal" not in present or "ask" not in present:
            return "", "结构化交接包必须同时提供 goal（目标）与 ask（要它做什么）"
        return "\n".join(parts), None
    raw = args.get("brief") or args.get("task") or args.get("prompt")
    if isinstance(raw, str) and raw.strip():
        return raw.strip(), None
    return "", (
        "需要结构化交接包：goal（目标）+ ask（要它做什么）必填，"
        "可选 tried / blocker / evidence / assumption / avoid。不要倒整个上下文。"
    )


# ─── 外部 CLI 执行 ───────────────────────────────────────────────────────────
class CliResult:
    __slots__ = ("returncode", "stdout", "stderr", "timed_out", "elapsed")

    def __init__(self, returncode, stdout, stderr, timed_out, elapsed):
        self.returncode = returncode
        self.stdout = stdout or ""
        self.stderr = stderr or ""
        self.timed_out = timed_out
        self.elapsed = elapsed


def resolve_bin(name: str, extra_candidates: tuple[str, ...] = ()) -> str | None:
    """解析可执行文件：先 which（Windows 会带 PATHEXT 找到 .cmd/.exe），再试给定候选路径。"""
    if not name:
        return None
    if os.path.isabs(name) or os.sep in name or (os.altsep and os.altsep in name):
        return name if os.path.isfile(name) else None
    found = shutil.which(name)
    if found:
        return found
    for cand in extra_candidates:
        p = os.path.expanduser(os.path.expandvars(cand))
        if os.path.isfile(p):
            return p
    return None


def kill_process_tree(proc: subprocess.Popen) -> None:
    """杀掉子进程及其后代（避免 codex/agy 派生的工具进程变孤儿）。"""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            try:
                os.killpg(proc.pid, signal.SIGTERM)
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def run_cli(cmd: list[str], *, cwd: str | None = None, input_text: str | None = None,
            timeout: float = 900.0) -> CliResult:
    """运行外部 CLI。

    - 不给 input 时 stdin 一律接 DEVNULL：stdio MCP 的 fd 0 是 JSON-RPC 管道，
      绝不能让子进程继承它（会抢走/阻塞客户端消息）。
    - UTF-8 解码 + errors=replace：Windows 中文区域默认 GBK，否则会 UnicodeDecodeError。
    - 超时杀整棵进程树，并保留已产生的部分输出供诊断。
    """
    kwargs = dict(
        cwd=cwd,
        stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if os.name == "nt":
        kwargs["creationflags"] = (
            getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
    else:
        kwargs["start_new_session"] = True
    started = time.time()
    proc = subprocess.Popen(cmd, **kwargs)
    try:
        out, err = proc.communicate(input=input_text, timeout=timeout)
        return CliResult(proc.returncode, out, err, False, time.time() - started)
    except subprocess.TimeoutExpired:
        kill_process_tree(proc)
        try:
            out, err = proc.communicate(timeout=5)
        except Exception:
            out, err = "", ""
        return CliResult(proc.returncode if proc.returncode is not None else -1,
                         out, err, True, time.time() - started)


# ─── JSON-RPC ────────────────────────────────────────────────────────────────
def rpc_result(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def rpc_error(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _tool_is_error(text: str) -> bool:
    try:
        parsed = json.loads(text)
    except Exception:
        return False
    if not isinstance(parsed, dict):
        return False
    return bool(parsed.get("error")) or parsed.get("ok") is False


def handle_request(
    req: dict,
    *,
    server_name: str,
    server_version: str,
    instructions: str,
    tools: Callable[[], list] | list,
    handlers: dict,
    capabilities: dict | None = None,
) -> dict | None:
    """处理单条 JSON-RPC 请求。通知（无 id）返回 None。"""
    method = req.get("method") or ""
    req_id = req.get("id")
    params = req.get("params")
    if not isinstance(params, dict):
        params = {}

    if req_id is None and method.startswith("notifications/"):
        return None

    if method == "initialize":
        # 回显客户端协议版本，最大化兼容
        ver = params.get("protocolVersion")
        if not isinstance(ver, str) or not ver:
            ver = PROTOCOL_VERSIONS[0]
        return rpc_result(req_id, {
            "protocolVersion": ver,
            "capabilities": capabilities or {"tools": {"listChanged": False}},
            "serverInfo": {"name": server_name, "version": server_version},
            "instructions": instructions,
        })
    if method == "ping":
        return rpc_result(req_id, {})
    if method == "tools/list":
        return rpc_result(req_id, {"tools": tools() if callable(tools) else tools})
    if method == "tools/call":
        name = params.get("name") or ""
        args = params.get("arguments")
        fn = handlers.get(name)
        if fn is None:
            return rpc_error(req_id, -32602, "未知工具：%s" % name)
        try:
            text = fn(args if isinstance(args, dict) else {})
        except Exception as exc:  # 工具内部异常不该打断 server
            text = fail_json("工具执行异常：%s" % exc)
        return rpc_result(req_id, {
            "content": [{"type": "text", "text": text}],
            "isError": _tool_is_error(text),
        })
    # 空能力集：客户端探测这些方法时给合法空结果，而不是报错
    if method == "resources/list":
        return rpc_result(req_id, {"resources": []})
    if method == "resources/templates/list":
        return rpc_result(req_id, {"resourceTemplates": []})
    if method == "prompts/list":
        return rpc_result(req_id, {"prompts": []})
    if method == "completion/complete":
        return rpc_result(req_id, {"completion": {"values": [], "hasMore": False}})
    if method == "logging/setLevel":
        return rpc_result(req_id, {})
    if method.startswith("notifications/") or req_id is None:
        return None
    return rpc_error(req_id, -32601, "不支持的方法：%s" % method)


def dispatch(payload, handle_one: Callable[[dict], dict | None]):
    """处理单条或批量 JSON-RPC；返回 (响应体, 是否无需响应)。"""
    if isinstance(payload, list):
        if not payload:
            return rpc_error(None, -32600, "空的批量请求"), False
        out = []
        for item in payload:
            if not isinstance(item, dict):
                out.append(rpc_error(None, -32600, "无效请求"))
                continue
            r = _safe_handle(item, handle_one)
            if r is not None:
                out.append(r)
        return (out if out else None), (not out)
    if not isinstance(payload, dict):
        return rpc_error(None, -32600, "无效请求"), False
    resp = _safe_handle(payload, handle_one)
    return resp, resp is None


def _safe_handle(req: dict, handle_one):
    try:
        return handle_one(req)
    except Exception as exc:
        return rpc_error(req.get("id"), -32603, "服务器内部错误：%s" % exc)


def setup_stdio_utf8() -> None:
    """MCP 约定 stdio 为 UTF-8；Windows 默认是 GBK/cp1252 且会把 \\n 转成 \\r\\n。"""
    for stream, kw in ((sys.stdin, {"encoding": "utf-8", "errors": "replace"}),
                       (sys.stdout, {"encoding": "utf-8", "newline": "\n"}),
                       (sys.stderr, {"encoding": "utf-8", "errors": "replace"})):
        try:
            stream.reconfigure(**kw)  # type: ignore[attr-defined]
        except Exception:
            pass


def run_stdio(handle_one: Callable[[dict], dict | None]) -> int:
    setup_stdio_utf8()
    out = sys.stdout
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            out.write(json.dumps(rpc_error(None, -32700, "JSON 解析失败")) + "\n")
            out.flush()
            continue
        resp, _ = dispatch(payload, handle_one)
        if resp is not None:
            out.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out.flush()
    return 0
