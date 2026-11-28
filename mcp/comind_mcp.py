#!/usr/bin/env python3
"""CoMind MCP server —— 把脑图能力暴露给任意 MCP 客户端（Codex CLI / Copilot / Claude Desktop 等）。

设计要点：
- **零依赖**：只用 Python 标准库，stdio + 换行分隔的 JSON-RPC，不需要 pip install。
- **薄转发**：所有操作转发给本机 comind 服务（默认 127.0.0.1:8790），脑图读写逻辑只有一份。
- **只读 + 委派**：本 server 不暴露任何写工具。改图统一通过 `ask_agent` 交给脑图里的
  AI 助理执行——外部 AI 看得见、改不了，写入留在助理的会话里可追溯。

环境变量：
- SMM_API_BASE / SMM_PORT   连哪个 comind 服务（默认 http://127.0.0.1:8790）
- COMIND_MCP_TIMEOUT        单次请求超时秒数（默认 120）

用法（客户端配置里 command 直接指向本文件）：
    python3 /home/movexbot/CoMind/mcp/comind_mcp.py
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

API_BASE = (
    os.environ.get("SMM_API_BASE")
    or "http://127.0.0.1:" + os.environ.get("SMM_PORT", "8790")
).rstrip("/")
TIMEOUT = float(os.environ.get("COMIND_MCP_TIMEOUT", "120"))
SERVER_NAME = "comind"
SERVER_VERSION = "1.0.0"


# ─── HTTP 转发 ────────────────────────────────────────────────────────────────
def _http(method: str, path: str, body: dict | None = None, timeout: float | None = None) -> str:
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(API_BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout or TIMEOUT) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:1200]
        return json.dumps({"error": "HTTP %s" % exc.code, "detail": detail}, ensure_ascii=False)
    except Exception as exc:  # 连接被拒/DNS/超时
        return json.dumps(
            {"error": "连不上 CoMind (%s)：%s。确认 `comind` 服务在运行（systemctl --user status comind）" % (API_BASE, exc)},
            ensure_ascii=False,
        )


def _q(**kw) -> str:
    pairs = {k: v for k, v in kw.items() if v not in (None, "")}
    return ("?" + urllib.parse.urlencode(pairs)) if pairs else ""


# ─── 工具实现 ────────────────────────────────────────────────────────────────
def _need(args: dict, key: str) -> str | None:
    val = (args or {}).get(key)
    if val is None or str(val).strip() == "":
        return None
    return str(val).strip()


def tool_list_maps(args: dict) -> str:
    return _http("GET", "/api/maps")


def tool_get_mindmap(args: dict) -> str:
    mk = _need(args, "map_key")
    if not mk:
        return json.dumps({"error": "缺少 map_key。先调 list_maps 拿到文件名"}, ensure_ascii=False)
    return _http("GET", "/api/mindmap/peek" + _q(key=mk, branch=args.get("branch_uid")))


def tool_get_subtree(args: dict) -> str:
    mk, uid = _need(args, "map_key"), _need(args, "uid")
    if not mk or not uid:
        return json.dumps({"error": "需要 map_key 和 uid"}, ensure_ascii=False)
    return _http(
        "GET",
        "/api/mindmap/peek_subtree" + _q(key=mk, uid=uid, branch=args.get("branch_uid")),
    )


def tool_search_nodes(args: dict) -> str:
    q = _need(args, "q") or _need(args, "query") or _need(args, "text")
    if not q:
        return json.dumps({"error": "需要搜索关键词 q"}, ensure_ascii=False)
    return _http(
        "GET",
        "/api/mindmap/search" + _q(q=q, key=args.get("map_key"), limit=args.get("limit") or 20),
    )


def tool_get_background(args: dict) -> str:
    mk = _need(args, "map_key")
    if not mk:
        return json.dumps({"error": "缺少 map_key"}, ensure_ascii=False)
    return _http("GET", "/api/background" + _q(name=mk))


def tool_list_agents(args: dict) -> str:
    """列出这张图的 AI 助理（root + 各分支），ask_agent 的 branch_uid 从这里来。"""
    mk = _need(args, "map_key")
    if not mk:
        return json.dumps({"error": "缺少 map_key"}, ensure_ascii=False)
    return _http("GET", "/api/chat/%s/agents" % urllib.parse.quote(mk))


def tool_ask_agent(args: dict) -> str:
    """把任务交给某个节点助理执行（它可以改图），同步等它跑完并返回回复。"""
    mk = _need(args, "map_key")
    task = _need(args, "task") or _need(args, "message")
    if not mk or not task:
        return json.dumps({"error": "需要 map_key 和 task"}, ensure_ascii=False)
    try:
        wait = float(args.get("timeout") or 300)
    except (TypeError, ValueError):
        wait = 300.0
    wait = max(30.0, min(wait, 1800.0))
    return _http(
        "POST",
        "/api/agent/task",
        {
            "map_key": mk,
            "message": task,
            "branch_uid": (args.get("branch_uid") or "").strip(),
            "timeout": wait,
        },
        timeout=wait + 60.0,  # HTTP 超时要比任务超时宽，否则协议层先断
    )


# ─── 工具清单（MCP 标准 JSON Schema）──────────────────────────────────────────
def _tools() -> list[dict]:
    tools = [
        {
            "name": "list_maps",
            "description": "列出本机所有脑图文件（map_key、节点数、修改时间）。其他工具都需要 map_key，先调它。",
            "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
        },
        {
            "name": "search_nodes",
            "description": (
                "按关键词搜索节点，返回命中的 map_key / uid / 文本 / 路径 / 子节点数。"
                "只知道节点名字、不知道 uid 时用它定位；不传 map_key 则搜索所有脑图。"
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "q": {"type": "string", "description": "搜索关键词（子串匹配，不区分大小写）"},
                    "map_key": {"type": "string", "description": "限定在某张脑图内搜索；省略=搜全部"},
                    "limit": {"type": "integer", "description": "最多返回条数，默认 20，上限 100"},
                },
                "required": ["q"],
                "additionalProperties": False,
            },
        },
        {
            "name": "get_mindmap",
            "description": (
                "获取脑图骨架：全部节点 + #uid，文本截断到 60 字符、备注只显示〔含备注〕标记。"
                "大图优先用它导航，再用 get_subtree 展开目标节点。"
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "map_key": {"type": "string", "description": "脑图文件名（来自 list_maps）"},
                    "branch_uid": {"type": "string", "description": "只看某个分支子树（可选；省略=整张图）"},
                },
                "required": ["map_key"],
                "additionalProperties": False,
            },
        },
        {
            "name": "get_subtree",
            "description": "取指定节点的完整子树：面包屑路径 + 完整文本 + 备注（不截断）。先用 get_mindmap 或 search_nodes 拿到 uid。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "map_key": {"type": "string", "description": "脑图文件名"},
                    "uid": {"type": "string", "description": "节点 uid（来自 get_mindmap / search_nodes 的 #uid）"},
                    "branch_uid": {"type": "string", "description": "限定在某个分支子树内查找（可选）"},
                },
                "required": ["map_key", "uid"],
                "additionalProperties": False,
            },
        },
        {
            "name": "get_background",
            "description": "读取这张脑图的背景说明（主题、项目上下文、目标），动手前先看，避免理解错方向。",
            "inputSchema": {
                "type": "object",
                "properties": {"map_key": {"type": "string", "description": "脑图文件名"}},
                "required": ["map_key"],
                "additionalProperties": False,
            },
        },
        {
            "name": "list_agents",
            "description": (
                "列出这张脑图上的所有 AI 助理（root + 各节点分支）：branch_uid、分支名、"
                "是否正在回复、是否聊过。ask_agent 的 branch_uid 从这里取。"
            ),
            "inputSchema": {
                "type": "object",
                "properties": {"map_key": {"type": "string", "description": "脑图文件名"}},
                "required": ["map_key"],
                "additionalProperties": False,
            },
        },
        {
            "name": "ask_agent",
            "description": (
                "把任务交给脑图里的 AI 助理执行（同步等待，助理可以调研、思考并**直接改图**），"
                "返回它的回复文本 + 用到的工具 + 耗时。这是**唯一的写入途径**：外部客户端自己不能改图。"
                "branch_uid 省略 = 整张图的 root 助理；指定则在那条分支上干活。"
                "适合：“把这张图的 X 分支整理成 Y” 这类需要调用脑图工具的任务。"
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "map_key": {"type": "string", "description": "脑图文件名"},
                    "task": {"type": "string", "description": "要助理做的事（自然语言，它会看脑图上下文）"},
                    "branch_uid": {"type": "string", "description": "交给哪个节点助理（来自 list_agents）；省略=root"},
                    "timeout": {"type": "number", "description": "最长等待秒数，默认 300，上限 1800"},
                },
                "required": ["map_key", "task"],
                "additionalProperties": False,
            },
        },
    ]
    return tools


HANDLERS = {
    "list_maps": tool_list_maps,
    "search_nodes": tool_search_nodes,
    "get_mindmap": tool_get_mindmap,
    "get_subtree": tool_get_subtree,
    "get_background": tool_get_background,
    "list_agents": tool_list_agents,
    "ask_agent": tool_ask_agent,
}


# ─── JSON-RPC ────────────────────────────────────────────────────────────────
def _result(req_id, result):
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _error(req_id, code, message):
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def handle(req: dict) -> dict | None:
    method = req.get("method") or ""
    req_id = req.get("id")
    params = req.get("params") or {}

    if method == "initialize":
        # 回显客户端的协议版本，最大化兼容（不同客户端支持的版本不一）
        ver = params.get("protocolVersion") or "2024-11-05"
        return _result(req_id, {
            "protocolVersion": ver,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
            "instructions": (
                "CoMind 脑图服务器（**只读 + 委派**）。你无法直接改图：写入统一交给脑图里的 AI 助理。\n"
                "流程：list_maps 拿 map_key → search_nodes / get_mindmap 定位节点 → "
                "需要改图或需要判断时，用 list_agents 找到合适的助理，ask_agent 把任务交给它执行，"
                "它会用自己的脑图工具改图并回复你结果。"
            ),
        })
    if method in ("notifications/initialized", "notifications/cancelled"):
        return None  # 通知，无响应
    if method == "ping":
        return _result(req_id, {})
    if method == "tools/list":
        return _result(req_id, {"tools": _tools()})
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
        empty = "resources" if method == "resources/list" else "prompts"
        return _result(req_id, {empty: []})
    if req_id is None:
        return None
    return _error(req_id, -32601, "不支持的方法：%s" % method)


def main() -> None:
    out = sys.stdout
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            out.write(json.dumps(_error(None, -32700, "JSON 解析失败")) + "\n")
            out.flush()
            continue
        try:
            resp = handle(req)
        except Exception as exc:  # 绝不让异常打断 stdio 循环
            resp = _error(req.get("id"), -32603, "服务器内部错误：%s" % exc)
        if resp is not None:
            out.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out.flush()


if __name__ == "__main__":
    main()
