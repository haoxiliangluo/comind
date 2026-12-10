#!/usr/bin/env python3
"""CoMind MCP server —— 把脑图能力暴露给**任意** MCP 客户端。

设计要点：
- **零依赖**：只用 Python 标准库，不需要 pip install。
- **双传输**：stdio（默认，本地 CLI 客户端）与 Streamable HTTP（`--transport http`，
  给 web/远程/容器里的客户端）。同一份逻辑，换传输不换行为。
- **薄转发**：所有操作转发给本机 comind 服务（默认 127.0.0.1:8789），脑图逻辑只有一份。
- **只读 + 委派**：本 server 不暴露任何写工具。改图统一通过 `ask_agent` 交给脑图里的
  AI 助理执行——外部 AI 看得见、改不了，写入留在助理的会话里可追溯。

环境变量：
- SMM_API_BASE / SMM_PORT   连哪个 comind 服务（默认 http://127.0.0.1:8789）
- COMIND_MCP_TIMEOUT        单次请求超时秒数（默认 120）
- COMIND_MCP_TOKEN          HTTP 传输的 Bearer token（等价于 --token）

用法：
    python3 comind_mcp.py                                  # stdio（客户端配置里指向本文件）
    python3 comind_mcp.py --transport http --port 8799      # HTTP 传输
    python3 comind_mcp.py --help

客户端接入示例（stdio）：
    agy mcp add comind python3 /path/to/comind_mcp.py
    codex mcp add comind -- python3 /path/to/comind_mcp.py
    # 任意客户端：command=python3, args=["/path/to/comind_mcp.py"]

客户端接入示例（HTTP）：
    agy mcp add --type http comind http://127.0.0.1:8799/mcp
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

if __package__:
    from . import _mcp_common as common
else:
    import _mcp_common as common

API_BASE = (
    os.environ.get("SMM_API_BASE")
    or "http://127.0.0.1:" + (os.environ.get("SMM_PORT") or "8789")
).rstrip("/")
TIMEOUT = common.env_float("COMIND_MCP_TIMEOUT", 120.0)
SERVER_NAME = "comind"
SERVER_VERSION = "1.2.0"


def _opener_for(url: str):
    """本机地址直连：绕过 HTTP(S)_PROXY（Clash/公司代理会把 127.0.0.1 也转发走导致连不上）。"""
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    if host in ("127.0.0.1", "localhost", "::1"):
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


# ─── HTTP 转发（到 comind 服务）────────────────────────────────────────────────
def _http(method: str, path: str, body: dict | None = None, timeout: float | None = None) -> str:
    data = None
    headers = {"Accept": "application/json"}
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(API_BASE + path, data=data, headers=headers, method=method)
    try:
        with _opener_for(API_BASE).open(req, timeout=timeout or TIMEOUT) as resp:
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
_need = common.need_str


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
    return _http("GET", "/api/chat/%s/agents" % urllib.parse.quote(mk, safe=""))


BRIEF_LABELS = (
    ("goal", "目标"),
    ("tried", "已试过"),
    ("blocker", "卡在哪"),
    ("evidence", "证据"),
    ("ask", "要你做什么"),
)
BRIEF_RULES = (
    "\n交接约定：只给结论、证据和要对方做的事，不要索取或复述发起方的完整上下文。"
    "完成后必须在回复**末尾**附一个 JSON 回执块："
    '{"status":"ok|blocked|partial","summary":"一句结论","changes":[],'
    '"evidence":[],"open_questions":[]}'
)


def _format_brief(brief: dict) -> str:
    """把交接包渲染成五段提示。

    同时作为 message 下发：旧版后端（未重启）不认 brief 字段但认 message，
    这样 MCP 能兼容新旧两版服务，不用等重启。
    """
    lines = []
    for key, label in BRIEF_LABELS:
        val = str((brief or {}).get(key) or "").strip()
        lines.append("【%s】%s" % (label, val or "（未提供）"))
    return "\n".join(lines) + BRIEF_RULES


def tool_ask_agent(args: dict) -> str:
    """把任务交给某个节点助理执行（它可以改图），同步等它跑完并返回结构化回执。"""
    mk = _need(args, "map_key")
    goal = _need(args, "goal")
    ask = _need(args, "ask")
    if not mk or not goal or not ask:
        return json.dumps({
            "error": "需要 map_key + goal + ask。交接包是结构化的：goal / tried / blocker / evidence / ask"
                     "（只给结论与卡点，不要把整段上下文倒过来）",
        }, ensure_ascii=False)
    try:
        wait = float(args.get("timeout") or 300)
    except (TypeError, ValueError):
        wait = 300.0
    wait = max(30.0, min(wait, 1800.0))
    branch = _need(args, "branch_uid") or ""
    handle = (_need(args, "handle") or "").lstrip("@")
    if handle and not branch:
        resolved = _http("GET", "/api/agent/resolve" + _q(map_key=mk, handle=handle))
        try:
            data = json.loads(resolved)
        except Exception:
            return resolved
        if isinstance(data, dict) and data.get("error"):
            return resolved
        branch = str((data or {}).get("branch_uid") or "")
    body = {
        "map_key": mk,
        "branch_uid": branch,
        "timeout": wait,
        "brief": {
            "goal": goal,
            "tried": _need(args, "tried") or "",
            "blocker": _need(args, "blocker") or "",
            "evidence": _need(args, "evidence") or "",
            "ask": ask,
        },
    }
    # 旧版后端只认 message（不认 brief）；新版优先 brief。两份都发，兼容两版服务。
    body["message"] = _format_brief(body["brief"])
    raw = _http("POST", "/api/agent/task", body, timeout=wait + 60.0)
    try:
        obj = json.loads(raw)
    except Exception:
        return raw
    if isinstance(obj, dict) and obj.get("ok") and obj.get("receipt_valid") is False:
        obj["_hint"] = "目标助理没按约定输出 JSON 回执，receipt 是后端兜底的——请核对 reply 再决定下一步"
    return json.dumps(obj, ensure_ascii=False)


def tool_ask_agents_parallel(args: dict) -> str:
    """一次把多份任务发给不同助理，并发执行后统一返回。"""
    tasks = (args or {}).get("tasks")
    if not isinstance(tasks, list) or not tasks:
        return json.dumps({"error": "需要 tasks 数组"}, ensure_ascii=False)
    if len(tasks) > 8:
        return json.dumps({"error": "一次最多 8 个并行任务"}, ensure_ascii=False)
    payload = []
    for t in tasks:
        if not isinstance(t, dict):
            return json.dumps({"error": "tasks 每项必须是对象"}, ensure_ascii=False)
        mk = str(t.get("map_key") or "").strip()
        if not mk:
            return json.dumps({"error": "每个任务需要 map_key"}, ensure_ascii=False)
        item = {
            "map_key": mk,
            "branch_uid": str(t.get("branch_uid") or "").strip(),
            "handle": str(t.get("handle") or "").strip(),
            "message": str(t.get("message") or t.get("ask") or "").strip(),
        }
        if not item["message"]:
            return json.dumps({"error": "每个任务需要 message（或 ask）"}, ensure_ascii=False)
        payload.append(item)
    try:
        wait = float((args or {}).get("timeout") or 300)
    except (TypeError, ValueError):
        wait = 300.0
    wait = max(30.0, min(wait, 1800.0))
    return _http(
        "POST",
        "/api/agent/tasks",
        {"tasks": payload, "timeout": wait},
        timeout=wait + 60.0,  # 并行整体超时和单个任务同一个量级，留点余量
    )


def tool_agent_history(args: dict) -> str:
    """读某个助理的聊天记录（按 handle 短码或 branch_uid）。"""
    mk = _need(args, "map_key")
    if not mk:
        return json.dumps({"error": "需要 map_key"}, ensure_ascii=False)
    return _http(
        "GET",
        "/api/agent/history"
        + _q(
            map_key=mk,
            handle=_need(args, "handle") or "",
            branch=_need(args, "branch_uid") or "",
            limit=args.get("limit") or 30,
        ),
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
            "name": "get_agent_history",
            "description": (
                "读某个 AI 助理的聊天记录（按 handle 或 branch_uid），返回它的节点路径 + 最近若干条消息。"
                "想知道「那个助理到底聊了什么」时用它，不要索取对方的完整上下文。"
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "map_key": {"type": "string", "description": "脑图文件名"},
                    "handle": {"type": "string", "description": "助理短码（如 @ns0e0）"},
                    "branch_uid": {"type": "string", "description": "或直接给 branch_uid"},
                    "limit": {"type": "integer", "description": "返回最近多少条，默认 30，上限 200"},
                },
                "required": ["map_key"],
                "additionalProperties": False,
            },
        },
        {
            "name": "ask_agents_parallel",
            "description": (
                "**并行**把多份任务同时交给多个助理（不同分支），一次返回全部回执。"
                "每个子任务走独立调用链，不会互相消耗「单链委派次数」；"
                "同一个助理不能同时接两个任务（会返回 busy）。"
                "适合「让 3 个分支同时各查一块，然后我汇总」这类扇形任务。"
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "tasks": {
                        "type": "array",
                        "description": "任务数组，最多 8 个",
                        "items": {
                            "type": "object",
                            "properties": {
                                "map_key": {"type": "string", "description": "脑图文件名"},
                                "handle": {"type": "string", "description": "助理短码（如 @kmcdq）"},
                                "branch_uid": {"type": "string", "description": "或直接给 branch_uid"},
                                "message": {"type": "string", "description": "要该助理做的事"},
                            },
                            "required": ["map_key", "message"],
                        },
                    },
                    "timeout": {"type": "number", "description": "单个任务最长等待秒数，默认 300"},
                },
                "required": ["tasks"],
                "additionalProperties": False,
            },
        },
        {
            "name": "ask_agent",
            "description": (
                "把任务交给脑图里的 AI 助理执行（同步等待，助理可以调研、思考并**直接改图**），"
                "返回结构化回执：status / summary / changes / evidence / open_questions，"
                "外加 receipt_valid 标记回执是否合规。这是**唯一的写入途径**：外部客户端自己不能改图。"
                "交接包必须结构化（goal / tried / blocker / evidence / ask）——只给结论和卡点，"
                "不要把整段对话上下文倒过来。同一回合可多次调用实现多轮编排；"
                "被 cyclic/depth/deadline 拒绝时换思路，不要重试同一条链。"
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "map_key": {"type": "string", "description": "脑图文件名"},
                    "goal": {"type": "string", "description": "要达成什么（一句话）"},
                    "ask": {"type": "string", "description": "要助理具体做什么：判断 / 改图 / 调研"},
                    "handle": {"type": "string", "description": "助理短码（如 @ns0e0，来自 list_agents / 双击分支标签复制）"},
                    "branch_uid": {"type": "string", "description": "或直接给 branch_uid（与 handle 二选一）；省略=root"},
                    "tried": {"type": "string", "description": "已试过什么、各自结果"},
                    "blocker": {"type": "string", "description": "具体卡在哪：报错原文 / 现象 / 复现步骤"},
                    "evidence": {"type": "string", "description": "证据：文件:行、节点 uid、命令、日志片段"},
                    "timeout": {"type": "number", "description": "最长等待秒数，默认 300，上限 1800"},
                },
                "required": ["map_key", "goal", "ask"],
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
    "get_agent_history": tool_agent_history,
    "ask_agents_parallel": tool_ask_agents_parallel,
    "ask_agent": tool_ask_agent,
}

INSTRUCTIONS = (
    "CoMind 脑图服务器（**只读 + 委派**）。你无法直接改图：写入统一交给脑图里的 AI 助理。\n"
    "流程：list_maps 拿 map_key → search_nodes / get_mindmap 定位节点 → "
    "需要改图或需要判断时，用 list_agents 找到合适的助理，ask_agent 把任务交给它执行，"
    "它会用自己的脑图工具改图并回复你结果。"
)


# ─── JSON-RPC（公共逻辑在 _mcp_common）──────────────────────────────────────
_rpc_error = common.rpc_error


def handle(req: dict) -> dict | None:
    return common.handle_request(
        req,
        server_name=SERVER_NAME,
        server_version=SERVER_VERSION,
        instructions=INSTRUCTIONS,
        tools=_tools,
        handlers=HANDLERS,
        capabilities={
            "tools": {"listChanged": False},
            "resources": {"listChanged": False, "subscribe": False},
            "prompts": {"listChanged": False},
        },
    )


def _dispatch(payload):
    return common.dispatch(payload, handle)


# ─── 传输 1：stdio ───────────────────────────────────────────────────────────
def run_stdio() -> int:
    return common.run_stdio(handle)


# ─── 传输 2：Streamable HTTP ─────────────────────────────────────────────────
MAX_BODY_BYTES = 4 * 1024 * 1024      # 单个请求体上限（防 OOM）
HTTP_SOCKET_TIMEOUT = 30.0            # 单连接读超时（防慢连接占满线程）
_LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1", "[::1]")


def _is_loopback_bind(host: str) -> bool:
    return (host or "").strip().lower() in _LOOPBACK_HOSTS


def _host_only(host_header: str) -> str:
    """从 Host 头里取主机名（去端口，兼容 [::1]:8799）。"""
    h = (host_header or "").strip().lower()
    if h.startswith("["):
        end = h.find("]")
        return h[1:end] if end > 0 else h
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def _build_http_server(host: str, port: int, token: str | None, cors_origins: tuple[str, ...] = ()):
    """构造带本地防线与 Bearer 校验的 Streamable HTTP server 实例（便于运行与单测）。"""
    import hmac
    import uuid
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    allowed_hosts = set(h.strip("[]") for h in _LOOPBACK_HOSTS)
    if host and not _is_loopback_bind(host) and host not in ("0.0.0.0", "::"):
        allowed_hosts.add(host.lower())

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "%s-mcp/%s" % (SERVER_NAME, SERVER_VERSION)
        timeout = HTTP_SOCKET_TIMEOUT

        def log_message(self, fmt, *args):
            sys.stderr.write("[comind-mcp] " + (fmt % args) + "\n")

        # —— 基础设施 ——
        def _cors(self):
            origin = self.headers.get("Origin") or ""
            # 默认不开 CORS（浏览器页面不该能直接调本 server）；仅回显显式允许的来源
            if origin and (origin in cors_origins or "*" in cors_origins):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers",
                                 "content-type, authorization, mcp-session-id, mcp-protocol-version, accept")
                self.send_header("Access-Control-Allow-Methods", "POST, GET, DELETE, OPTIONS")
                self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id")

        def _body(self, code: int, payload, extra: dict | None = None, ctype="application/json",
                  close: bool = False):
            if payload is None:
                body = b""
            elif isinstance(payload, str):
                body = payload.encode("utf-8")
            else:
                body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self._cors()
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            if close:
                self.send_header("Connection", "close")
                self.close_connection = True
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def _path_ok(self) -> bool:
            return urllib.parse.urlparse(self.path).path in ("/mcp", "/mcp/")

        def _token_ok(self) -> bool:
            if not token:
                return True
            got = (self.headers.get("Authorization") or "").strip()
            scheme, _, cred = got.partition(" ")
            if scheme.lower() != "bearer":
                return False
            return hmac.compare_digest(cred.strip().encode("utf-8"), token.encode("utf-8"))

        def _origin_host_ok(self) -> bool:
            """防 DNS rebinding / 跨站调用：无 token 时必须是本机 Host；带 Origin 时必须本机或显式允许。"""
            origin = self.headers.get("Origin")
            if origin:
                if origin in cors_origins or "*" in cors_origins:
                    return True
                o_host = _host_only(urllib.parse.urlparse(origin).netloc)
                if o_host not in allowed_hosts and not (token and self._token_ok()):
                    return False
            if not token:
                if _host_only(self.headers.get("Host") or "") not in allowed_hosts:
                    return False
            return True

        def _gate(self) -> bool:
            """统一前置检查（所有方法）：路径 → Origin/Host → 认证。通过返回 True。"""
            if not self._path_ok():
                self._body(404, {"error": "not found"})
                return False
            if not self._origin_host_ok():
                self._body(403, _rpc_error(None, -32002, "禁止的 Origin/Host"))
                return False
            if not self._token_ok():
                self._body(401, _rpc_error(None, -32001, "需要 Authorization: Bearer <token>"))
                return False
            return True

        # —— 方法 ——
        def do_OPTIONS(self):
            self._body(204, None)

        def do_GET(self):
            if not self._gate():
                return
            # 本 server 不主动推送消息：告知客户端只支持 POST
            self._body(405, {"error": "method not allowed", "hint": "POST JSON-RPC to this endpoint"},
                       extra={"Allow": "POST, DELETE, OPTIONS"})

        def do_DELETE(self):
            if not self._gate():
                return
            self._body(200, {})   # 会话终止：无状态，直接成功

        def do_POST(self):
            if not self._gate():
                return
            if (self.headers.get("Transfer-Encoding") or "").lower() not in ("", "identity"):
                return self._body(411, _rpc_error(None, -32600, "不支持 chunked，请带 Content-Length"), close=True)
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._body(400, _rpc_error(None, -32600, "Content-Length 非法"), close=True)
            if length < 0:
                return self._body(400, _rpc_error(None, -32600, "Content-Length 非法"), close=True)
            if length > MAX_BODY_BYTES:
                return self._body(413, _rpc_error(None, -32600, "请求体过大（上限 %d 字节）" % MAX_BODY_BYTES),
                                  close=True)
            raw = self.rfile.read(length) if length else b""
            try:
                payload = json.loads(raw.decode("utf-8") or "null")
            except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                return self._body(400, _rpc_error(None, -32700, "JSON 解析失败：%s" % exc))
            if payload is None:
                return self._body(400, _rpc_error(None, -32600, "空的 JSON-RPC 请求"))

            resp, is_notification = _dispatch(payload)
            if is_notification or resp is None:
                return self._body(202, None)

            extra = {}
            # initialize 时下发会话 id（无状态实现，客户端回传与否都接受）
            if isinstance(payload, dict) and payload.get("method") == "initialize":
                extra["Mcp-Session-Id"] = uuid.uuid4().hex
            # 客户端声明接受 SSE 就按 SSE 回，否则普通 JSON
            accept = self.headers.get("Accept") or ""
            if "text/event-stream" in accept:
                data = json.dumps(resp, ensure_ascii=False)
                extra["Cache-Control"] = "no-cache"
                return self._body(200, "event: message\ndata: %s\n\n" % data, extra=extra,
                                  ctype="text/event-stream")
            self._body(200, resp, extra=extra)

    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    return srv


def run_http(host: str, port: int, token: str | None, cors_origins: tuple[str, ...] = ()) -> int:
    if not token and not _is_loopback_bind(host) and not common.env_flag("COMIND_MCP_ALLOW_NO_TOKEN"):
        sys.stderr.write(
            "[comind-mcp] 拒绝启动：监听非本机地址 %s 时必须设置 --token（或 COMIND_MCP_TOKEN）。\n"
            "              确需无认证请显式设置 COMIND_MCP_ALLOW_NO_TOKEN=1。\n" % host
        )
        return 2

    srv = _build_http_server(host, port, token, cors_origins)
    sys.stderr.write("[comind-mcp] HTTP 传输已启动：http://%s:%d/mcp  (转发到 %s)\n" % (host, port, API_BASE))
    if token:
        sys.stderr.write("[comind-mcp] 已启用 Bearer token 认证\n")
    elif not _is_loopback_bind(host):
        sys.stderr.write("[comind-mcp] ⚠️ 非本机监听且未启用 token（COMIND_MCP_ALLOW_NO_TOKEN=1）——任何能连上的人都能读图/派活\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        sys.stderr.write("\n[comind-mcp] 收到 Ctrl-C，退出\n")
    finally:
        srv.server_close()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(
        prog="comind_mcp.py",
        description="CoMind MCP server —— 把脑图能力暴露给任意 MCP 客户端（stdio / Streamable HTTP）",
    )
    ap.add_argument("--transport", choices=("stdio", "http"), default="stdio",
                    help="传输方式：stdio（默认，本地 CLI 客户端）或 http（web/远程客户端）")
    ap.add_argument("--host", default="127.0.0.1", help="HTTP 监听地址（默认 127.0.0.1）")
    ap.add_argument("--port", type=int, default=8799, help="HTTP 监听端口（默认 8799）")
    ap.add_argument("--token", default=os.environ.get("COMIND_MCP_TOKEN") or "",
                    help="HTTP 传输的 Bearer token；非本机监听时必须设置")
    ap.add_argument("--cors-origin", action="append", default=[],
                    help="允许跨域调用的浏览器来源（可重复）；默认不开放 CORS")
    ap.add_argument("--version", action="version", version="%(prog)s " + SERVER_VERSION)
    args = ap.parse_args()

    if args.transport == "http":
        return run_http(args.host, args.port, args.token.strip() or None, tuple(args.cors_origin))
    return run_stdio()


if __name__ == "__main__":
    sys.exit(main())
