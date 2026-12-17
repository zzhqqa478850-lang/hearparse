from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from backend import server
from backend.ai_runner import ManagedAIRunner
from backend.memory_ledger import (
    DEFAULT_RECALL_MAX_CHARS,
    get_ledger_archive_detail,
    ledger_file_path,
    load_memory_ledger,
    recall_relevant_decisions,
    sync_memory_ledger,
)
from backend.workspace_sync import WorkspaceSyncManager
from backend.workspace_tools import (
    format_offset_mmss,
    normalize_and_merge_analysis,
    render_prd_markdown,
    write_analysis_and_prd,
)


def _seed_session_with_decisions(
    mgr: WorkspaceSyncManager,
    ws: Path,
    *,
    req_content: str,
    req_module: str,
    req_files: List[str],
    rej_proposal: str,
    rej_reason: str,
) -> None:
    mgr.append_transcript("对方发言", f"讨论 {req_module}：{req_content}", source="manual")
    analysis = {
        "updated_at": "2026-12-15 14:30:00",
        "last_processed_entry_id": 1,
        "analysis_stage": "verified",
        "summary": f"{req_module} 评审结论",
        "open_questions": [],
        "code_conflicts": [],
        "confirmed_requirements": [
            {
                "id": "r1",
                "module": req_module,
                "owner_type": "me",
                "owner": "我",
                "owner_reason": "本人认领",
                "content": req_content,
                "related_files": req_files,
                "source_entry_ids": [1],
                "confidence_stage": "verified",
                "edited_by_user": False,
            }
        ],
        "rejected_decisions": [
            {
                "id": "d1",
                "proposal": rej_proposal,
                "reason": rej_reason,
                "source_entry_ids": [1],
                "confidence_stage": "verified",
                "edited_by_user": False,
            }
        ],
        "deleted_fingerprints": [],
    }
    write_analysis_and_prd(ws, analysis)


def test_ledger_lifecycle_archive_and_delete_sync(tmp_path: Path, tmp_data_dir: Path) -> None:
    ws = tmp_path / "order-proj"
    ws.mkdir()
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(ws))

    # 1. Archive first meeting -> ledger created atomically with requirement + rejected entries
    _seed_session_with_decisions(
        mgr,
        ws,
        req_content="导出文件禁止包含明文手机号，仅保留中间四位脱敏",
        req_module="订单导出",
        req_files=["backend/order_exporter.py:42"],
        rej_proposal="实时同步计算全量历史优惠券分摊",
        rej_reason="大促峰值会拖垮主库事务，已决定改为异步对账",
    )
    snap1 = mgr.clear_session(action="archive", title="订单导出与优惠券评审")
    aid1 = snap1["last_action"]["archived_id"]
    assert aid1

    lp = ledger_file_path(ws)
    assert lp.is_file()
    ledger1 = load_memory_ledger(ws, auto_sync=False)
    assert ledger1["source_archive_count"] == 1
    assert len(ledger1["decisions"]) == 2
    kinds = {d["kind"] for d in ledger1["decisions"]}
    assert kinds == {"requirement", "rejected"}
    assert all(d["archive_id"] == aid1 for d in ledger1["decisions"])
    assert all(d["meeting_title"] == "订单导出与优惠券评审" for d in ledger1["decisions"])

    # 2. Archive second meeting -> incrementally appended
    _seed_session_with_decisions(
        mgr,
        ws,
        req_content="支付回调增加幂等单号校验",
        req_module="支付回调",
        req_files=["backend/payment.py:18"],
        rej_proposal="在前端本地缓存支付签名密钥",
        rej_reason="存在客户端泄漏风险",
    )
    snap2 = mgr.clear_session(action="archive", title="支付安全评审")
    aid2 = snap2["last_action"]["archived_id"]
    assert aid2 and aid2 != aid1

    ledger2 = load_memory_ledger(ws, auto_sync=False)
    assert ledger2["source_archive_count"] == 2
    assert len(ledger2["decisions"]) == 4

    # 3. Delete first archive -> all decisions from aid1 MUST be purged immediately from memory_ledger.json
    assert mgr.delete_archive(aid1) is True
    ledger_after_del = load_memory_ledger(ws, auto_sync=False)
    assert ledger_after_del["source_archive_count"] == 1
    assert all(d["archive_id"] == aid2 for d in ledger_after_del["decisions"])
    assert get_ledger_archive_detail(ledger_after_del, aid1) is None
    assert get_ledger_archive_detail(ledger_after_del, aid2) is not None


def test_ledger_max_archives_cap_and_recall_budget() -> None:
    # Construct a large ledger (> 25 decisions) across many topics
    archives = []
    decisions = []
    for i in range(20):
        aid = f"202612{20 - i:02d}_100000"
        archives.append({
            "archive_id": aid,
            "meeting_date": f"2026-12-{20 - i:02d}",
            "meeting_title": f"业务评审 #{i}",
            "requirement_count": 1,
            "rejected_count": 1,
        })
        decisions.append({
            "archive_id": aid,
            "meeting_date": f"2026-12-{20 - i:02d}",
            "meeting_title": f"业务评审 #{i}",
            "kind": "requirement",
            "item_id": f"r{i}",
            "module": f"通用模块{i}",
            "summary": f"保留日志审计字段 {i} 并输出统一追踪 ID，详细规范说明" * 3,
            "reason": "合规与排障要求",
            "related_files": [f"backend/mod_{i}.py:10"],
        })
        decisions.append({
            "archive_id": aid,
            "meeting_date": f"2026-12-{20 - i:02d}",
            "meeting_title": f"业务评审 #{i}",
            "kind": "rejected",
            "item_id": f"d{i}",
            "module": "优惠券" if i == 5 else f"其他{i}",
            "summary": "实时同步计算全量历史优惠券分摊" if i == 5 else f"废弃临时脚本方案 {i}",
            "reason": "大促峰值会拖垮主库事务，已决定改为异步对账" if i == 5 else "维护成本过高",
            "related_files": ["backend/coupon.py:88"] if i == 5 else [f"scripts/old_{i}.py:1"],
        })

    ledger = {
        "schema_version": 1,
        "updated_at": "2026-12-20 18:00:00",
        "source_archive_count": len(archives),
        "archives": archives,
        "decisions": decisions,
    }

    picked, block = recall_relevant_decisions(
        ledger,
        transcript_text="我们在优惠券模块里重新考虑实时同步计算历史优惠券分摊，直接写 coupon.py",
        active_modules=["优惠券"],
        related_files=["backend/coupon.py:88"],
        max_items=15,
        max_chars=DEFAULT_RECALL_MAX_CHARS,
    )
    assert picked
    assert picked[0]["archive_id"] == "20261215_100000"
    assert picked[0]["kind"] == "rejected"
    assert "实时同步计算全量历史优惠券分摊" in picked[0]["summary"]
    assert block.startswith("## 历史会议已定结论与已否决方案")
    assert len(block) <= DEFAULT_RECALL_MAX_CHARS


def test_normalize_and_merge_anti_hallucination_whitelist_and_v12_compat() -> None:
    real_aid = "20261210_100000"
    ledger = {
        "schema_version": 1,
        "updated_at": "2026-12-15 18:00:00",
        "source_archive_count": 1,
        "archives": [
            {
                "archive_id": real_aid,
                "meeting_date": "2026-12-10",
                "meeting_title": "优惠券架构评审",
                "requirement_count": 0,
                "rejected_count": 1,
            }
        ],
        "decisions": [
            {
                "archive_id": real_aid,
                "meeting_date": "2026-12-10",
                "meeting_title": "优惠券架构评审",
                "kind": "rejected",
                "item_id": "d1",
                "module": "优惠券",
                "summary": "实时同步计算全量历史优惠券分摊",
                "reason": "大促峰值会拖垮主库事务，已决定改为异步对账",
                "related_files": ["backend/coupon.py:88"],
            }
        ],
    }

    # Legacy v1.2 existing analysis without `conflict_type` or `history_ref`
    legacy_v12_existing = {
        "updated_at": "2026-12-12 10:00:00",
        "last_processed_entry_id": 2,
        "summary": "v1.2 旧档",
        "open_questions": [],
        "code_conflicts": [
            {
                "id": "c_legacy",
                "severity": "warning",
                "title": "旧版字段长度限制",
                "detail": "数据库 varchar(32) 过短",
                "file": "backend/models.py:12",
                "edited_by_user": True,
            }
        ],
        "confirmed_requirements": [],
        "rejected_decisions": [],
        "deleted_fingerprints": [],
    }

    candidate = {
        "summary": "发现重提已否决方案",
        "open_questions": [],
        "code_conflicts": [
            # 1. Valid whitelisted history conflict, but LLM hallucinated wrong date & title -> MUST backfill real ledger metadata
            {
                "id": "c_real_hist",
                "severity": "error",
                "title": "重提已否决的同步分摊方案",
                "detail": "本场建议实时同步计算历史优惠券分摊，与往期架构决议冲突",
                "file": "backend/coupon.py:88",
                "conflict_type": "history_rejected",
                "history_ref": {
                    "archive_id": real_aid,
                    "meeting_date": "2099-99-99",
                    "meeting_title": "模型胡编的会议标题",
                    "kind": "rejected",
                    "summary": "实时同步计算全量历史优惠券分摊",
                },
            },
            # 2. Fabricated history conflict citing non-existent archive_id -> MUST be dropped!
            {
                "id": "c_fake_hist",
                "severity": "error",
                "title": "幻觉历史冲突",
                "detail": "引用了根本不存在的历史会议",
                "file": "",
                "conflict_type": "history_decision",
                "history_ref": {
                    "archive_id": "20260101_999999_fake",
                    "meeting_date": "2026-01-01",
                    "meeting_title": "不存在的会议",
                    "kind": "requirement",
                    "summary": "编造的结论",
                },
            },
            # 3. History conflict with missing history_ref -> MUST be dropped!
            {
                "id": "c_missing_ref",
                "severity": "warning",
                "title": "无来源历史冲突",
                "detail": "未附 archive_id",
                "file": "",
                "conflict_type": "history_rejected",
                "history_ref": None,
            },
            # 4. Genuine code conflict with bogus history_ref attached -> keep code conflict, strip history_ref!
            {
                "id": "c_real_code",
                "severity": "warning",
                "title": "接口参数类型不匹配",
                "detail": "discount_cents 为 int64，前端传字符串",
                "file": "backend/coupon.py:15",
                "conflict_type": "code",
                "history_ref": {
                    "archive_id": "non_existent_id",
                    "meeting_date": "2025-05-05",
                    "meeting_title": "伪造来源",
                    "kind": "requirement",
                    "summary": "伪造",
                },
            },
        ],
        "confirmed_requirements": [],
        "rejected_decisions": [],
    }

    merged = normalize_and_merge_analysis(
        candidate,
        legacy_v12_existing,
        latest_entry_id=5,
        stage="verified",
        memory_ledger=ledger,
    )

    by_id = {c["id"]: c for c in merged["code_conflicts"]}
    assert "c_fake_hist" not in by_id
    assert "c_missing_ref" not in by_id

    # Whitelisted item preserved with authoritative date/title backfilled from memory_ledger.json
    real_c = by_id["c_real_hist"]
    assert real_c["conflict_type"] == "history_rejected"
    assert real_c["history_ref"]["archive_id"] == real_aid
    assert real_c["history_ref"]["meeting_date"] == "2026-12-10"
    assert real_c["history_ref"]["meeting_title"] == "优惠券架构评审"
    assert "异步对账" in real_c["history_ref"]["reason"]

    # Genuine code conflict kept with bogus history_ref stripped
    code_c = by_id["c_real_code"]
    assert code_c["conflict_type"] == "code"
    assert code_c["history_ref"] is None

    # Legacy user-edited v1.2 item preserved cleanly with default fields
    leg_c = by_id["c_legacy"]
    assert leg_c["conflict_type"] == "code"
    assert leg_c["history_ref"] is None


def test_continuous_recording_offset_sec_and_v12_fallback(tmp_path: Path, tmp_data_dir: Path) -> None:
    assert format_offset_mmss(None) == ""
    assert format_offset_mmss(-1) == ""
    assert format_offset_mmss(0) == "00:00"
    assert format_offset_mmss(262) == "04:22"
    assert format_offset_mmss(3665) == "1:01:05"

    ws = tmp_path / "ts-proj"
    ws.mkdir()
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(ws))

    # 1. Manual / simulated utterance has offset_sec=None (NEVER 00:00)
    e_manual = mgr.append_transcript("手动补充", "会前背景说明", source="manual")
    assert e_manual is not None
    assert e_manual["offset_sec"] is None

    # 2. Recording segment 1: t=100 -> utterance at t=135 (offset=35s) -> stop at t=220 (cumulative=120s)
    mgr.mark_recording_started(now_monotonic=100.0)
    assert mgr.get_current_recording_offset_sec(now_monotonic=135.0) == 35
    e_asr1 = mgr.append_transcript("对方发言", "第一段语音讨论订单导出", source="asr", offset_sec=35)
    assert e_asr1 is not None
    assert e_asr1["offset_sec"] == 35
    total_after_seg1 = mgr.mark_recording_stopped(now_monotonic=220.0)
    assert total_after_seg1 == pytest.approx(120.0, abs=0.1)

    # 3. Simulate app restart (new WorkspaceSyncManager instance!) -> resume recording -> offset continues from 120s!
    mgr_restarted = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr_restarted.select_workspace(str(ws))
    mgr_restarted.mark_recording_started(now_monotonic=500.0)
    # 142s into segment 2 => 120 + 142 = 262s => 04:22 (does NOT reset to 00:00!)
    assert mgr_restarted.get_current_recording_offset_sec(now_monotonic=642.0) == 262
    e_asr2 = mgr_restarted.append_transcript("我", "第二段恢复录制后确认脱敏方案", source="asr", offset_sec=262)
    assert e_asr2 is not None
    assert e_asr2["offset_sec"] == 262
    mgr_restarted.mark_recording_stopped(now_monotonic=650.0)

    # 4. PRD Markdown rendering: offset_sec entries show `#03 · 04:22`; manual/v1.2 (offset_sec=None) show `#1` without `00:00`
    analysis = {
        "updated_at": "2026-12-16 10:15:30",
        "last_processed_entry_id": 3,
        "summary": "时间戳证据链测试",
        "open_questions": [],
        "code_conflicts": [],
        "confirmed_requirements": [
            {
                "id": "r1",
                "module": "订单导出",
                "owner_type": "me",
                "owner": "我",
                "owner_reason": "",
                "content": "导出手机号中间四位脱敏",
                "related_files": ["backend/order_exporter.py:42"],
                "source_entry_ids": [1, 3],
            }
        ],
        "rejected_decisions": [],
    }
    _, prd_path = write_analysis_and_prd(ws, analysis)
    prd_text = prd_path.read_text(encoding="utf-8")
    assert "#03 · 04:22" in prd_text
    assert "原话 #1、#03 · 04:22" in prd_text
    assert "#01 · 00:00" not in prd_text

    # 5. Legacy v1.2 transcript entries (no `offset_sec` key at all) render cleanly without `00:00`
    legacy_md = render_prd_markdown(
        "legacy",
        str(ws),
        analysis,
        transcript_entries=[
            {"id": 1, "ts": "10:12:01", "speaker": "对方发言", "text": "旧版发言"},
            {"id": 3, "ts": "10:15:10", "speaker": "我", "text": "旧版确认"},
        ],
    )
    assert "原话 #1、#3" in legacy_md
    assert "· 00:00" not in legacy_md
    assert "00:00" not in legacy_md

    # 6. Archiving resets cumulative clock to 0 for the next meeting
    mgr_restarted.clear_session(action="archive", title="连续计时归档")
    session_data = json.loads((ws / ".meeting-copilot" / "session.json").read_text(encoding="utf-8"))
    assert float(session_data.get("recorded_duration_sec", -1)) == 0.0


@pytest.mark.asyncio
async def test_ai_runner_injects_memory_and_filters_hallucinated_history_ref(
    tmp_path: Path,
    tmp_data_dir: Path,
) -> None:
    ws = tmp_path / "coupon-proj"
    ws.mkdir()
    (ws / "coupon.py").write_text("def settle_coupons():\n    return 'async'\n", encoding="utf-8")

    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(ws))
    mgr.update_settings({
        "ai_mode": "api",
        "ai_api_base_url": "https://example.invalid/v1",
        "ai_api_key": "sk-test",
        "ai_api_model": "test-model",
        "ai_api_enable_tools": False,
        "ai_dual_pass_enabled": False,
        "memory_ledger_enabled": True,
    })

    # Archive a past meeting rejecting synchronous coupon calculation
    _seed_session_with_decisions(
        mgr,
        ws,
        req_content="优惠券分摊走异步对账队列",
        req_module="优惠券",
        req_files=["coupon.py:1"],
        rej_proposal="实时同步计算全量历史优惠券分摊",
        rej_reason="大促峰值会拖垮主库事务",
    )
    snap = mgr.clear_session(action="archive", title="优惠券架构评审")
    real_aid = snap["last_action"]["archived_id"]

    # New meeting resurrects the rejected proposal
    mgr.append_transcript("对方发言", "这期优惠券改成实时同步计算全量历史优惠券分摊吧", source="manual")

    captured_payloads: List[Dict[str, Any]] = []
    runner = ManagedAIRunner(mgr)
    runner._active = True
    runner._engine = "api"
    runner._provider = "deepseek"
    runner._display_name = "TestAPI"

    async def fake_post(_url: str, _key: str, payload: Dict[str, Any], **_kw: Any) -> Dict[str, Any]:
        captured_payloads.append(payload)
        resp_obj = {
            "summary": "检测到历史已否决方案重提",
            "last_processed_entry_id": 1,
            "open_questions": [],
            "code_conflicts": [
                {
                    "id": "c1",
                    "severity": "error",
                    "title": "重提已否决的同步优惠券分摊",
                    "detail": "往期评审因主库事务压力已明确否决",
                    "file": "coupon.py:1",
                    "conflict_type": "history_rejected",
                    "history_ref": {
                        "archive_id": real_aid,
                        "meeting_date": "1999-01-01",
                        "meeting_title": "错误标题",
                        "kind": "rejected",
                        "summary": "实时同步计算全量历史优惠券分摊",
                    },
                },
                {
                    "id": "c_hallucinated",
                    "severity": "warning",
                    "title": "伪造的历史结论冲突",
                    "detail": "引用不存在的归档",
                    "file": "",
                    "conflict_type": "history_decision",
                    "history_ref": {
                        "archive_id": "20200101_000000_ghost",
                        "meeting_date": "2020-01-01",
                        "meeting_title": "幽灵会议",
                        "kind": "requirement",
                        "summary": "子虚乌有",
                    },
                },
            ],
            "confirmed_requirements": [],
            "rejected_decisions": [],
        }
        return {"choices": [{"message": {"content": json.dumps(resp_obj, ensure_ascii=False)}}]}

    runner._post_chat_completions_resilient = fake_post  # type: ignore[method-assign]
    await runner._run_single_turn(reason="manual_button")

    assert len(captured_payloads) == 1
    user_prompt = captured_payloads[0]["messages"][1]["content"]
    assert "## 历史会议已定结论与已否决方案" in user_prompt
    assert real_aid in user_prompt

    saved = mgr.get_analysis()
    conflicts = saved["code_conflicts"]
    assert len(conflicts) == 1
    assert conflicts[0]["id"] == "c1"
    assert conflicts[0]["conflict_type"] == "history_rejected"
    assert conflicts[0]["history_ref"]["archive_id"] == real_aid
    assert conflicts[0]["history_ref"]["meeting_title"] == "优惠券架构评审"
    assert conflicts[0]["history_ref"]["meeting_date"] != "1999-01-01"


def test_memory_ledger_http_endpoints(monkeypatch, tmp_path: Path, tmp_data_dir: Path) -> None:
    ws = tmp_path / "api-mem-ws"
    ws.mkdir()
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(ws))
    monkeypatch.setattr(server, "workspace_mgr", mgr)

    _seed_session_with_decisions(
        mgr,
        ws,
        req_content="禁止明文日志打印用户身份证号",
        req_module="安全合规",
        req_files=["backend/logger.py:12"],
        rej_proposal="关闭所有接口鉴权以提速",
        rej_reason="安全红线",
    )
    snap = mgr.clear_session(action="archive", title="安全合规评审")
    aid = snap["last_action"]["archived_id"]

    client = TestClient(server.app)

    # 1. GET /api/memory/ledger
    r_all = client.get("/api/memory/ledger")
    assert r_all.status_code == 200
    body = r_all.json()
    assert body["source_archive_count"] == 1
    assert body["decision_count"] == 2
    assert body["enabled"] is True

    # 2. GET /api/memory/ledger?archive_id=...
    r_det = client.get("/api/memory/ledger", params={"archive_id": aid})
    assert r_det.status_code == 200
    det = r_det.json()["detail"]
    assert det["meeting_title"] == "安全合规评审"
    assert len(det["requirements"]) == 1
    assert len(det["rejected"]) == 1

    # 3. POST /api/memory/rebuild
    r_reb = client.post("/api/memory/rebuild")
    assert r_reb.status_code == 200
    assert r_reb.json()["ok"] is True
    assert r_reb.json()["memory_ledger"]["decision_count"] == 2

    # 4. Toggle memory_ledger_enabled via /api/settings
    r_off = client.post("/api/settings", json={"memory_ledger_enabled": False})
    assert r_off.status_code == 200
    assert r_off.json()["settings"]["memory_ledger_enabled"] is False

    # 5. DELETE archive immediately purges ledger via API
    r_del = client.delete(f"/api/sessions/archives/{aid}")
    assert r_del.status_code == 200
    assert r_del.json()["memory_ledger"]["source_archive_count"] == 0
    assert client.get("/api/memory/ledger").json()["decision_count"] == 0
