"""Batch 4 测试：跨图只读 API、助理 handle/history/usage、轻量diff投影、缓存失效与系统提示词。"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import backend
import chat_service


def _sample_smm_doc(root_uid="r1", root_text="<p>根节点</p>", children=None, extra_md=None):
    md = {
        "root": {
            "data": {"uid": root_uid, "text": root_text, "richText": True},
            "children": children or [],
        },
        "theme": {"template": "default"},
    }
    if extra_md:
        md.update(extra_md)
    return {"_comind_ver": 1, "mindMapData": md}


# ----------------------------------------------------------------------
# 1. 跨图只读 API (/api/maps, /api/mindmap/peek, /peek_subtree, /search)
# ----------------------------------------------------------------------


def test_cross_map_readonly_apis_and_search(env, tmp_path):
    ws = tmp_path
    doc_a = _sample_smm_doc(
        "ra",
        "<p>项目A</p>",
        children=[
            {
                "data": {"uid": "b1", "text": "<p>接口设计</p>", "note": "<p>详细备注ABC</p>"},
                "children": [{"data": {"uid": "b1-1", "text": "<p>认证Token方案</p>"}, "children": []}],
            }
        ],
    )
    doc_b = _sample_smm_doc(
        "rb",
        "<p>项目B</p>",
        children=[{"data": {"uid": "c1", "text": "<p>认证网关</p>"}, "children": []}],
    )
    (ws / "alpha.smm.json").write_text(json.dumps(doc_a, ensure_ascii=False), encoding="utf-8")
    (ws / "beta.smm.json").write_text(json.dumps(doc_b, ensure_ascii=False), encoding="utf-8")

    # /api/maps
    r_maps = env.get("/api/maps")
    assert r_maps.status_code == 200
    maps = {m["map_key"]: m["nodes"] for m in r_maps.json()["maps"]}
    assert maps["alpha.smm.json"] == 3
    assert maps["beta.smm.json"] == 2

    # /api/mindmap/peek
    r_peek = env.get("/api/mindmap/peek", params={"key": "alpha.smm.json"})
    assert r_peek.status_code == 200
    body_peek = r_peek.json()
    assert body_peek["readonly"] is True
    assert "项目A" in body_peek["tree"]

    # /api/mindmap/peek_subtree
    r_sub = env.get("/api/mindmap/peek_subtree", params={"key": "alpha.smm.json", "uid": "b1"})
    assert r_sub.status_code == 200
    body_sub = r_sub.json()
    assert body_sub["readonly"] is True
    assert "详细备注ABC" in json.dumps(body_sub, ensure_ascii=False)

    # /api/mindmap/search 跨全图 & 限定单图
    r_all = env.get("/api/mindmap/search", params={"q": "认证"})
    assert r_all.status_code == 200
    hits_all = r_all.json()["hits"]
    assert {h["uid"] for h in hits_all} == {"b1-1", "c1"}

    r_one = env.get("/api/mindmap/search", params={"q": "认证", "key": "alpha.smm.json"})
    assert r_one.status_code == 200
    hits_one = r_one.json()["hits"]
    assert [h["uid"] for h in hits_one] == ["b1-1"]


# ----------------------------------------------------------------------
# 2. agent_handle / resolve / history
# ----------------------------------------------------------------------


def test_agent_handle_resolve_and_history(env, tmp_path):
    assert chat_service.agent_handle("demo.smm.json", "") == "root"
    h1 = chat_service.agent_handle("demo.smm.json", "node-123")
    h2 = chat_service.agent_handle("demo.smm.json", "node-123")
    assert h1 == h2
    assert re.fullmatch(r"[0-9a-z]{5}", h1)

    # 准备地图与一个真实写入过的会话记录
    ws = tmp_path
    (ws / "demo.smm.json").write_text(
        json.dumps(_sample_smm_doc("r", "<p>Root</p>", [{"data": {"uid": "node-123", "text": "<p>B</p>"}, "children": []}])),
        encoding="utf-8",
    )
    sess_file = tmp_path / "sessions" / "demo__b_node-123.jsonl"
    sess_file.write_text(
        json.dumps({"message": {"role": "user", "content": "请检查接口"}}) + "\n"
        + json.dumps({"message": {"role": "assistant", "content": [{"type": "text", "text": "已完成检查"}]}}) + "\n",
        encoding="utf-8",
    )
    mgr = backend.chat_manager
    mgr._mapping[chat_service.session_key("demo.smm.json", "node-123")] = str(sess_file)
    mgr._mapping[chat_service.session_key("demo.smm.json", "")] = str(tmp_path / "sessions" / "root_empty.jsonl")

    # resolve root 与 branch handle
    r_root = env.get("/api/agent/resolve", params={"map_key": "demo.smm.json", "handle": "@root"})
    assert r_root.status_code == 200
    assert r_root.json()["handle"] == "root"

    r_branch = env.get("/api/agent/resolve", params={"map_key": "demo.smm.json", "handle": h1})
    assert r_branch.status_code == 200
    rb = r_branch.json()
    assert rb["branch_uid"] == "node-123"
    assert rb["node_path"] == "Root"
    assert rb["label"] == "B"

    # 未知 handle 返回 404
    r_404 = env.get("/api/agent/resolve", params={"map_key": "demo.smm.json", "handle": "zzzzz"})
    assert r_404.status_code == 404

    # /api/agent/history
    r_hist = env.get("/api/agent/history", params={"map_key": "demo.smm.json", "handle": h1})
    assert r_hist.status_code == 200
    hb = r_hist.json()
    assert hb["total_messages"] == 2
    assert hb["messages"][0]["text"] == "请检查接口"
    assert hb["messages"][1]["text"] == "已完成检查"


# ----------------------------------------------------------------------
# 3. usage_from_session_file & /stats & /stats_map
# ----------------------------------------------------------------------


def test_usage_from_session_file_and_stats_endpoints(env, tmp_path):
    sess_path = tmp_path / "sessions" / "stats.jsonl"
    lines = [
        "{bad json line",
        json.dumps({"message": {"role": "user", "content": "hi"}}),
        json.dumps({
            "message": {
                "role": "assistant",
                "usage": {"input": 100, "output": 20, "cacheRead": 50, "cacheWrite": 10, "totalTokens": 180, "cost": {"total": 0.012}},
            }
        }),
        # compaction 顶层 usage
        json.dumps({
            "type": "compaction",
            "usage": {"input": 400, "output": 30, "cacheRead": 0, "cacheWrite": 0, "totalTokens": 430, "cost": {"total": 0.025}},
        }),
    ]
    sess_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    stats = chat_service.usage_from_session_file(str(sess_path))
    assert stats["tokens"] == {
        "input": 500,
        "output": 50,
        "cacheRead": 50,
        "cacheWrite": 10,
        "total": 610,
    }
    assert abs(stats["cost"] - 0.037) < 1e-9

    mgr = backend.chat_manager
    mgr._mapping[chat_service.session_key("s.smm.json", "")] = str(sess_path)

    r_s = env.get("/api/chat/s.smm.json/stats")
    assert r_s.status_code == 200
    assert r_s.json()["tokens"]["total"] == 610

    r_map = env.get("/api/chat/s.smm.json/stats_map")
    assert r_map.status_code == 200
    assert r_map.json()["tokens"]["total"] == 610
    assert r_map.json()["branches"] == 1


# ----------------------------------------------------------------------
# 4. 轻量 _map_snapshot 投影（不含 imgMap + 兼容旧快照）与 _merge_ai_tree 转义
# ----------------------------------------------------------------------


def test_lightweight_snapshot_projection_and_legacy_fallback():
    mgr = chat_service.ChatSessionManager()
    key = "img_heavy.smm.json"
    big_img = "data:image/png;base64," + ("A" * 50000)
    md = {
        "root": {
            "data": {"uid": "r1", "text": "<p>Root</p>", "richText": True},
            "children": [{"data": {"uid": "c1", "text": "<p>Old</p>", "img": big_img}, "children": []}],
        },
        "imgMap": {"img1": big_img},
    }
    chat_service.sync_map(mgr, key, md)

    # 1. 首轮 diff 建立轻量投影，不应包含 imgMap
    d1 = chat_service.diff_map(mgr, key)
    assert d1["full"] is True
    snap = mgr._map_snapshot[key]
    assert snap.get("_proj") is True
    assert "imgMap" not in snap
    assert set(snap["nodes"].keys()) == {"r1", "c1"}

    # 2. 更新节点后再 diff，准确输出 changed
    md2 = {
        "root": {
            "data": {"uid": "r1", "text": "<p>Root</p>", "richText": True},
            "children": [{"data": {"uid": "c1", "text": "<p>New</p>", "img": big_img}, "children": []}],
        },
        "imgMap": {"img1": big_img},
    }
    chat_service.sync_map(mgr, key, md2)
    d2 = chat_service.diff_map(mgr, key)
    assert d2["full"] is False
    assert d2["changed"] == [{"uid": "c1", "old_text": "Old", "new_text": "New"}]

    # 3. 兼容直接写入的旧版原始树快照
    mgr._map_snapshot[key] = {"root": md["root"]}
    d3 = chat_service.diff_map(mgr, key)
    assert d3["changed"] == [{"uid": "c1", "old_text": "Old", "new_text": "New"}]
    assert mgr._map_snapshot[key].get("_proj") is True


def test_merge_ai_tree_escapes_plain_text_consistently():
    old_by_uid = {
        "r1": {"data": {"uid": "r1", "text": "<p>旧文本</p>", "richText": True}, "children": []}
    }
    submitted = {
        "data": {"uid": "r1", "text": "剩余<15s 拒派"},
        "children": [
            {"data": {"text": "新节点<tag>未闭合 & test"}, "children": []},
            {"data": {"text": "<p>ok</p>"}, "children": []},
        ],
    }
    merged = chat_service._merge_ai_tree(submitted, old_by_uid)
    assert merged["data"]["text"] == "<p>剩余&lt;15s 拒派</p>"
    assert merged["children"][0]["data"]["text"] == "<p>新节点&lt;tag&gt;未闭合 &amp; test</p>"
    assert merged["children"][1]["data"]["text"] == "<p>ok</p>"


# ----------------------------------------------------------------------
# 5. 缓存失效、断链跳过与 HTML 缓存
# ----------------------------------------------------------------------


def test_readable_maps_cache_hit_and_invalidation(env, tmp_path, monkeypatch):
    ws = tmp_path
    f = ws / "cached.smm.json"
    f.write_text(json.dumps(_sample_smm_doc("r1", "<p>1</p>")), encoding="utf-8")
    chat_service._READABLE_MAPS_CACHE.clear()

    calls = {"n": 0}
    orig_disk_root = chat_service.disk_root

    def counted_disk_root(mk):
        calls["n"] += 1
        return orig_disk_root(mk)

    monkeypatch.setattr(chat_service, "disk_root", counted_disk_root)

    res1 = {m["map_key"]: m["nodes"] for m in chat_service.list_readable_maps()}
    assert res1["cached.smm.json"] == 1
    first_calls = calls["n"]
    assert first_calls >= 1

    # 未修改文件 -> 命中缓存，不再调用 disk_root
    res2 = {m["map_key"]: m["nodes"] for m in chat_service.list_readable_maps()}
    assert res2["cached.smm.json"] == 1
    assert calls["n"] == first_calls

    # 修改文件内容并推进 mtime_ns -> 缓存自动失效（只重读 cached.smm.json）
    doc2 = _sample_smm_doc("r1", "<p>1</p>", children=[{"data": {"uid": "c2", "text": "<p>2</p>"}, "children": []}])
    f.write_text(json.dumps(doc2), encoding="utf-8")
    st = f.stat()
    os.utime(f, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))

    res3 = {m["map_key"]: m["nodes"] for m in chat_service.list_readable_maps()}
    assert res3["cached.smm.json"] == 2
    assert calls["n"] == first_calls + 1


def test_list_workspace_files_skips_broken_symlinks_and_uses_utc_mtime(env, tmp_path):
    ws = tmp_path
    (ws / "valid.smm.json").write_text(json.dumps(_sample_smm_doc()), encoding="utf-8")
    broken_rel = ws / "broken_rel.smm.json"
    os.symlink("nonexistent/target.smm.json", broken_rel)

    items = backend.list_workspace_files()
    names = [x["name"] for x in items]
    assert "valid.smm.json" in names
    assert "broken_rel.smm.json" not in names
    valid = next(x for x in items if x["name"] == "valid.smm.json")
    assert valid["mtime"].endswith("+00:00") or valid["mtime"].endswith("Z")


def test_index_html_cache_strips_inline_scripts_only(tmp_path):
    html_file = tmp_path / "index.html"
    html_file.write_text(
        '<html><head><script>alert(1)</script><script src="/app.js"></script></head><body>ok</body></html>',
        encoding="utf-8",
    )
    backend._INDEX_HTML_CACHE.clear()

    s1 = backend._load_stripped_index_html(str(html_file))
    assert "alert(1)" not in s1
    assert '<script src="/app.js"></script>' in s1
    assert str(html_file) in backend._INDEX_HTML_CACHE

    # mtime 未变直接命中缓存对象
    s2 = backend._load_stripped_index_html(str(html_file))
    assert s2 is s1

    # mtime 更新则刷新缓存
    html_file.write_text(
        '<html><head><script>alert(2)</script><script src="/v2.js"></script></head><body>ok</body></html>',
        encoding="utf-8",
    )
    st = html_file.stat()
    os.utime(html_file, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    s3 = backend._load_stripped_index_html(str(html_file))
    assert '<script src="/v2.js"></script>' in s3


# ----------------------------------------------------------------------
# 6. system-prompt.md 瘦身与准确性校验
# ----------------------------------------------------------------------


def test_system_prompt_slimmed_and_cleaned():
    prompt_path = Path(__file__).resolve().parent.parent / "pi-ext" / "system-prompt.md"
    raw = prompt_path.read_bytes()
    text = raw.decode("utf-8")
    assert len(raw) < 13000
    assert "search_nodes" not in text
    assert "gpt-6.x" not in text
    assert "/tmp/cpu.png" not in text
    for needle in ("get_mindmap_diff", "NODE_ASSIST", "QUOTE", "open_collab", "ask_agent", "ask_codex", "ask_agy"):
        assert needle in text
