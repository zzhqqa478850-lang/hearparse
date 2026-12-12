from __future__ import annotations

import json
from pathlib import Path

from backend.workspace_tools import (
    normalize_and_merge_analysis,
    parse_analysis_payload,
    render_prd_markdown,
    write_analysis_and_prd,
)


def test_parse_analysis_payload_direct_fenced_and_noisy_text() -> None:
    sample = {
        "summary": "讨论退款与优惠券回收规则",
        "open_questions": [
            {"id": "q1", "priority": "high", "question": "部分退款是否回收满减券？", "reason": "#3", "related_files": ["backend/models.py"], "resolved": False}
        ],
        "code_conflicts": [],
        "confirmed_requirements": [],
        "rejected_decisions": [],
    }

    # 1. Direct JSON
    parsed, sid = parse_analysis_payload(json.dumps(sample, ensure_ascii=False))
    assert parsed is not None
    assert parsed["summary"] == sample["summary"]
    assert sid == ""

    # 2. Markdown fenced block with surrounding prose & earlier non-analysis block
    noisy = (
        "好的，先给出检查思路：\n```json\n{\"foo\": 1}\n```\n"
        "以下是最终结果：\n```json\n"
        + json.dumps(sample, ensure_ascii=False)
        + "\n```\n以上。"
    )
    parsed2, _ = parse_analysis_payload(noisy)
    assert parsed2 is not None
    assert parsed2["open_questions"][0]["id"] == "q1"

    # 3. Balanced JSON embedded in truncated/noisy prose without fences
    raw_noisy = "思考过程: {broken json... 最终结果: " + json.dumps(sample, ensure_ascii=False) + " 完"
    parsed3, _ = parse_analysis_payload(raw_noisy)
    assert parsed3 is not None
    assert parsed3["summary"] == sample["summary"]

    # 4. Empty / unparseable
    assert parse_analysis_payload("") == (None, "")
    assert parse_analysis_payload("没有任何有效结构 {incomplete") == (None, "")


def test_parse_analysis_payload_cli_envelopes_and_ndjson() -> None:
    inner = {
        "summary": "CLI 包装测试",
        "open_questions": [],
        "code_conflicts": [{"id": "c1", "severity": "error", "title": "字段缺失", "detail": "缺少 refund_id", "file": "backend/models.py:3"}],
        "confirmed_requirements": [],
        "rejected_decisions": [],
    }

    # Claude Code `--json-schema` envelope
    claude_env = json.dumps(
        {
            "type": "result",
            "session_id": "sess-claude-001",
            "structured_output": inner,
        },
        ensure_ascii=False,
    )
    parsed_c, sid_c = parse_analysis_payload(claude_env)
    assert parsed_c is not None
    assert sid_c == "sess-claude-001"
    assert parsed_c["code_conflicts"][0]["id"] == "c1"

    # Codex `exec --json` NDJSON stream
    ndjson = "\n".join(
        [
            json.dumps({"type": "thread.started", "thread_id": "thr-codex-99"}),
            json.dumps({"type": "item.started", "item": {"type": "reasoning", "text": "reading..."}}),
            json.dumps(
                {
                    "type": "item.completed",
                    "item": {"type": "agent_message", "text": json.dumps(inner, ensure_ascii=False)},
                },
                ensure_ascii=False,
            ),
        ]
    )
    parsed_x, sid_x = parse_analysis_payload(ndjson)
    assert parsed_x is not None
    assert sid_x == "thr-codex-99"
    assert parsed_x["summary"] == "CLI 包装测试"


def test_normalize_and_merge_preserves_resolved_and_normalizes_enums() -> None:
    existing = {
        "last_processed_entry_id": 10,
        "summary": "旧摘要",
        "open_questions": [
            {"id": "q1", "priority": "high", "question": "按原路退回还是退余额？", "reason": "#2", "related_files": [], "resolved": True},
            {"id": "q2", "priority": "medium", "question": "超时时间定多久？", "reason": "#4", "related_files": [], "resolved": True},
        ],
        "code_conflicts": [],
        "confirmed_requirements": [],
        "rejected_decisions": [],
    }
    candidate = {
        "last_processed_entry_id": 8,  # lower than existing -> should keep max
        "summary": "新摘要",
        "open_questions": [
            # Same ID as resolved q1, LLM accidentally flipped resolved -> False
            {"id": "q1", "priority": "URGENT", "question": "按原路退回还是退余额？（更新）", "reason": "#2", "related_files": "backend/server.py", "resolved": False},
            # Different ID, same question text as resolved q2
            {"id": "q99", "priority": "low", "question": "超时时间定多久？", "reason": "#4", "related_files": [], "resolved": False},
            # New unresolved question
            {"id": "q3", "priority": "high", "question": "是否通知财务？", "reason": "#12", "related_files": ["backend/server.py"], "resolved": False},
        ],
        "code_conflicts": [
            {"id": "c1", "severity": "INVALID_SEV", "title": "表结构冲突", "detail": "orders 缺少字段", "file": "backend/models.py"}
        ],
        "confirmed_requirements": [
            {
                "id": "r1",
                "module": "退款",
                "owner_type": "me",
                "owner": "",
                "owner_reason": "本人认领",
                "content": "增加部分退款接口",
                "related_files": "`backend/server.py`",
                "source_entry_ids": ["#5", 11, "5"],
            },
            {
                "id": "r2",
                "module": "",
                "owner_type": "bogus",
                "owner": "",
                "owner_reason": "",
                "content": "补齐审计日志",
                "related_files": [],
                "source_entry_ids": "第12条",
            },
        ],
        "rejected_decisions": [
            {"id": "d1", "proposal": "跨单合并退款", "reason": "对账太复杂", "source_entry_ids": [7]}
        ],
    }

    merged = normalize_and_merge_analysis(
        candidate,
        existing,
        latest_entry_id=12,
        my_profile={"display_label": "张三(我)"},
    )
    assert merged["last_processed_entry_id"] == 12
    q_by_id = {q["id"]: q for q in merged["open_questions"]}
    assert q_by_id["q1"]["resolved"] is True
    assert q_by_id["q1"]["priority"] == "medium"  # normalized invalid enum
    assert q_by_id["q1"]["related_files"] == ["backend/server.py"]
    assert q_by_id["q99"]["resolved"] is True  # preserved by matching text
    assert q_by_id["q3"]["resolved"] is False

    assert merged["code_conflicts"][0]["severity"] == "warning"
    assert merged["confirmed_requirements"][0]["owner"] == "张三(我)"
    assert merged["confirmed_requirements"][0]["related_files"] == ["backend/server.py"]
    assert merged["confirmed_requirements"][0]["source_entry_ids"] == [5, 11]
    assert merged["confirmed_requirements"][1]["owner_type"] == "unassigned"
    assert merged["confirmed_requirements"][1]["owner"] == "待认领"
    assert merged["confirmed_requirements"][1]["source_entry_ids"] == [12]
    assert merged["rejected_decisions"][0]["proposal"] == "跨单合并退款"


def test_write_analysis_and_prd_atomic_and_complete(sample_workspace: Path) -> None:
    analysis = normalize_and_merge_analysis(
        {
            "summary": "已敲定核心退款流程",
            "open_questions": [{"id": "q1", "priority": "high", "question": "是否支持多币种？", "reason": "#3", "related_files": ["backend/server.py"], "resolved": False}],
            "code_conflicts": [{"id": "c1", "severity": "error", "title": "字段缺失", "detail": "缺少 coupon_refund", "file": "backend/models.py"}],
            "confirmed_requirements": [{"id": "r1", "module": "退款", "owner_type": "me", "owner": "张三(我)", "owner_reason": "主动认领", "content": "支持按比例退券", "related_files": ["backend/server.py"], "source_entry_ids": [2]}],
            "rejected_decisions": [{"id": "d1", "proposal": "人工线下退款", "reason": "效率过低", "source_entry_ids": [4]}],
        },
        existing=None,
        latest_entry_id=4,
        my_profile={"display_label": "张三(我)"},
    )
    af, pf = write_analysis_and_prd(
        sample_workspace,
        analysis,
        my_profile={"display_label": "张三(我)"},
        agent_name="DeepSeek",
    )
    assert af.is_file()
    assert pf.is_file()
    assert not af.with_suffix(".json.tmp").exists()
    assert not pf.with_suffix(".md.tmp").exists()

    md = pf.read_text(encoding="utf-8")
    assert "## 1. 背景与当前进展" in md
    assert "支持按比例退券" in md
    assert "是否支持多币种？" in md
    assert "人工线下退款" in md
    assert "字段缺失" in md

    # Direct render with transcript
    full_md = render_prd_markdown(
        sample_workspace.name,
        str(sample_workspace),
        analysis,
        transcript_entries=[{"ts": "10:00:01", "speaker": "对方发言", "text": "这个需求今天要定"}],
    )
    assert "## 6. 原始语音转写记录" in full_md
    assert "这个需求今天要定" in full_md
