from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.workspace_sync import (
    WorkspaceSyncManager,
    _atomic_write_json,
    is_low_signal_utterance,
    parse_hotwords,
)


def test_atomic_write_json_replaces_cleanly_without_tmp(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "state.json"
    _atomic_write_json(target, {"v": 1, "name": "听析"})
    assert json.loads(target.read_text(encoding="utf-8")) == {"v": 1, "name": "听析"}
    assert not (tmp_path / "nested" / "state.json.tmp").exists()

    _atomic_write_json(target, {"v": 2, "name": "HearParse"})
    assert json.loads(target.read_text(encoding="utf-8"))["v"] == 2
    assert not (tmp_path / "nested" / "state.json.tmp").exists()


@pytest.mark.parametrize(
    ("text", "source", "expected_low"),
    [
        ("嗯嗯", "asr", True),
        ("好的，收到", "asr", False),  # compound phrase outside exact single filler
        ("好的", "asr", True),
        ("哈哈哈", "asr", True),
        ("喂喂，大家能听见我说话吗？", "asr", True),
        ("能看到屏幕吗", "asr", True),
        ("ok", "asr", True),
        ("啊", "asr", True),
        ("", "asr", True),
        # High-signal decision / negation / assignment / tech terms MUST NOT be filtered
        ("不行", "asr", False),
        ("砍掉", "asr", False),
        ("同意", "asr", False),
        ("没问题", "asr", False),
        ("我来做", "asr", False),
        ("Redis 缓存过期时间怎么定", "asr", False),
        ("不", "asr", False),
        # Manual entries always bypass the intent gate
        ("嗯", "manual", False),
        ("ok", "manual", False),
    ],
)
def test_intent_gate_low_signal_filtering(text: str, source: str, expected_low: bool) -> None:
    assert is_low_signal_utterance(text, source=source) is expected_low


def test_append_transcript_legacy_feishu_speaker_compat(ws_mgr: WorkspaceSyncManager) -> None:
    e_legacy = ws_mgr.append_transcript("飞书语音", "旧版飞书语音标签也要识别为对方发言", source="asr")
    assert e_legacy is not None
    assert e_legacy["speaker_role"] == "other"
    assert e_legacy["is_me"] is False

    e_other = ws_mgr.append_transcript("对方发言", "我们需要新增一个订单导出接口", source="asr")
    assert e_other is not None
    assert e_other["speaker_role"] == "other"

    e_me = ws_mgr.append_transcript("我", "这个接口我来负责实现", source="asr")
    assert e_me is not None
    assert e_me["speaker_role"] == "me"
    assert e_me["is_me"] is True

    e_note = ws_mgr.append_transcript("手动补充", "会前背景说明", source="manual")
    assert e_note is not None
    assert e_note["speaker_role"] == "note"

    transcript = ws_mgr.get_transcript()
    assert len(transcript) == 4
    assert [t["id"] for t in transcript] == [1, 2, 3, 4]


def test_archive_restore_delete_and_legacy_flat_archive(ws_mgr: WorkspaceSyncManager) -> None:
    assert ws_mgr.copilot_dir is not None
    ws_mgr.append_transcript("对方发言", "第一场会议讨论支付退款接口", source="asr")
    _atomic_write_json(
        ws_mgr.copilot_dir / "analysis.json",
        {
            "updated_at": "2026-12-12 10:00:00",
            "last_processed_entry_id": 1,
            "summary": "支付退款讨论",
            "open_questions": [{"id": "q1", "priority": "high", "question": "退款限额？", "reason": "#1", "related_files": [], "resolved": False}],
            "code_conflicts": [],
            "confirmed_requirements": [],
            "rejected_decisions": [],
        },
    )

    # Archive current session
    snap = ws_mgr.clear_session(action="archive", title="支付退款评审会")
    aid = snap["last_action"]["archived_id"]
    assert aid
    assert ws_mgr.get_transcript() == []

    # Create a legacy flat archive file pair to verify backward-compatible listing & restore
    archive_dir = ws_mgr.copilot_dir / "archive"
    legacy_id = "20250101_090000"
    (archive_dir / f"{legacy_id}_transcript.jsonl").write_text(
        json.dumps({"id": 1, "ts": "09:00:01", "speaker": "飞书语音", "text": "旧平铺归档记录"}, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    (archive_dir / f"{legacy_id}_analysis.json").write_text(
        json.dumps({"summary": "旧格式归档", "open_questions": [], "code_conflicts": [], "confirmed_requirements": [], "rejected_decisions": []}, ensure_ascii=False),
        encoding="utf-8",
    )

    archives = ws_mgr.list_archives()
    ids = {a["id"]: a for a in archives}
    assert aid in ids and ids[aid]["title"] == "支付退款评审会" and ids[aid]["format"] == "folder"
    assert legacy_id in ids and ids[legacy_id]["format"] == "legacy"

    # Restore folder archive
    ws_mgr.restore_archive(aid, archive_current=False)
    assert len(ws_mgr.get_transcript()) == 1
    assert ws_mgr.get_analysis()["summary"] == "支付退款讨论"

    # Toggle question resolved persists to disk
    updated = ws_mgr.toggle_question_resolved("q1")
    assert updated["open_questions"][0]["resolved"] is True
    assert ws_mgr.get_analysis()["open_questions"][0]["resolved"] is True

    # Restore legacy archive
    ws_mgr.restore_archive(legacy_id, archive_current=False)
    assert ws_mgr.get_transcript()[0]["speaker"] == "飞书语音"

    # Delete archives & reject invalid archive_id
    assert ws_mgr.delete_archive(aid) is True
    assert ws_mgr.delete_archive(legacy_id) is True
    assert ws_mgr.list_archives() == []

    with pytest.raises(ValueError, match="无效的归档 ID"):
        ws_mgr.delete_archive("../evil")


def test_parse_and_persist_workspace_hotwords(ws_mgr: WorkspaceSyncManager) -> None:
    parsed = parse_hotwords("听析, HearParse\n飞书多维表格；听析")
    assert parsed == ["听析", "HearParse", "飞书多维表格"]

    hw = ws_mgr.set_workspace_hotwords("听析\nRefundService")
    assert hw["manual"] == ["听析", "RefundService"]
    assert "听析" in hw["effective"]
