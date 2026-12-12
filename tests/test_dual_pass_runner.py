from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from backend import server
from backend.ai_runner import ManagedAIRunner, _APIHTTPError
from backend.workspace_sync import WorkspaceSyncManager
from backend.workspace_tools import (
    item_fingerprint,
    normalize_and_merge_analysis,
    settle_analysis_fast_cards,
    write_analysis_and_prd,
)


def _configure_api_mgr(ws_mgr: WorkspaceSyncManager, *, fast_model: str = "fast-mini") -> None:
    ws_mgr.update_settings(
        {
            "ai_mode": "api",
            "ai_api_base_url": "https://example.invalid/v1",
            "ai_api_key": "sk-test-key",
            "ai_api_model": "main-pro",
            "ai_api_fast_model": fast_model,
            "ai_api_enable_tools": True,
            "ai_dual_pass_enabled": True,
        }
    )


def _oai_resp(content_obj: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": json.dumps(content_obj, ensure_ascii=False),
                }
            }
        ]
    }


def test_fast_pass_preserves_verified_and_edited_by_user_and_blocks_deleted() -> None:
    deleted_fp = item_fingerprint("question", {"question": "已经被误识别删除的问题"})
    existing = {
        "last_processed_entry_id": 5,
        "summary": "首轮摘要",
        "analysis_stage": "verified",
        "deleted_fingerprints": [deleted_fp],
        "open_questions": [
            {
                "id": "q1",
                "priority": "high",
                "question": "老问题已核验",
                "reason": "#1",
                "related_files": ["backend/server.py:5"],
                "resolved": False,
                "confidence_stage": "verified",
                "line_start": 5,
                "line_end": 5,
                "edited_by_user": False,
            },
            {
                "id": "q_user",
                "priority": "high",
                "question": "人工润色后的追问",
                "reason": "人工补充理由",
                "related_files": ["backend/models.py:2"],
                "resolved": False,
                "confidence_stage": "verified",
                "line_start": 2,
                "line_end": 2,
                "edited_by_user": True,
            },
        ],
        "code_conflicts": [],
        "confirmed_requirements": [
            {
                "id": "r_user",
                "module": "退款",
                "owner_type": "other",
                "owner": "李四",
                "owner_reason": "审定台人工指派",
                "content": "人工编辑后的正式需求",
                "related_files": ["backend/server.py:6"],
                "source_entry_ids": [2],
                "confidence_stage": "verified",
                "line_start": 6,
                "line_end": 6,
                "edited_by_user": True,
            }
        ],
        "rejected_decisions": [],
    }

    fast_candidate = {
        "summary": "快检新摘要",
        "open_questions": [
            # Attempt to touch existing verified q1 -> MUST stay verified!
            {"id": "q1", "priority": "low", "question": "老问题已核验", "reason": "快检重写", "related_files": [], "resolved": False},
            # Attempt to overwrite user-edited question -> MUST preserve user edit!
            {"id": "q_user", "priority": "low", "question": "AI 试图覆盖人工编辑", "reason": "AI", "related_files": [], "resolved": False},
            # Attempt to resurrect deleted question -> MUST be dropped!
            {"id": "q_del", "priority": "medium", "question": "已经被误识别删除的问题", "reason": "#6", "related_files": [], "resolved": False},
            # Brand new fast card
            {"id": "q_fast_1", "priority": "high", "question": "退款是否退还优惠券？", "reason": "#6", "related_files": ["backend/models.py"], "resolved": False},
        ],
        "code_conflicts": [],
        "confirmed_requirements": [
            # Attempt to overwrite user-edited requirement
            {"id": "r_user", "module": "通用", "owner_type": "unassigned", "owner": "", "owner_reason": "", "content": "AI 覆盖稿", "related_files": [], "source_entry_ids": []},
        ],
        "rejected_decisions": [],
    }

    merged = normalize_and_merge_analysis(
        fast_candidate,
        existing,
        latest_entry_id=6,
        stage="fast",
        turn_id=7,
    )
    q_map = {q["id"]: q for q in merged["open_questions"]}
    assert q_map["q1"]["confidence_stage"] == "verified"
    assert q_map["q1"]["priority"] == "high"  # not downgraded by fast pass
    assert q_map["q_user"]["question"] == "人工润色后的追问"
    assert q_map["q_user"]["edited_by_user"] is True
    assert "q_del" not in q_map  # tombstoned item did not resurrect
    assert q_map["q_fast_1"]["confidence_stage"] == "fast"
    assert q_map["q_fast_1"]["fast_turn_id"] == 7

    r_map = {r["id"]: r for r in merged["confirmed_requirements"]}
    assert r_map["r_user"]["owner"] == "李四"
    assert r_map["r_user"]["content"] == "人工编辑后的正式需求"
    assert r_map["r_user"]["edited_by_user"] is True


async def test_dual_pass_fast_to_slow_id_replacement_and_temperature_fallback(
    ws_mgr: WorkspaceSyncManager,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_api_mgr(ws_mgr)
    ws_mgr.append_transcript("对方发言", "我们需要在退款接口里把优惠券金额也按比例退还", source="asr")

    events: List[Dict[str, Any]] = []
    runner = ManagedAIRunner(ws_mgr, on_event=events.append)
    runner._active = True
    runner._engine = "api"
    runner._provider = "deepseek"
    runner._display_name = "main-pro · API"
    runner._connected_workspace = str(ws_mgr.current_workspace)

    calls: List[Dict[str, Any]] = []
    temp_rejected_once = {"done": False}

    async def fake_post(url: str, api_key: str, payload: Dict[str, Any], timeout_sec: float = 90.0) -> Dict[str, Any]:
        calls.append({"model": payload["model"], "has_temp": "temperature" in payload, "has_tools": "tools" in payload, "messages": payload["messages"]})
        # Simulate a reasoning model rejecting `temperature=0.15` on the very first Fast Pass call
        if payload["model"] == "fast-mini" and "temperature" in payload and not temp_rejected_once["done"]:
            temp_rejected_once["done"] = True
            raise _APIHTTPError(400, "Unsupported parameter: 'temperature' is not supported with this model")

        if payload["model"] == "fast-mini":
            return _oai_resp(
                {
                    "summary": "快检：讨论部分退款退券逻辑",
                    "suspected_files": ["backend/models.py", "backend/server.py"],
                    "open_questions": [
                        {
                            "id": "q_fast_1",
                            "priority": "high",
                            "question": "部分退款时优惠券按金额还是件数分摊？",
                            "reason": "#1",
                            "related_files": ["backend/models.py"],
                            "resolved": False,
                        }
                    ],
                    "code_conflicts": [],
                    "confirmed_requirements": [],
                    "rejected_decisions": [],
                }
            )

        # Slow Pass: verify fast card ID & suspected files were passed in prompt
        user_msg = payload["messages"][-1]["content"]
        assert "q_fast_1" in user_msg
        assert "backend/models.py" in user_msg
        return _oai_resp(
            {
                "summary": "核验完成：确认退款退券需改 OrderModel 与 create_refund",
                "open_questions": [
                    {
                        "id": "q_fast_1",
                        "priority": "high",
                        "question": "部分退款时优惠券分摊比例精度如何取整？",
                        "reason": "#1 对照 backend/models.py:4 coupon_amount 为 int",
                        "related_files": ["backend/models.py"],
                        "line_start": 4,
                        "line_end": 4,
                        "resolved": False,
                    }
                ],
                "code_conflicts": [
                    {
                        "id": "c1",
                        "severity": "error",
                        "title": "订单模型缺少已退券字段",
                        "detail": "OrderModel 仅有 coupon_amount，未记录 refunded_coupon_amount",
                        "file": "backend/models.py",
                        "line_start": 1,
                        "line_end": 4,
                    }
                ],
                "confirmed_requirements": [],
                "rejected_decisions": [],
            }
        )

    monkeypatch.setattr(runner, "_post_chat_completions", fake_post)

    await runner._run_single_turn("manual_button")
    # Wait for spawned background slow pass to complete
    assert runner._slow_task is not None
    await runner._slow_task

    # Verify temperature retry happened once on fast pass
    assert temp_rejected_once["done"] is True
    assert calls[0]["has_temp"] is True
    assert calls[1]["has_temp"] is False and calls[1]["has_tools"] is False

    # Verify stage sequence: fast -> verified
    ana_events = [e for e in events if e.get("type") == "analysis_updated"]
    assert [e.get("stage") for e in ana_events] == ["fast", "verified"]
    assert ana_events[0]["analysis"]["open_questions"][0]["confidence_stage"] == "fast"
    assert ana_events[0]["analysis"]["open_questions"][0]["fast_turn_id"] == 1

    final_ana = ws_mgr.get_analysis()
    assert final_ana["analysis_stage"] == "verified"
    q = final_ana["open_questions"][0]
    assert q["id"] == "q_fast_1"
    assert q["confidence_stage"] == "verified"
    assert q["line_start"] == 4
    assert q["related_files"][0] == "backend/models.py:4"
    c = final_ana["code_conflicts"][0]
    assert c["file"] == "backend/models.py:1-4"
    assert c["line_start"] == 1 and c["line_end"] == 4


async def test_stale_slow_pass_cancelled_by_newer_turn_never_overwrites(
    ws_mgr: WorkspaceSyncManager,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_api_mgr(ws_mgr)
    ws_mgr.append_transcript("对方发言", "第一轮讨论订单导出", source="asr")

    events: List[Dict[str, Any]] = []
    runner = ManagedAIRunner(ws_mgr, on_event=events.append)
    runner._active = True
    runner._engine = "api"
    runner._provider = "deepseek"
    runner._display_name = "main-pro · API"
    runner._connected_workspace = str(ws_mgr.current_workspace)

    slow1_started = asyncio.Event()
    slow1_cancelled = {"flag": False}
    turn_counter = {"fast": 0, "slow": 0}

    async def fake_post(url: str, api_key: str, payload: Dict[str, Any], timeout_sec: float = 90.0) -> Dict[str, Any]:
        if payload["model"] == "fast-mini":
            turn_counter["fast"] += 1
            n = turn_counter["fast"]
            return _oai_resp(
                {
                    "summary": f"第 {n} 轮快检",
                    "open_questions": [{"id": f"fq{n}", "priority": "medium", "question": f"第 {n} 轮快检问题", "reason": f"#{n}", "related_files": [], "resolved": False}],
                    "code_conflicts": [],
                    "confirmed_requirements": [],
                    "rejected_decisions": [],
                }
            )
        turn_counter["slow"] += 1
        s_num = turn_counter["slow"]
        if s_num == 1:
            slow1_started.set()
            try:
                await asyncio.sleep(10.0)
            except asyncio.CancelledError:
                slow1_cancelled["flag"] = True
                raise
            return _oai_resp({"summary": "STALE_TURN_1_MUST_NOT_WIN", "open_questions": [], "code_conflicts": [], "confirmed_requirements": [], "rejected_decisions": []})
        return _oai_resp(
            {
                "summary": "第 2 轮深度核验定稿",
                "open_questions": [{"id": "fq2", "priority": "high", "question": "第 2 轮已核验问题", "reason": "#2", "related_files": ["backend/server.py:5"], "resolved": False}],
                "code_conflicts": [],
                "confirmed_requirements": [],
                "rejected_decisions": [],
            }
        )

    monkeypatch.setattr(runner, "_post_chat_completions", fake_post)

    # Start Turn 1; wait until its Slow Pass is mid-flight
    await runner._run_single_turn("auto_1")
    await asyncio.wait_for(slow1_started.wait(), timeout=2.0)

    # Trigger Turn 2 while Turn 1 Slow Pass is still running
    ws_mgr.append_transcript("对方发言", "第二轮改讨论权限校验", source="asr")
    await runner._run_single_turn("auto_2")
    assert runner._slow_task is not None
    await runner._slow_task

    assert slow1_cancelled["flag"] is True
    final_ana = ws_mgr.get_analysis()
    assert final_ana["summary"] == "第 2 轮深度核验定稿"
    assert "STALE_TURN_1" not in final_ana["summary"]
    assert [q["id"] for q in final_ana["open_questions"]] == ["fq2"]
    assert final_ana["open_questions"][0]["confidence_stage"] == "verified"


async def test_slow_pass_failure_and_stop_recording_settle_fast_cards(
    ws_mgr: WorkspaceSyncManager,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _configure_api_mgr(ws_mgr)
    ws_mgr.append_transcript("对方发言", "新增导出超时告警", source="asr")

    events: List[Dict[str, Any]] = []
    runner = ManagedAIRunner(ws_mgr, on_event=events.append)
    runner._active = True
    runner._engine = "api"
    runner._provider = "deepseek"
    runner._display_name = "main-pro · API"
    runner._connected_workspace = str(ws_mgr.current_workspace)

    # Case A: Slow Pass fails with network error -> lingering fast cards MUST settle to verified
    async def fail_on_slow(url: str, api_key: str, payload: Dict[str, Any], timeout_sec: float = 90.0) -> Dict[str, Any]:
        if payload["model"] == "fast-mini":
            return _oai_resp(
                {
                    "summary": "快检摘要",
                    "open_questions": [{"id": "fq_err", "priority": "high", "question": "导出超时阈值多少秒？", "reason": "#1", "related_files": [], "resolved": False}],
                    "code_conflicts": [],
                    "confirmed_requirements": [],
                    "rejected_decisions": [],
                }
            )
        raise RuntimeError("Upstream 504 Gateway Timeout")

    monkeypatch.setattr(runner, "_post_chat_completions", fail_on_slow)
    await runner._run_single_turn("manual_button")
    assert runner._slow_task is not None
    await runner._slow_task

    ana_after_err = ws_mgr.get_analysis()
    assert ana_after_err["analysis_stage"] == "verified"
    assert ana_after_err["open_questions"][0]["confidence_stage"] == "verified"
    assert "fast_turn_id" not in ana_after_err["open_questions"][0]

    # Case B: Recording stops mid Slow Pass -> slow task cancelled & fast cards settled
    slow_blocked = asyncio.Event()

    async def hang_on_slow(url: str, api_key: str, payload: Dict[str, Any], timeout_sec: float = 90.0) -> Dict[str, Any]:
        if payload["model"] == "fast-mini":
            return _oai_resp(
                {
                    "summary": "停录前快检",
                    "open_questions": [{"id": "fq_stop", "priority": "medium", "question": "停录前未核验问题", "reason": "#2", "related_files": [], "resolved": False}],
                    "code_conflicts": [],
                    "confirmed_requirements": [],
                    "rejected_decisions": [],
                }
            )
        slow_blocked.set()
        await asyncio.sleep(30.0)
        return _oai_resp({})

    monkeypatch.setattr(runner, "_post_chat_completions", hang_on_slow)
    ws_mgr.append_transcript("对方发言", "停录前最后一句", source="asr")
    await runner._run_single_turn("auto")
    await asyncio.wait_for(slow_blocked.wait(), timeout=2.0)

    # Verify card is currently fast before stopping recording
    assert any(q.get("confidence_stage") == "fast" for q in ws_mgr.get_analysis()["open_questions"])

    await runner.on_recording_stopped()
    ana_after_stop = ws_mgr.get_analysis()
    assert ana_after_stop["analysis_stage"] == "verified"
    assert all(q.get("confidence_stage") == "verified" for q in ana_after_stop["open_questions"])


def test_cli_deep_mode_status_messaging(ws_mgr: WorkspaceSyncManager) -> None:
    runner = ManagedAIRunner(ws_mgr)
    runner._active = True
    runner._engine = "cli"
    runner._provider = "claude"
    runner._display_name = "Claude Code CLI"
    runner._analysis_stage = "cli_deep"
    runner._write_heartbeat("analyzing", ws_mgr.current_workspace)

    st = ws_mgr.get_agent_status()
    assert st["status"] == "analyzing"
    assert st["dual_pass_mode"] == "cli_deep"
    assert "CLI 深度核查" in st["message"]

    runner._write_heartbeat("listening", ws_mgr.current_workspace)
    st_idle = ws_mgr.get_agent_status()
    assert "CLI 深度模式" in st_idle["message"]


def test_index_and_hotword_mute_http_endpoints(
    sample_workspace: Path,
    tmp_data_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    isolated_mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    isolated_mgr.select_workspace(str(sample_workspace))
    monkeypatch.setattr(server, "workspace_mgr", isolated_mgr)

    client = TestClient(server.app)

    r_reb = client.post("/api/index/rebuild")
    assert r_reb.status_code == 200
    body = r_reb.json()
    assert body["ok"] is True
    assert body["index"]["ready"] is True
    assert body["index"]["file_count"] >= 2
    assert body["index"]["symbol_count"] >= 2

    r_st = client.get("/api/index/status")
    assert r_st.status_code == 200
    assert r_st.json()["ready"] is True

    # Mute and unmute an auto-extracted hotword over HTTP
    auto_terms = body["hotwords"]["auto"]
    assert auto_terms
    victim = auto_terms[0]

    r_mute = client.post("/api/workspace/hotwords", json={"mute_term": victim})
    assert r_mute.status_code == 200
    assert victim in r_mute.json()["muted"]
    assert victim not in r_mute.json()["auto"]

    r_unmute = client.post("/api/workspace/hotwords", json={"unmute_term": victim})
    assert r_unmute.status_code == 200
    assert victim not in r_unmute.json()["muted"]
