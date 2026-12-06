"""Batch 1 regression tests: /editor XSS & path traversal, CSRF, map_key validation, port 8789, tools & collab."""
import importlib
import io
import json
import subprocess
from pathlib import Path

import pytest
from fastapi import HTTPException

import backend
import chat_service
from conftest import MAP_KEY


def test_editor_rejects_xss_and_path_traversal(env):
    r_xss = env.get("/editor", params={"name": "</script><script>alert(1)</script>"})
    assert r_xss.status_code == 400

    r_trav = env.get("/editor", params={"name": "../../etc/passwd"})
    assert r_trav.status_code == 400

    r_abs = env.get("/editor", params={"name": "/etc/passwd"})
    assert r_abs.status_code == 400


def test_editor_empty_name_redirects_to_index(env):
    r = env.get("/editor", params={"name": ""}, follow_redirects=False)
    assert r.status_code == 302
    assert r.headers["location"] == "/"


def test_editor_valid_name_renders_safe_ver(env):
    r = env.get("/editor", params={"name": MAP_KEY})
    assert r.status_code == 200
    assert "window.__comindMapVer = 0;" in r.text
    assert 'window.currentFileName = "test.smm.json";' in r.text


def test_ensure_map_ver_utf8_and_malformed_coercion(env, tmp_path):
    cn_key = "中文脑图.smm.json"
    (tmp_path / cn_key).write_text(
        json.dumps({"mindMapData": {"root": {"data": {"text": "你好"}, "children": []}}, "_comind_ver": 7}, ensure_ascii=False),
        encoding="utf-8",
    )
    assert backend._ensure_map_ver(cn_key) == 7
    backend.chat_manager._map_ver.clear()
    assert chat_service._ensure_map_ver_cs(backend.chat_manager, cn_key) == 7

    bad_key = "badver.smm.json"
    (tmp_path / bad_key).write_text(
        json.dumps({"mindMapData": {"root": {"data": {"text": "x"}, "children": []}}, "_comind_ver": "bad; alert(1)"}, ensure_ascii=False),
        encoding="utf-8",
    )
    assert backend._ensure_map_ver(bad_key) == 0
    backend.chat_manager._map_ver.clear()
    assert chat_service._ensure_map_ver_cs(backend.chat_manager, bad_key) == 0

    bool_key = "boolver.smm.json"
    (tmp_path / bool_key).write_text(
        json.dumps({"mindMapData": {"root": {"data": {"text": "x"}, "children": []}}, "_comind_ver": True}, ensure_ascii=False),
        encoding="utf-8",
    )
    assert backend._ensure_map_ver(bool_key) == 0


def test_csrf_origin_guard(env):
    r_cross_site = env.post(
        f"/api/delete?name={MAP_KEY}",
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert r_cross_site.status_code == 403

    r_evil_origin = env.post(
        f"/api/delete?name={MAP_KEY}",
        headers={"Host": "testserver", "Origin": "http://evil.example"},
    )
    assert r_evil_origin.status_code == 403

    r_same_origin = env.post(
        f"/api/editing/{MAP_KEY}/unlock",
        headers={"Host": "testserver", "Origin": "http://testserver"},
    )
    assert r_same_origin.status_code == 200

    r_lan_origin = env.post(
        f"/api/editing/{MAP_KEY}/unlock",
        headers={"Host": "10.88.88.88:8789", "Origin": "http://10.88.88.88:8789"},
    )
    assert r_lan_origin.status_code == 200

    r_cli = env.post(f"/api/editing/{MAP_KEY}/unlock")
    assert r_cli.status_code == 200


def test_check_map_key_and_editing_validation(env):
    for bad in ("", "   ", ".", "..", "a/b.smm.json", "a\\b.smm.json", "foo\x00bar.smm.json", "C:foo.smm.json"):
        with pytest.raises(HTTPException) as exc:
            backend._check_map_key(bad)
        assert exc.value.status_code == 400

    r_lock = env.post("/api/editing/C:evil/lock", json={"uid": "u1"})
    assert r_lock.status_code == 400

    r_task_bad_caller = env.post(
        "/api/agent/task",
        json={"map_key": MAP_KEY, "message": "hi", "caller_map_key": "C:evil"},
    )
    assert r_task_bad_caller.status_code == 400

    r_task_bad_timeout = env.post(
        "/api/agent/task",
        json={"map_key": MAP_KEY, "message": "hi", "timeout": -5},
    )
    assert r_task_bad_timeout.status_code == 400


def test_spawn_passes_all_tools_and_default_port_8789(tmp_path, monkeypatch):
    captured = {}

    class _FakeProc:
        def __init__(self, cmd, **kwargs):
            if isinstance(cmd, str):
                cmd = cmd.split()
            captured["cmd"] = cmd
            captured["env"] = kwargs.get("env", {})
            self.stdin = io.StringIO()
            self.stdout = io.StringIO("")
            self.stderr = io.StringIO("")
            self.pid = 99999

        def poll(self):
            return 0

        def kill(self):
            pass

    monkeypatch.delenv("SMM_PORT", raising=False)
    monkeypatch.setattr(chat_service, "PI_LAUNCH", ["pi"])
    monkeypatch.setattr(chat_service, "SESSION_DIR", tmp_path)
    monkeypatch.setattr(subprocess, "Popen", _FakeProc)

    sess = chat_service.ChatSession(MAP_KEY, "", session_file=str(tmp_path / "s.jsonl"))
    sess.spawn()

    assert captured["env"]["SMM_API_BASE"] == "http://127.0.0.1:8789"
    cmd = captured["cmd"]
    tools_idx = cmd.index("--tools")
    tools_list = set(cmd[tools_idx + 1].split(","))
    assert "list_maps" in tools_list
    assert "get_agent_history" in tools_list


def test_comind_mcp_default_port_8789(monkeypatch):
    monkeypatch.delenv("SMM_API_BASE", raising=False)
    monkeypatch.delenv("SMM_PORT", raising=False)
    import mcp.comind_mcp as comind_mcp
    importlib.reload(comind_mcp)
    assert comind_mcp.API_BASE == "http://127.0.0.1:8789"


def test_mindmap_tools_direct_children_logic():
    ts_path = Path(__file__).resolve().parent.parent / "pi-ext" / "mindmap-tools.ts"
    src = ts_path.read_text(encoding="utf-8")
    assert 'process.env.SMM_PORT || "8789"' in src
    assert "127.0.0.1" in src
    assert "if (!uidMatch && ownUid === parentUid)" not in src
