"""回归测试：/api/save 版本号只在 mindMapData 真修改时递增（2026-08-05）。"""
import json

import backend
import chat_service
from conftest import MAP_KEY


def _doc():
    fpath = f"{chat_service.PROJECT_CWD}/{MAP_KEY}"
    return json.loads(open(fpath, encoding="utf-8").read())


def test_save_view_only_does_not_bump_version(env):
    doc = _doc()
    body_a = json.loads(json.dumps(doc))
    body_a["mindMapData"]["view"] = {"x": 100}
    body_a["mindMapData"]["root"]["data"]["isActive"] = True
    body_a["mindMapData"]["root"]["data"]["expand"] = False
    body_a["mindMapData"]["root"]["smmVersion"] = "0.10.0"
    r = env.post(f"/api/save?name={MAP_KEY}&version=0", json=body_a)
    assert r.json()["status"] == "ok"
    assert r.json()["version"] == 0, f"view/UI状态变化不应递增版本: {r.json()}"
    body_b = json.loads(json.dumps(doc))
    body_b["mindMapData"]["view"] = {"x": 200}
    body_b["mindMapData"]["root"]["data"]["isActive"] = False
    r2 = env.post(f"/api/save?name={MAP_KEY}&version=0", json=body_b)
    assert r2.json()["status"] == "ok"
    assert r2.json()["version"] == 0, f"另一设备 view 保存也不该触发冲突/递增: {r2.json()}"


def test_save_null_body_rejected_and_preserves_file(env):
    r_null = env.post(
        f"/api/save?name={MAP_KEY}&version=0",
        content=b"null",
        headers={"Content-Type": "application/json"},
    )
    assert r_null.status_code in (400, 422)
    r_empty = env.post(f"/api/save?name={MAP_KEY}&version=0")
    assert r_empty.status_code in (400, 422)
    on_disk = _doc()
    assert isinstance(on_disk, dict) and "mindMapData" in on_disk


def test_save_real_edit_bumps_version_and_conflicts(env):
    doc = _doc()
    edited = json.loads(json.dumps(doc))
    edited["mindMapData"]["root"]["children"].append(
        {"data": {"text": "<p>新节点</p>", "uid": "new-1", "richText": True},
         "children": []}
    )
    r = env.post(f"/api/save?name={MAP_KEY}&version=0", json=edited)
    assert r.json()["status"] == "ok"
    assert r.json()["version"] == 1, f"真修改应递增版本: {r.json()}"
    old_edit = json.loads(json.dumps(doc))
    old_edit["mindMapData"]["root"]["children"].append(
        {"data": {"text": "<p>B的修改</p>", "uid": "old-edit", "richText": True},
         "children": []}
    )
    r2 = env.post(f"/api/save?name={MAP_KEY}&version=0", json=old_edit)
    assert r2.json()["status"] == "conflict", f"陈旧画布真修改应被拒绝: {r2.json()}"
    assert r2.json()["version"] == 1


def test_save_echo_content_does_not_bump(env):
    doc = _doc()
    r = env.post(f"/api/save?name={MAP_KEY}&version=0", json=doc)
    assert r.json()["status"] == "ok"
    assert r.json()["version"] == 0, "内容与磁盘相同（回声）不应递增版本"


def test_save_config_only_does_not_bump(env):
    doc = _doc()
    cfg = {**doc, "mindMapConfig": {"theme": {"template": "dark"}}}
    r = env.post(f"/api/save?name={MAP_KEY}&version=0", json=cfg)
    assert r.json()["status"] == "ok"
    assert r.json()["version"] == 0, "config 变化不应递增版本（不影响内容版本）"
