"""Batch 3 测试：MCP 公共层、bridge 安全门控与解析、comind_mcp HTTP 防线、资源安装器与 .prompt.md 生命周期。"""

from __future__ import annotations

import http.client
import io
import json
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MCP_DIR = ROOT / "mcp"
SCRIPTS_DIR = ROOT / "scripts"
for _p in (str(MCP_DIR), str(SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import _mcp_common  # noqa: E402
import agy_bridge  # noqa: E402
import chat_service  # noqa: E402
import codex_bridge  # noqa: E402
import comind_mcp  # noqa: E402
import install_pi_resources  # noqa: E402


# ----------------------------------------------------------------------
# mcp/_mcp_common.py
# ----------------------------------------------------------------------


def test_compose_brief_formats_structured_and_fallback():
    brief, err = _mcp_common.compose_brief({"brief": "检查 bug"})
    assert err is None and brief == "检查 bug"

    # 填了部分结构化字段但缺少 ask -> 明确报错
    _, err_missing = _mcp_common.compose_brief({"goal": "修 bug"})
    assert err_missing and "ask" in err_missing

    brief2, err2 = _mcp_common.compose_brief({
        "goal": "定位崩溃",
        "ask": "修复超时",
        "tried": "看日志",
        "evidence": "traceback",
    })
    assert err2 is None
    assert "【目标】定位崩溃" in brief2
    assert "【已试过】看日志" in brief2
    assert "【证据】traceback" in brief2
    assert "【要它做什么】修复超时" in brief2


def test_dispatch_handles_single_empty_and_batch():
    tools = [{"name": "ok_tool", "inputSchema": {"type": "object"}}]
    handlers = {
        "ok_tool": lambda args: json.dumps({"ok": True, "echo": args.get("x")}),
        "err_tool": lambda args: json.dumps({"ok": False, "error": "boom"}),
    }

    def handle_one(req):
        return _mcp_common.handle_request(
            req,
            server_name="s",
            server_version="1.0",
            instructions="inst",
            tools=tools,
            handlers=handlers,
        )

    # 非 dict（字符串）返回 -32600
    resp, is_notif = _mcp_common.dispatch("bad", handle_one)
    assert not is_notif
    assert resp["error"]["code"] == -32600

    # 空 batch
    resp, _ = _mcp_common.dispatch([], handle_one)
    assert resp["error"]["code"] == -32600

    # 混合 batch（1 条 notification + 2 条 tools/call）
    batch = [
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "ok_tool", "arguments": {"x": 42}}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "err_tool", "arguments": {}}},
    ]
    resp, is_notif = _mcp_common.dispatch(batch, handle_one)
    assert not is_notif
    assert isinstance(resp, list) and len(resp) == 2
    assert resp[0]["result"]["isError"] is False
    assert resp[1]["result"]["isError"] is True


def test_tool_is_error_rules():
    assert _mcp_common._tool_is_error(json.dumps({"ok": False})) is True
    assert _mcp_common._tool_is_error(json.dumps({"error": "x"})) is True
    assert _mcp_common._tool_is_error(json.dumps({"ok": True, "error": None})) is False
    assert _mcp_common._tool_is_error("not json") is False


def test_run_cli_uses_devnull_and_kills_tree_on_timeout(tmp_path):
    # 1. 无 input_text 时 stdin 接 DEVNULL，不会卡在读管道上
    res = _mcp_common.run_cli(
        [sys.executable, "-c", "import sys; data = sys.stdin.read(); print('GOT:' + repr(data))"],
        cwd=str(tmp_path),
        timeout=10,
    )
    assert res.returncode == 0
    assert not res.timed_out
    assert "GOT:''" in res.stdout

    # 2. 超时必须杀掉整棵进程组/进程树并快速返回
    t0 = time.monotonic()
    res_to = _mcp_common.run_cli(
        [sys.executable, "-c", "import time; time.sleep(30)"],
        cwd=str(tmp_path),
        timeout=1,
    )
    elapsed = time.monotonic() - t0
    assert res_to.timed_out is True
    assert elapsed < 10.0


# ----------------------------------------------------------------------
# mcp/codex_bridge.py & mcp/agy_bridge.py
# ----------------------------------------------------------------------


def test_codex_strip_banner_and_non_false_positive_errors(monkeypatch, tmp_path):
    raw_with_banner = (
        "OpenAI Codex v0.1\n"
        "workdir: /tmp\n"
        "--------\n"
        "assistant\n"
        "--------\n"
        "正常回答\n"
    )
    assert codex_bridge._strip_banner(raw_with_banner) == "正常回答"

    # 没有横幅时原样保留正文（包括正文里的 Markdown 分隔线）
    raw_no_banner = "直接输出的第一行\n--------\n第二行\n"
    assert codex_bridge._strip_banner(raw_no_banner) == "直接输出的第一行\n--------\n第二行"

    # exit=0 且正文中提到 usage limit 不应被误判为失败
    monkeypatch.setattr(codex_bridge, "_codex_bin", lambda: "/usr/bin/codex")
    monkeypatch.setattr(
        _mcp_common,
        "run_cli",
        lambda *a, **kw: _mcp_common.CliResult(0, "这段代码需要检查 usage limit 上限", "", False, 0.2),
    )
    out = json.loads(codex_bridge.tool_ask_codex({"brief": "review", "workdir": str(tmp_path)}))
    assert out["ok"] is True
    assert "usage limit" in out["reply"]

    # 未开 env 默认拒绝 bypass_sandbox
    monkeypatch.delenv("CODEX_BRIDGE_ALLOW_BYPASS", raising=False)
    blocked = json.loads(
        codex_bridge.tool_ask_codex({"brief": "review", "workdir": str(tmp_path), "bypass_sandbox": True})
    )
    assert blocked["ok"] is False
    assert "CODEX_BRIDGE_ALLOW_BYPASS" in blocked["error"]


def test_agy_parse_result_multiline_status_and_skip_permissions(monkeypatch, tmp_path):
    single = '{"status":"DONE","response":"ok"}'
    assert agy_bridge._parse_result(single)["response"] == "ok"

    multiline = (
        "Some CLI preamble line\n"
        "{\n"
        '  "status": "DONE",\n'
        '  "response": "multi-line",\n'
        '  "usage": {"total": 10}\n'
        "}\n"
    )
    parsed = agy_bridge._parse_result(multiline)
    assert parsed["status"] == "DONE"
    assert parsed["response"] == "multi-line"

    # 结构化 status=ERROR 即使 exit=0 也必须判 ok=False
    monkeypatch.setattr(agy_bridge, "_agy_bin", lambda: "/usr/bin/agy")
    monkeypatch.setattr(
        _mcp_common,
        "run_cli",
        lambda *a, **kw: _mcp_common.CliResult(
            0, '{"status":"ERROR","error":"quota exceeded"}', "", False, 0.3
        ),
    )
    err_out = json.loads(agy_bridge.tool_ask_agy({"brief": "fix", "workdir": str(tmp_path)}))
    assert err_out["ok"] is False
    assert err_out.get("error")

    # 未开 env 默认拒绝 skip_permissions
    monkeypatch.delenv("AGY_BRIDGE_ALLOW_SKIP_PERMISSIONS", raising=False)
    blocked = json.loads(
        agy_bridge.tool_ask_agy({"brief": "fix", "workdir": str(tmp_path), "skip_permissions": True})
    )
    assert blocked["ok"] is False
    assert "AGY_BRIDGE_ALLOW_SKIP_PERMISSIONS" in blocked["error"]


# ----------------------------------------------------------------------
# mcp/comind_mcp.py
# ----------------------------------------------------------------------


def test_comind_mcp_opener_bypasses_proxy_for_loopback(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9999")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9999")
    loopback_opener = comind_mcp._opener_for("http://127.0.0.1:8789")
    non_loopback_opener = comind_mcp._opener_for("http://example.com:8789")

    loopback_proxies = [
        h for h in loopback_opener.handlers if isinstance(h, urllib.request.ProxyHandler) and h.proxies
    ]
    non_loopback_proxies = [
        h for h in non_loopback_opener.handlers if isinstance(h, urllib.request.ProxyHandler) and h.proxies
    ]
    assert loopback_proxies == []
    assert len(non_loopback_proxies) > 0


def test_comind_mcp_http_security_gates():
    srv = comind_mcp._build_http_server("127.0.0.1", 0, token="secret-tok", cors_origins=())
    port = srv.server_port
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        def req(method: str, path: str, body: bytes | None = None, headers: dict | None = None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request(method, path, body=body, headers=headers or {})
                resp = conn.getresponse()
                data = resp.read()
                return resp.status, data
            finally:
                conn.close()

        # 1. 错误 Origin 被 403 拒绝（即使带了错 token / 无 token）
        st, _ = req(
            "POST",
            "/mcp",
            b'{"jsonrpc":"2.0","id":1,"method":"ping"}',
            headers={"Origin": "https://evil.example", "Content-Type": "application/json"},
        )
        assert st == 403

        # 2. 无 token GET/DELETE/POST 返回 401
        for method in ("GET", "DELETE", "POST"):
            st, _ = req(method, "/mcp", b"" if method != "POST" else b"{}")
            assert st == 401, f"{method} without token should be 401"

        # 3. 正确 Bearer token：GET->405, DELETE->200, POST ping->200
        auth = {"Authorization": "Bearer secret-tok"}
        st, _ = req("GET", "/mcp", headers=auth)
        assert st == 405
        st, _ = req("DELETE", "/mcp", headers=auth)
        assert st == 200
        payload = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "ping"}).encode()
        st, raw = req(
            "POST",
            "/mcp",
            body=payload,
            headers={**auth, "Content-Type": "application/json"},
        )
        assert st == 200
        assert json.loads(raw.decode("utf-8")) == {"jsonrpc": "2.0", "id": 7, "result": {}}

        # 4. 超大 Content-Length 返回 413
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.putrequest("POST", "/mcp")
            conn.putheader("Authorization", "Bearer secret-tok")
            conn.putheader("Content-Type", "application/json")
            conn.putheader("Content-Length", str(comind_mcp.MAX_BODY_BYTES + 1))
            conn.endheaders()
            resp = conn.getresponse()
            resp.read()
            assert resp.status == 413
        finally:
            conn.close()
    finally:
        srv.shutdown()
        srv.server_close()


# ----------------------------------------------------------------------
# scripts/install_pi_resources.py
# ----------------------------------------------------------------------


def test_install_pi_resources_preserves_fields_repairs_stale_and_backs_up_corrupt(tmp_path):
    app_dir = ROOT
    pi_dir = tmp_path / ".pi" / "agent"
    pi_dir.mkdir(parents=True)

    # 1. 损坏的 mcp.json：必须备份为 mcp.json.bak 并拒绝覆盖写入
    mcp_json = pi_dir / "mcp.json"
    mcp_json.write_text("{broken json", encoding="utf-8")
    res1 = install_pi_resources.install_resources(app_dir, pi_dir, sys.executable)
    assert res1["ok"] is True
    assert res1["mcp"] == []
    assert any("backed up" in w for w in res1["warnings"])
    assert (pi_dir / "mcp.json.bak").read_text(encoding="utf-8") == "{broken json"
    assert mcp_json.read_text(encoding="utf-8") == "{broken json"

    # 2. 合法 mcp.json：保留用户 custom 字段，修复旧路径上的 codex/agy
    mcp_json.write_text(
        json.dumps(
            {
                "mcpServers": {
                    "user_custom": {"command": "node", "args": ["custom.js"]},
                    "codex": {"command": "python", "args": ["/old/stale/codex_bridge.py"]},
                }
            }
        ),
        encoding="utf-8",
    )
    res2 = install_pi_resources.install_resources(app_dir, pi_dir, sys.executable)
    assert res2["ok"] is True
    assert "socratic-tutor" in res2["skills"]
    assert (pi_dir / "skills" / "socratic-tutor" / "SKILL.md").is_file()
    cfg = json.loads(mcp_json.read_text(encoding="utf-8"))
    assert cfg["mcpServers"]["user_custom"] == {"command": "node", "args": ["custom.js"]}
    assert cfg["mcpServers"]["codex"]["args"] == [str(app_dir / "mcp" / "codex_bridge.py")]
    assert cfg["mcpServers"]["agy"]["args"] == [str(app_dir / "mcp" / "agy_bridge.py")]


# ----------------------------------------------------------------------
# chat_service.py Step A2 (.prompt.md 临时文件生命周期)
# ----------------------------------------------------------------------


def test_chat_session_writes_and_cleans_prompt_file(monkeypatch, tmp_path):
    fake_prompt = tmp_path / "sys_prompt.md"
    fake_prompt.write_text("LONG SYSTEM PROMPT", encoding="utf-8")
    monkeypatch.setattr(chat_service, "SESSION_DIR", tmp_path)
    monkeypatch.setattr(chat_service, "PROJECT_CWD", str(tmp_path))
    monkeypatch.setattr(chat_service, "PROMPT_PATH", fake_prompt)

    captured_cmds = []

    class DummyProc:
        def __init__(self):
            self.pid = 99999
            self.stdin = io.StringIO()
            self.stdout = io.StringIO("")
            self.stderr = io.StringIO("")

        def poll(self):
            return None

        def terminate(self):
            return None

        def kill(self):
            return None

        def wait(self, timeout=None):
            return 0

    def fake_popen(cmd, **kwargs):
        captured_cmds.append(cmd)
        return DummyProc()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)

    sess = chat_service.ChatSession("demo.smm.json")
    sess.spawn()
    assert len(captured_cmds) == 1
    cmd = captured_cmds[0]
    if isinstance(cmd, str):
        assert ".prompt.md" in cmd
    else:
        idx = cmd.index("--append-system-prompt")
        prompt_arg = Path(cmd[idx + 1])
        assert prompt_arg.name.endswith(".prompt.md")
        assert "LONG SYSTEM PROMPT" in prompt_arg.read_text(encoding="utf-8")

    prompt_file = sess._prompt_file
    assert prompt_file is not None and prompt_file.is_file()
    sess.kill()
    assert not prompt_file.exists()
