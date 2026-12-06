"""Batch 2 regression tests: concurrency, process lifecycle, rollback, delete/rename cleanup, check_runtime."""
import io
import json
import subprocess
import threading
from pathlib import Path
from queue import Queue

import backend
import chat_service
from conftest import MAP_KEY, find_by_uid


def test_fanout_hops_enforced_and_busy_does_not_leak_trace(monkeypatch):
    mgr = chat_service.ChatSessionManager.__new__(chat_service.ChatSessionManager)
    mgr._task_locks = {}
    mgr._call_ctxs = {}
    chat_service._TRACE_HOPS.clear()

    root = chat_service.new_call_ctx(300)
    root["stack"] = ["m::A"]
    with chat_service._TRACE_LOCK:
        chat_service._TRACE_HOPS[root["trace_id"]] = chat_service.MAX_CALL_HOPS

    # root["hops"] is still 0 (fan-out from A), but live trace counter reached MAX_CALL_HOPS
    r_hops = mgr.run_task("m", "Z", "hi", call_ctx=root)
    assert r_hops["code"] == "hops_exceeded"
    chat_service.forget_trace(root["trace_id"])

    # Self-delegation without call_ctx (web-initiated A -> A) returns cycle_detected, not busy
    r_self = mgr.run_task("m", "b1", "hi", caller_skey="m::b1")
    assert r_self["code"] == "cycle_detected"

    # Busy rejection must not allocate/leak _TRACE_HOPS
    lock = mgr._task_locks.setdefault("m::b1", threading.Lock())
    lock.acquire()
    try:
        r_busy = mgr.run_task("m", "b1", "hi")
        assert r_busy["busy"] is True
        assert chat_service._TRACE_HOPS == {}
    finally:
        lock.release()


def test_abort_does_not_kill_idle_session():
    mgr = chat_service.ChatSessionManager.__new__(chat_service.ChatSessionManager)
    mgr._lock = threading.Lock()
    mgr._mapping = {MAP_KEY: "s1.jsonl"}
    sess = chat_service.ChatSession(MAP_KEY, "", session_file="s1.jsonl")

    class _AliveProc:
        pid = 12345

        def poll(self):
            return None

    sess.proc = _AliveProc()
    sess._alive = True
    sess._in_turn = False
    mgr._sessions = {"s1.jsonl": sess}

    assert mgr.abort(MAP_KEY) is False
    assert sess._abort_requested is False
    assert sess.alive is True


def test_detached_session_skips_on_agent_end():
    called = []
    sess = chat_service.ChatSession(MAP_KEY, "", session_file="s1.jsonl")
    sess.on_agent_end = lambda: called.append(True)
    sess._detached = True
    sess._alive = True

    class _FakeProc:
        def __init__(self):
            self.stdout = io.StringIO('{"type": "agent_end"}\n')
            self.stderr = io.StringIO("")
            self.stdin = io.StringIO()
            self.pid = 99998

        def poll(self):
            return None

        def kill(self):
            pass

        def wait(self, timeout=None):
            return 0

    sess.proc = _FakeProc()
    sess._read_stdout()
    assert called == []


def test_multi_turn_reverse_rollback_and_invalid_idx_preserves_session(env, tmp_path):
    mgr = backend.chat_manager
    # Multi-turn edits on same node a-1: 节点A -> 节点A_v1 -> 节点A_v2
    r1 = env.post("/api/mindmap/apply_ops", json={
        "key": MAP_KEY,
        "ops": [{"action": "update_text", "uid": "a-1", "text": "节点A_v1"}],
    })
    assert r1.status_code == 200
    r2 = env.post("/api/mindmap/apply_ops", json={
        "key": MAP_KEY,
        "ops": [{"action": "update_text", "uid": "a-1", "text": "节点A_v2"}],
    })
    assert r2.status_code == 200

    later_diffs = [
        {
            "uid": "a-1",
            "action": "update_text",
            "before": {"text": "<p>节点A</p>", "note": ""},
            "after": {"text": "<p>节点A_v1</p>", "note": ""},
        },
        {
            "uid": "a-1",
            "action": "update_text",
            "before": {"text": "<p>节点A_v1</p>", "note": ""},
            "after": {"text": "<p>节点A_v2</p>", "note": ""},
        },
    ]
    skipped = chat_service._apply_reverse(mgr, MAP_KEY, later_diffs, "")
    assert skipped == []
    root = chat_service._state_root(mgr._map_state[MAP_KEY])
    assert find_by_uid(root, "a-1")["data"]["text"] == "<p>节点A</p>"

    # Invalid user_msg_idx in rollback must NOT kill an alive session
    sf = tmp_path / "sessions" / "rb.jsonl"
    sf.write_text('{"type": "session", "id": "1"}\n', encoding="utf-8")
    sess = chat_service.ChatSession(MAP_KEY, "", session_file=str(sf))
    killed = []
    sess.kill = lambda: killed.append(True)

    class _AliveProc:
        def poll(self):
            return None

    sess.proc = _AliveProc()
    sess._alive = True
    mgr._mapping[MAP_KEY] = str(sf)
    mgr._sessions[str(sf)] = sess

    res = mgr.rollback(MAP_KEY, "", 999)
    assert res["ok"] is False
    assert killed == []


def test_delete_and_rename_cleanup_state_and_backgrounds(env, tmp_path):
    mgr = backend.chat_manager
    bg_dir = tmp_path / "backgrounds"
    bg_dir.mkdir(parents=True, exist_ok=True)
    (bg_dir / "test.md").write_text("bg content", encoding="utf-8")
    mgr._map_ver[MAP_KEY] = 5

    # Rename migrates _map_ver, _map_state, and background file
    r_ren = env.post(f"/api/rename?old_name={MAP_KEY}&new_name=renamed.smm.json")
    assert r_ren.status_code == 200
    assert MAP_KEY not in mgr._map_ver
    assert mgr._map_ver.get("renamed.smm.json") == 5
    assert MAP_KEY not in mgr._map_state
    assert "renamed.smm.json" in mgr._map_state
    assert not (bg_dir / "test.md").exists()
    assert (bg_dir / "renamed.md").read_text(encoding="utf-8") == "bg content"

    # Delete removes file, _map_ver, _map_state, and background file
    r_del = env.post("/api/delete?name=renamed.smm.json")
    assert r_del.status_code == 200
    assert "renamed.smm.json" not in mgr._map_ver
    assert "renamed.smm.json" not in mgr._map_state
    assert not (bg_dir / "renamed.md").exists()


def test_check_runtime_invokes_full_pi_launch(monkeypatch):
    seen = []

    def fake_run(cmd, **kwargs):
        seen.append(cmd)
        cp = subprocess.CompletedProcess(cmd, 0)
        cp.stdout = "v20.11.0\n" if cmd[1] == "--version" else "1.2.3\n"
        cp.stderr = ""
        return cp

    monkeypatch.setattr(chat_service, "PI_LAUNCH", ["node", "/fake/cli.js"])
    monkeypatch.setattr(chat_service, "PI_NEEDS_SHELL", False)
    monkeypatch.setattr(subprocess, "run", fake_run)

    r = chat_service.check_runtime()
    assert r["ok"] is True
    assert ["node", "/fake/cli.js", "--version"] in seen


def test_critical_event_delivered_when_queue_full():
    q: Queue = Queue(maxsize=2500)
    for i in range(2500):
        q.put_nowait(f'{{"type":"text_delta","i":{i}}}')
    end_ev = '{"type":"agent_end","forced":false}'
    chat_service._put_queue(q, end_ev, critical=True)

    items = []
    while not q.empty():
        items.append(q.get_nowait())
    assert len(items) == 2500
    assert items[-1] == end_ev
