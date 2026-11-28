"""交接包（brief）/ 回执（receipt）/ 调用链防护的回归测试。

背景：d7e780da 把「助理互调」落地成协议层硬约束——结构化交接包、强制回执、
按 trace 的调用链防护。这些是**协议**而不是 prompt 约定，必须由测试守住，
否则下次改 run_task 很容易把它们悄悄改回去（例如把兜底 status 写成 ok、
或把 hops 改成永远递增不到上限的死代码）。
"""
import time

import pytest
from fastapi import HTTPException

import backend
import chat_service


# ─── 交接包渲染 ──────────────────────────────────────────────────────────────
def test_format_brief_has_all_five_sections():
    msg = chat_service.format_brief({
        "goal": "修死锁", "tried": "查了锁", "blocker": "A等B",
        "evidence": "chat_service.py:1538", "ask": "给方案",
    })
    for label in ("【目标】", "【已试过】", "【卡在哪】", "【证据】", "【要你做什么】"):
        assert label in msg
    # 交接约定必须随包下发，否则目标助理不知道要回回执
    assert "JSON 回执" in msg


def test_format_brief_tolerates_missing_optional_fields():
    msg = chat_service.format_brief({"goal": "g", "ask": "a"})
    assert "（未提供）" in msg


def test_brief_chars_counts_all_fields():
    n = chat_service.brief_chars({"goal": "a" * 10, "ask": "b" * 5, "tried": "c" * 3})
    assert n == 18


# ─── 回执提取 ────────────────────────────────────────────────────────────────
def test_extract_receipt_from_json_fence():
    reply = (
        "好的，我改了两个文件。\n"
        '```json\n{"status":"ok","summary":"已修复","changes":["a.py"],'
        '"evidence":["L1"],"open_questions":[]}\n```'
    )
    receipt, clean = chat_service.extract_receipt(reply)
    assert receipt["status"] == "ok"
    assert receipt["changes"] == ["a.py"]
    assert clean == "好的，我改了两个文件。"


def test_extract_receipt_from_jsonc_fence():
    """```jsonc 不能被当成未知语言标签漏过（AG 的 review 抓到的坑）。"""
    reply = 'done\n```jsonc\n{"status":"partial","summary":"半成品"}\n```'
    receipt, _ = chat_service.extract_receipt(reply)
    assert receipt is not None and receipt["status"] == "partial"


def test_extract_receipt_from_bare_json_at_tail():
    reply = '结论在这\n{"status":"ok","summary":"完了"}'
    receipt, clean = chat_service.extract_receipt(reply)
    assert receipt["status"] == "ok"
    assert clean == "结论在这"


def test_extract_receipt_ignores_example_json_in_body():
    """正文中间的示例 JSON 不能被误吃成回执（后面还有大段正文）。"""
    reply = (
        '接口返回长这样：\n```json\n{"status":"ok","summary":"示例"}\n```\n'
        + "接着我继续解释这个接口的三种用法，" * 20
    )
    receipt, clean = chat_service.extract_receipt(reply)
    assert receipt is None
    assert clean == reply.strip()


def test_extract_receipt_requires_summary():
    """只有 status 的接口返回不算回执。"""
    receipt, _ = chat_service.extract_receipt('```json\n{"status":"ok"}\n```')
    assert receipt is None


def test_extract_receipt_unknown_status_downgraded_to_partial():
    """未知状态不能猜成 ok，否则等于替模型声称成功。"""
    reply = '```json\n{"status":"healthy","summary":"看着还行"}\n```'
    receipt, _ = chat_service.extract_receipt(reply)
    assert receipt["status"] == "partial"


def test_extract_receipt_returns_none_when_missing():
    receipt, clean = chat_service.extract_receipt("就说了一句话，没有回执")
    assert receipt is None
    assert clean == "就说了一句话，没有回执"


# ─── 调用链上下文 ────────────────────────────────────────────────────────────
def test_child_ctx_inherits_trace_and_grows_stack():
    root = chat_service.new_call_ctx(300)
    root["stack"] = ["m::b1"]
    child = chat_service.child_call_ctx(root, "m::b2", 100)
    assert child["trace_id"] == root["trace_id"]
    assert child["stack"] == ["m::b1", "m::b2"]
    assert child["depth"] == 1
    assert child["deadline_ts"] <= root["deadline_ts"]
    chat_service.forget_trace(root["trace_id"])


def test_hops_accumulate_across_siblings():
    """同层扇出 A→B、A→C 必须累计 hops。

    曾经的实现每次从 parent 复制 hops+1，而 parent 恒为 A（hops=0），
    于是所有子任务 hops 都是 1，MAX_CALL_HOPS 永远触发不了。
    """
    root = chat_service.new_call_ctx(300)
    root["stack"] = ["m::A"]
    c1 = chat_service.child_call_ctx(root, "m::B", 100)
    c2 = chat_service.child_call_ctx(root, "m::C", 100)
    assert c1["hops"] == 1
    assert c2["hops"] == 2, "同层第二次委派必须累加，否则扇出刷屏拦不住"
    c3 = chat_service.child_call_ctx(c2, "m::D", 100)
    assert c3["hops"] == 3
    chat_service.forget_trace(root["trace_id"])


# ─── run_task 的调用链防护 ───────────────────────────────────────────────────
@pytest.fixture
def guard_manager():
    """只测防护分支，不真的 spawn pi —— 用 __new__ 跳过 __init__。"""
    m = chat_service.ChatSessionManager.__new__(chat_service.ChatSessionManager)
    m._task_locks = {}
    m._call_ctxs = {}
    return m


def _ctx(stack=(), depth=1, hops=1, remain=100.0, tid="t1"):
    return {
        "trace_id": tid,
        "stack": list(stack),
        "depth": depth,
        "hops": hops,
        "deadline_ts": time.time() + remain,
    }


def test_guard_cycle(guard_manager):
    r = guard_manager.run_task("m", "b1", "hi", call_ctx=_ctx(stack=["m::b1"]))
    assert r["code"] == "cycle_detected"
    assert "stack" in r


def test_guard_depth(guard_manager):
    r = guard_manager.run_task("m", "b1", "hi",
                               call_ctx=_ctx(stack=["x"], depth=chat_service.MAX_CALL_DEPTH))
    assert r["code"] == "depth_exceeded"


def test_guard_hops(guard_manager):
    r = guard_manager.run_task("m", "b1", "hi",
                               call_ctx=_ctx(stack=["x"], hops=chat_service.MAX_CALL_HOPS))
    assert r["code"] == "hops_exceeded"


def test_guard_deadline(guard_manager):
    r = guard_manager.run_task("m", "b1", "hi", call_ctx=_ctx(stack=["x"], remain=5))
    assert r["code"] == "deadline_exceeded"
    assert r["remain_sec"] < chat_service.MIN_CHILD_TIMEOUT


# ─── 端点：交接包校验 ────────────────────────────────────────────────────────
def test_api_rejects_brief_without_ask():
    with pytest.raises(HTTPException) as e:
        backend.api_agent_task(backend.AgentTaskBody(
            map_key="test.smm.json", brief={"goal": "g"}))
    assert e.value.status_code == 400
    assert "goal" in e.value.detail and "ask" in e.value.detail


def test_api_rejects_oversized_brief():
    with pytest.raises(HTTPException) as e:
        backend.api_agent_task(backend.AgentTaskBody(
            map_key="test.smm.json",
            brief={"goal": "g" * 3000, "ask": "a" * 3500}))
    assert e.value.status_code == 400
    assert str(chat_service.BRIEF_MAX_CHARS) in e.value.detail


def test_api_rejects_empty_payload():
    with pytest.raises(HTTPException) as e:
        backend.api_agent_task(backend.AgentTaskBody(map_key="test.smm.json"))
    assert e.value.status_code == 400


def test_agent_task_body_ignores_injected_call_ctx():
    """入参不能自带 call_ctx：否则传个空的 stack 就绕过环检测。"""
    body = backend.AgentTaskBody.model_validate({
        "map_key": "x.smm.json",
        "message": "hi",
        "call_ctx": {"stack": [], "depth": 0, "deadline_ts": 9e9},
    })
    assert not hasattr(body, "call_ctx")


# ─── 节点文本转义（<15s 被富文本吃掉的真实事故）──────────────────────────────
def test_plain_text_is_escaped_inside_html_wrapper():
    n = chat_service._new_node("剩余<15s 拒派")
    assert n["data"]["text"] == "<p>剩余&lt;15s 拒派</p>"


def test_existing_html_is_not_double_escaped():
    n = chat_service._new_node("<b>粗体</b>")
    assert n["data"]["text"] == "<p><b>粗体</b></p>"


def test_already_escaped_text_is_left_alone():
    n = chat_service._new_node("剩余&lt;15s")
    assert n["data"]["text"] == "<p>剩余&lt;15s</p>"


def test_ampersand_escaped_for_plain_text():
    n = chat_service._new_node("A & B")
    assert n["data"]["text"] == "<p>A &amp; B</p>"
