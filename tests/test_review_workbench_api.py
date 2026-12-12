from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from fastapi.testclient import TestClient

from backend import server
from backend.workspace_sync import WorkspaceSyncManager
from backend.workspace_tools import normalize_and_merge_analysis


def _seed_review_analysis(ws_mgr: WorkspaceSyncManager) -> Dict[str, Any]:
    assert ws_mgr.copilot_dir is not None
    data: Dict[str, Any] = {
        "updated_at": "2026-12-12 10:00:00",
        "analysis_stage": "verified",
        "summary": "讨论订单退款优惠券分摊与风控校验逻辑",
        "open_questions": [
            {
                "id": "q1",
                "priority": "high",
                "question": "部分退款时优惠券按什么规则退回？",
                "reason": "代码里 coupon_amount 目前整单扣减",
                "related_files": ["backend/models.py:4"],
                "resolved": False,
                "confidence_stage": "verified",
                "line_start": 4,
                "line_end": 4,
                "edited_by_user": False,
            },
            {
                "id": "q2",
                "priority": "medium",
                "question": "大额退款是否允许跳过风控校验？",
                "reason": "会议中有人提出简化流程",
                "related_files": ["backend/server.py:5"],
                "resolved": False,
                "confidence_stage": "verified",
                "line_start": 5,
                "line_end": 5,
                "edited_by_user": False,
            },
            {
                "id": "q3",
                "priority": "low",
                "question": "退款通知短信文案是否需要支持多语言？",
                "reason": "尚待产品补充确认",
                "related_files": [],
                "resolved": False,
                "confidence_stage": "verified",
                "line_start": None,
                "line_end": None,
                "edited_by_user": False,
            },
        ],
        "code_conflicts": [
            {
                "id": "c1",
                "severity": "error",
                "title": "订单表缺少退款分摊字段",
                "detail": "OrderModel 未包含 refunded_coupon_amount 列",
                "file": "backend/models.py:1",
                "confidence_stage": "verified",
                "line_start": 1,
                "line_end": 1,
                "edited_by_user": False,
            }
        ],
        "confirmed_requirements": [
            {
                "id": "r1",
                "module": "退款服务",
                "owner_type": "unassigned",
                "owner": "待认领",
                "owner_reason": "",
                "content": "新增部分退款接口校验订单状态",
                "related_files": ["backend/server.py:5"],
                "confidence_stage": "fast_unverified",
                "fast_turn_id": "turn-1",
                "line_start": 5,
                "line_end": 5,
                "edited_by_user": False,
            }
        ],
        "rejected_decisions": [
            {
                "id": "d1",
                "proposal": "前端直接修改订单退款金额",
                "reason": "存在篡改金额安全风险",
                "confidence_stage": "verified",
                "edited_by_user": False,
            }
        ],
        "deleted_fingerprints": [],
    }
    (ws_mgr.copilot_dir / "analysis.json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return data


def test_patch_analysis_items_and_prd_sync(
    monkeypatch,
    tmp_data_dir: Path,
    sample_workspace: Path,
) -> None:
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(sample_workspace))
    mgr.update_settings({"my_name": "王工", "my_role": "后端"})
    _seed_review_analysis(mgr)
    monkeypatch.setattr(server, "workspace_mgr", mgr)

    client = TestClient(server.app)

    # 1. Assign requirement to "me" (even if stale owner text sent)
    r_me = client.patch(
        "/api/analysis/items/requirement/r1",
        json={"owner_type": "me", "owner": "待认领"},
    )
    assert r_me.status_code == 200
    req1 = r_me.json()["analysis"]["confirmed_requirements"][0]
    assert req1["owner_type"] == "me"
    assert "王工" in req1["owner"]
    assert req1["edited_by_user"] is True
    assert req1["confidence_stage"] == "verified"
    assert "fast_turn_id" not in req1

    # 2. Reassign to "other" + edit content and related_files
    r_edit = client.patch(
        "/api/analysis/items/requirement/r1",
        json={
            "owner_type": "other",
            "owner": "李四",
            "module": "履约核心",
            "content": "部分退款需幂等校验并落库分摊明细",
            "related_files": ["backend/server.py:6-10"],
        },
    )
    assert r_edit.status_code == 200
    body = r_edit.json()
    req1 = body["analysis"]["confirmed_requirements"][0]
    assert req1["owner_type"] == "other"
    assert req1["owner"] == "李四"
    assert req1["module"] == "履约核心"
    assert req1["line_start"] == 6
    assert req1["line_end"] == 10
    assert "部分退款需幂等校验并落库分摊明细" in body["prd_markdown"]
    assert "李四" in body["prd_markdown"]

    # 3. Edit summary, conflict, rejected
    r_sum = client.patch("/api/analysis/items/summary/main", json={"summary": "审定版会议摘要：优先上线分摊退款"})
    assert r_sum.status_code == 200
    assert "审定版会议摘要：优先上线分摊退款" in r_sum.json()["prd_markdown"]

    r_conf = client.patch(
        "/api/analysis/items/conflict/c1",
        json={"severity": "warning", "title": "需补迁移脚本增加分摊列", "file": "backend/models.py:3"},
    )
    assert r_conf.status_code == 200
    c1 = r_conf.json()["analysis"]["code_conflicts"][0]
    assert c1["severity"] == "warning"
    assert c1["edited_by_user"] is True
    assert c1["line_start"] == 3

    r_rej = client.patch(
        "/api/analysis/items/rejected/d1",
        json={"proposal": "跳过服务端金额校验", "reason": "必须由后端计算退款总额"},
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["analysis"]["rejected_decisions"][0]["edited_by_user"] is True

    # 4. Persistence on disk & error codes
    persisted = mgr.get_analysis()
    assert persisted["summary"] == "审定版会议摘要：优先上线分摊退款"
    assert persisted["confirmed_requirements"][0]["owner"] == "李四"

    assert client.patch("/api/analysis/items/requirement/not-exist", json={"content": "x"}).status_code == 404
    assert client.patch("/api/analysis/items/unknown_cat/r1", json={"content": "x"}).status_code == 400


def test_delete_tombstone_blocks_resurrection_and_clears_on_archive_or_reset(
    monkeypatch,
    tmp_data_dir: Path,
    sample_workspace: Path,
) -> None:
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(sample_workspace))
    _seed_review_analysis(mgr)
    monkeypatch.setattr(server, "workspace_mgr", mgr)

    client = TestClient(server.app)

    # Delete conflict c1
    r_del = client.patch("/api/analysis/items/conflict/c1", json={"deleted": True})
    assert r_del.status_code == 200
    after_del = r_del.json()["analysis"]
    assert after_del["code_conflicts"] == []
    assert len(after_del["deleted_fingerprints"]) == 1

    # AI tries to re-emit the exact same conflict in a later turn -> must NOT resurrect
    incoming_ai = {
        "summary": after_del["summary"],
        "open_questions": [],
        "code_conflicts": [
            {
                "id": "c99",
                "severity": "error",
                "title": "订单表缺少退款分摊字段",
                "detail": "OrderModel 未包含 refunded_coupon_amount 列",
                "file": "backend/models.py:1",
            }
        ],
        "confirmed_requirements": [],
        "rejected_decisions": [],
    }
    merged = normalize_and_merge_analysis(incoming_ai, after_del, 10, stage="verified")
    assert merged["code_conflicts"] == [], "Deleted item tombstone must block AI resurrection"

    # Archiving session must reset deleted_fingerprints back to empty
    mgr.clear_session(action="archive")
    fresh = mgr.get_analysis()
    assert fresh["deleted_fingerprints"] == []

    # Re-seed, delete again, and verify action="delete" (new session) also resets deleted_fingerprints
    _seed_review_analysis(mgr)
    client.patch("/api/analysis/items/conflict/c1", json={"deleted": True})
    assert len(mgr.get_analysis()["deleted_fingerprints"]) == 1
    mgr.clear_session(action="delete")
    assert mgr.get_analysis()["deleted_fingerprints"] == []


def test_convert_question_to_requirement_and_rejected_avoids_prd_duplication(
    monkeypatch,
    tmp_data_dir: Path,
    sample_workspace: Path,
) -> None:
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(sample_workspace))
    mgr.update_settings({"my_name": "张三", "my_role": "后端"})
    _seed_review_analysis(mgr)
    monkeypatch.setattr(server, "workspace_mgr", mgr)

    client = TestClient(server.app)

    # Convert q1 -> confirmed requirement
    r1 = client.post(
        "/api/analysis/questions/q1/convert",
        json={
            "target": "requirement",
            "module": "优惠券模块",
            "owner_type": "me",
            "content": "部分退款按实付金额占比退回优惠券",
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()
    new_req_id = d1["created_id"]
    assert new_req_id.startswith("r")

    # Convert q2 -> rejected decision
    r2 = client.post(
        "/api/analysis/questions/q2/convert",
        json={
            "target": "rejected",
            "proposal": "大额退款跳过风控校验",
            "reason": "风控与财务审计要求必须全量校验",
        },
    )
    assert r2.status_code == 200
    d2 = r2.json()
    new_rej_id = d2["created_id"]
    assert new_rej_id.startswith("d")

    analysis = d2["analysis"]
    q_map = {q["id"]: q for q in analysis["open_questions"]}
    assert q_map["q1"]["resolved"] is True
    assert q_map["q1"]["converted_to"] == new_req_id
    assert q_map["q1"]["edited_by_user"] is True
    assert q_map["q2"]["resolved"] is True
    assert q_map["q2"]["converted_to"] == new_rej_id
    assert q_map["q2"]["edited_by_user"] is True
    assert q_map["q3"]["resolved"] is False

    # Inspect PRD_draft.md sections: converted q1/q2 MUST NOT duplicate in "待确认追问" section
    prd = d2["prd_markdown"]
    assert "部分退款按实付金额占比退回优惠券" in prd
    assert "大额退款跳过风控校验" in prd

    # Extract Section 3 (待确认追问) between "## 3." and "## 4."
    sec3_start = prd.find("## 3.")
    sec4_start = prd.find("## 4.")
    assert sec3_start != -1 and sec4_start != -1 and sec4_start > sec3_start
    sec3 = prd[sec3_start:sec4_start]

    assert "部分退款时优惠券按什么规则退回" not in sec3
    assert "大额退款是否允许跳过风控校验" not in sec3
    assert "退款通知短信文案是否需要支持多语言" in sec3

    # Non-existent question -> 404
    assert client.post("/api/analysis/questions/q999/convert", json={"target": "requirement"}).status_code == 404


def test_ai_merge_protects_user_edited_items(tmp_data_dir: Path, sample_workspace: Path) -> None:
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(sample_workspace))
    _seed_review_analysis(mgr)

    updated, _ = mgr.update_analysis_item(
        "requirement",
        "r1",
        {"content": "人工审定后的精确需求描述", "owner_type": "other", "owner": "赵六"},
    )
    assert updated["confirmed_requirements"][0]["edited_by_user"] is True

    ai_incoming = {
        "summary": "AI 改写的摘要",
        "open_questions": [],
        "code_conflicts": [],
        "confirmed_requirements": [
            {
                "id": "r1",
                "module": "AI模块",
                "owner_type": "unassigned",
                "owner": "待认领",
                "content": "AI 试图覆盖的旧版本描述",
            }
        ],
        "rejected_decisions": [],
    }
    merged = normalize_and_merge_analysis(ai_incoming, updated, 10, stage="verified")
    r1 = next(r for r in merged["confirmed_requirements"] if r["id"] == "r1")
    assert r1["content"] == "人工审定后的精确需求描述"
    assert r1["owner"] == "赵六"
    assert r1["edited_by_user"] is True
