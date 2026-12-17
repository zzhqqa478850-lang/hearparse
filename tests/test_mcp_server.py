from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient

from backend import server
from backend.mcp_server import (
    MCP_TOOLS,
    run_mcp_stdio,
    validate_mcp_request_security,
)
from backend.workspace_sync import WorkspaceSyncManager
from backend.workspace_tools import write_analysis_and_prd


def _setup_rich_v13_workspace(tmp_path: Path, tmp_data_dir: Path) -> tuple[WorkspaceSyncManager, Path, Path, str]:
    main_ws = tmp_path / "order-backend"
    (main_ws / "backend").mkdir(parents=True)
    (main_ws / "backend" / "coupon.py").write_text("def settle_coupon():\n    return 'async'\n", encoding="utf-8")

    web_admin = tmp_path / "order-web-admin"
    (web_admin / "src" / "api").mkdir(parents=True)
    (web_admin / "src" / "api" / "order.ts").write_text("export const submitOrder = () => {};\n", encoding="utf-8")

    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(main_ws))
    mgr.add_linked_repo(str(web_admin), alias="web-admin")
    mgr.refresh_workspace_index(force_rebuild=True)

    # Archive 1: past meeting with rejected decision
    mgr.append_transcript("对方发言", "历史评审：优惠券分摊方案讨论", source="manual")
    past_analysis = {
        "updated_at": "2026-12-10 10:00:00",
        "last_processed_entry_id": 1,
        "analysis_stage": "verified",
        "summary": "历史优惠券评审结论",
        "open_questions": [],
        "code_conflicts": [],
        "confirmed_requirements": [
            {
                "id": "r_old",
                "module": "优惠券",
                "owner_type": "me",
                "owner": "我",
                "owner_reason": "",
                "content": "优惠券分摊改为异步对账队列",
                "related_files": ["backend/coupon.py:1"],
                "source_entry_ids": [1],
            }
        ],
        "rejected_decisions": [
            {
                "id": "d_old",
                "proposal": "实时同步计算全量历史优惠券分摊",
                "reason": "大促峰值会拖垮主库事务",
                "source_entry_ids": [1],
            }
        ],
        "deleted_fingerprints": [],
    }
    write_analysis_and_prd(main_ws, past_analysis)
    snap = mgr.clear_session(action="archive", title="优惠券架构评审")
    past_aid = snap["last_action"]["archived_id"]

    # Active meeting: entry #1 manual (offset_sec=None), entry #2 ASR (offset_sec=262 => 04:22)
    mgr.append_transcript("手动补充", "本次需求范围背景说明", source="manual")
    mgr.append_transcript("对方发言", "前端下单页调用新接口，同时看看能不能实时同步计算优惠券分摊", source="asr", offset_sec=262)

    active_analysis = {
        "updated_at": "2026-12-16 11:00:00",
        "last_processed_entry_id": 2,
        "analysis_stage": "verified",
        "summary": "前后端联调下单接口并拦截往期已否决的同步分摊方案",
        "open_questions": [
            {
                "id": "q1",
                "priority": "high",
                "question": "前端超时重试间隔是多少秒？",
                "reason": "原话 #2 未明确重试策略",
                "related_files": ["[web-admin]/src/api/order.ts:1"],
                "resolved": False,
                "confidence_stage": "verified",
                "line_start": 1,
                "line_end": 1,
                "edited_by_user": False,
            }
        ],
        "code_conflicts": [
            {
                "id": "c1",
                "severity": "error",
                "title": "重提已否决的同步优惠券分摊",
                "detail": "往期架构评审已明确否决实时同步计算，应沿用异步对账",
                "file": "backend/coupon.py:1",
                "conflict_type": "history_rejected",
                "history_ref": {
                    "archive_id": past_aid,
                    "meeting_date": "2026-12-10",
                    "meeting_title": "优惠券架构评审",
                    "kind": "rejected",
                    "summary": "实时同步计算全量历史优惠券分摊",
                    "reason": "大促峰值会拖垮主库事务",
                },
                "confidence_stage": "verified",
                "line_start": 1,
                "line_end": 2,
                "edited_by_user": False,
            }
        ],
        "confirmed_requirements": [
            {
                "id": "r1",
                "module": "下单页",
                "owner_type": "me",
                "owner": "林舟(我)",
                "owner_reason": "本人主动认领",
                "content": "前端订单提交对接后端幂等下单接口",
                "related_files": ["[web-admin]/src/api/order.ts:1"],
                "source_entry_ids": [1, 2],
                "confidence_stage": "verified",
                "line_start": 1,
                "line_end": 1,
                "edited_by_user": False,
            },
            {
                "id": "r2",
                "module": "对账",
                "owner_type": "other",
                "owner": "王五",
                "owner_reason": "点名负责",
                "content": "补齐异步对账告警阈值",
                "related_files": ["backend/coupon.py:1"],
                "source_entry_ids": [2],
                "confidence_stage": "verified",
                "line_start": 1,
                "line_end": 1,
                "edited_by_user": False,
            },
        ],
        "rejected_decisions": [
            {
                "id": "d1",
                "proposal": "前端直接轮询数据库状态",
                "reason": "改为走网关 SSE 推送",
                "source_entry_ids": [2],
                "confidence_stage": "verified",
                "edited_by_user": False,
            }
        ],
        "deleted_fingerprints": [],
    }
    write_analysis_and_prd(main_ws, active_analysis)
    return mgr, main_ws, web_admin, past_aid


def _rpc(client: TestClient, method: str, params: Dict[str, Any] | None = None, req_id: Any = 1, headers: Dict[str, str] | None = None):
    body: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if req_id is not None:
        body["id"] = req_id
    if params is not None:
        body["params"] = params
    return client.post("/mcp", json=body, headers=headers or {})


def test_mcp_full_contract_and_v13_enriched_fields(
    monkeypatch,
    tmp_path: Path,
    tmp_data_dir: Path,
) -> None:
    mgr, main_ws, web_admin, past_aid = _setup_rich_v13_workspace(tmp_path, tmp_data_dir)
    monkeypatch.setattr(server, "workspace_mgr", mgr)
    client = TestClient(server.app)

    # 1. initialize + notification + ping + GET 405
    r_init = _rpc(client, "initialize", {"protocolVersion": "2025-03-26", "clientInfo": {"name": "cursor"}})
    assert r_init.status_code == 200
    init_res = r_init.json()["result"]
    assert init_res["protocolVersion"] == "2025-03-26"
    assert init_res["serverInfo"]["name"] == "hearparse"
    assert "tools" in init_res["capabilities"]
    assert "resources" in init_res["capabilities"]

    r_notif = _rpc(client, "notifications/initialized", {}, req_id=None)
    assert r_notif.status_code == 202

    assert _rpc(client, "ping").json()["result"] == {}
    assert client.get("/mcp").status_code == 405

    # 2. tools/list: strictly 5 read-only tools
    r_tools = _rpc(client, "tools/list")
    assert r_tools.status_code == 200
    tools = r_tools.json()["result"]["tools"]
    assert {t["name"] for t in tools} == {t["name"] for t in MCP_TOOLS}
    assert all(t["annotations"]["readOnlyHint"] is True and t["annotations"]["destructiveHint"] is False for t in tools)

    # Disallowed / unknown tool rejected cleanly
    r_bad_tool = _rpc(client, "tools/call", {"name": "write_file", "arguments": {"path": "x"}})
    assert r_bad_tool.status_code == 200
    assert r_bad_tool.json()["error"]["code"] == -32602

    # 3. hearparse_get_context: includes linked_repos, counts, history_conflicts, memory_ledger
    ctx = _rpc(client, "tools/call", {"name": "hearparse_get_context", "arguments": {}}).json()["result"]["structuredContent"]
    assert ctx["workspace"] == str(main_ws.resolve())
    assert len(ctx["linked_repos"]) == 1
    assert ctx["linked_repos"][0]["alias"] == "web-admin"
    assert ctx["linked_repos"][0]["path"] == str(web_admin.resolve())
    assert ctx["counts"]["history_conflicts"] == 1
    assert ctx["memory_ledger"]["source_archive_count"] == 1

    # 4. hearparse_get_prd (current & archive & traversal blocked)
    prd_cur = _rpc(client, "tools/call", {"name": "hearparse_get_prd", "arguments": {}}).json()["result"]
    assert prd_cur["isError"] is False
    assert "[web-admin]/src/api/order.ts:1" in prd_cur["content"][0]["text"]
    assert "#02 · 04:22" in prd_cur["content"][0]["text"]

    prd_arch = _rpc(client, "tools/call", {"name": "hearparse_get_prd", "arguments": {"archive_id": past_aid}}).json()["result"]
    assert prd_arch["isError"] is False
    assert "异步对账队列" in prd_arch["content"][0]["text"]

    prd_evil = _rpc(client, "tools/call", {"name": "hearparse_get_prd", "arguments": {"archive_id": "../secret"}}).json()["result"]
    assert prd_evil["isError"] is True

    # 5. hearparse_list_items: carries [alias]/path:line, repo_aliases, history_ref, offset_sec
    req_me = _rpc(
        client,
        "tools/call",
        {"name": "hearparse_list_items", "arguments": {"category": "requirement", "owner_type": "me"}},
    ).json()["result"]["structuredContent"]
    assert req_me["total"] == 1
    it = req_me["items"][0]
    assert it["id"] == "r1"
    assert it["related_files"] == ["[web-admin]/src/api/order.ts:1"]
    assert it["repo_aliases"] == ["web-admin"]
    assert len(it["source_entries"]) == 2
    assert it["source_entries"][0]["offset_sec"] is None
    assert it["source_entries"][0]["offset_label"] == ""
    assert it["source_entries"][1]["offset_sec"] == 262
    assert it["source_entries"][1]["offset_label"] == "04:22"

    conflicts = _rpc(
        client,
        "tools/call",
        {"name": "hearparse_list_items", "arguments": {"category": "conflict"}},
    ).json()["result"]["structuredContent"]
    assert conflicts["total"] == 1
    c0 = conflicts["items"][0]
    assert c0["conflict_type"] == "history_rejected"
    assert c0["history_ref"]["archive_id"] == past_aid
    assert c0["history_ref"]["meeting_title"] == "优惠券架构评审"

    # 6. hearparse_get_transcript (by entry_ids and by keyword)
    tx_by_id = _rpc(
        client,
        "tools/call",
        {"name": "hearparse_get_transcript", "arguments": {"entry_ids": [2]}},
    ).json()["result"]["structuredContent"]
    assert tx_by_id["returned"] == 1
    assert tx_by_id["entries"][0]["offset_sec"] == 262
    assert tx_by_id["entries"][0]["offset_label"] == "04:22"

    tx_by_kw = _rpc(
        client,
        "tools/call",
        {"name": "hearparse_get_transcript", "arguments": {"keyword": "优惠券"}},
    ).json()["result"]["structuredContent"]
    assert tx_by_kw["returned"] == 1
    assert tx_by_kw["entries"][0]["id"] == 2

    # 7. hearparse_search_history
    hist = _rpc(
        client,
        "tools/call",
        {"name": "hearparse_search_history", "arguments": {"query": "优惠券分摊"}},
    ).json()["result"]["structuredContent"]
    assert len(hist["matched_archives"]) == 1
    assert hist["matched_archives"][0]["archive_id"] == past_aid
    assert any(d["kind"] == "rejected" and "实时同步计算" in d["summary"] for d in hist["matched_decisions"])

    # 8. resources/list & resources/read
    r_res_list = _rpc(client, "resources/list").json()["result"]["resources"]
    uris = {r["uri"] for r in r_res_list}
    assert "hearparse://prd/current" in uris
    assert "hearparse://memory/ledger" in uris

    r_res_read = _rpc(client, "resources/read", {"uri": "hearparse://prd/current"}).json()["result"]
    assert r_res_read["contents"][0]["mimeType"] == "text/markdown"
    assert "[web-admin]/src/api/order.ts:1" in r_res_read["contents"][0]["text"]


def test_mcp_security_dns_rebinding_origin_toggle_and_token(
    monkeypatch,
    tmp_path: Path,
    tmp_data_dir: Path,
) -> None:
    # 1. Direct unit checks on security guard
    assert validate_mcp_request_security(
        enabled=True,
        client_host="127.0.0.1",
        host_header="127.0.0.1:8765",
        origin_header=None,
    )[0] == 200
    assert validate_mcp_request_security(
        enabled=True,
        client_host="127.0.0.1",
        host_header="localhost:8765",
        origin_header="http://localhost:8765",
    )[0] == 200
    # Non-loopback client IP -> 403
    assert validate_mcp_request_security(
        enabled=True,
        client_host="192.168.1.42",
        host_header="127.0.0.1:8765",
    )[0] == 403
    # DNS Rebinding external Host header -> 403
    assert validate_mcp_request_security(
        enabled=True,
        client_host="127.0.0.1",
        host_header="attacker.evil.com:8765",
    )[0] == 403
    # Cross-origin browser Origin -> 403
    assert validate_mcp_request_security(
        enabled=True,
        client_host="127.0.0.1",
        host_header="127.0.0.1:8765",
        origin_header="https://evil.com",
    )[0] == 403
    assert validate_mcp_request_security(
        enabled=True,
        client_host="127.0.0.1",
        host_header="127.0.0.1:8765",
        origin_header="http://localhost.evil.com",
    )[0] == 403

    # 2. HTTP integration checks via TestClient
    ws = tmp_path / "sec-ws"
    ws.mkdir()
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(ws))
    monkeypatch.setattr(server, "workspace_mgr", mgr)
    client = TestClient(server.app)

    # DNS Rebinding Host header over HTTP -> 403
    r_bad_host = _rpc(client, "ping", headers={"Host": "rebind.evil.com:8765"})
    assert r_bad_host.status_code == 403

    # External Origin header over HTTP -> 403
    r_bad_origin = _rpc(client, "ping", headers={"Origin": "https://evil.example"})
    assert r_bad_origin.status_code == 403

    # Generate Bearer Token via /api/mcp/config -> missing/wrong token returns 401, valid token returns 200
    r_gen = client.post("/api/mcp/config", json={"action": "generate_token"})
    assert r_gen.status_code == 200
    tok = r_gen.json()["token"]
    assert tok.startswith("hp_mcp_")

    assert _rpc(client, "ping").status_code == 401
    assert _rpc(client, "ping", headers={"Authorization": "Bearer wrong-token"}).status_code == 401
    assert _rpc(client, "ping", headers={"Authorization": f"Bearer {tok}"}).status_code == 200

    # Disable MCP via /api/mcp/config -> 403 even with valid token
    r_off = client.post("/api/mcp/config", json={"enabled": False})
    assert r_off.status_code == 200
    assert _rpc(client, "ping", headers={"Authorization": f"Bearer {tok}"}).status_code == 403
    assert client.get("/mcp", headers={"Authorization": f"Bearer {tok}"}).status_code == 403

    # Re-enable and clear token -> back to passwordless local loopback
    assert client.post("/api/mcp/config", json={"enabled": True, "action": "clear_token"}).status_code == 200
    assert _rpc(client, "ping").status_code == 200


def test_mcp_stdio_bridge_utf8_eof_and_unreachable_graceful_error() -> None:
    # 1. Newline-delimited UTF-8 roundtrip + notification suppression + immediate EOF exit
    req1 = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "中文客户端"}}}, ensure_ascii=False)
    notif = json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})
    req2 = json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    stdin_buf = io.StringIO(f"{req1}\n{notif}\n{req2}\n")
    stdout_buf = io.StringIO()

    seen_calls: List[str] = []

    def fake_forward(_urls, body_bytes: bytes, _token: str, _timeout: float):
        obj = json.loads(body_bytes.decode("utf-8"))
        seen_calls.append(obj["method"])
        if obj["method"] == "notifications/initialized":
            return None, None
        return json.dumps({"jsonrpc": "2.0", "id": obj["id"], "result": {"echo": obj["method"], "zh": "听析正常"}}, ensure_ascii=False).encode("utf-8"), None

    rc = run_mcp_stdio(["--url", "http://127.0.0.1:8765/mcp"], stdin_stream=stdin_buf, stdout_stream=stdout_buf, forward_fn=fake_forward)
    assert rc == 0
    assert seen_calls == ["initialize", "notifications/initialized", "tools/list"]
    out_lines = [ln for ln in stdout_buf.getvalue().splitlines() if ln.strip()]
    assert len(out_lines) == 2
    assert json.loads(out_lines[0])["result"]["zh"] == "听析正常"
    assert json.loads(out_lines[1])["id"] == 2

    # 2. Content-Length framing support with back-to-back multi-byte UTF-8 Chinese frames (text & binary)
    p1 = json.dumps({"jsonrpc": "2.0", "id": 7, "method": "initialize", "params": {"note": "中文多字节帧校验"}}, ensure_ascii=False)
    p2 = json.dumps({"jsonrpc": "2.0", "id": 8, "method": "ping", "params": {"tag": "第二帧"}}, ensure_ascii=False)
    raw_frames = (
        f"Content-Length: {len(p1.encode('utf-8'))}\r\n\r\n{p1}"
        f"Content-Length: {len(p2.encode('utf-8'))}\r\n\r\n{p2}"
    )
    framed_in = io.StringIO(raw_frames)
    framed_out = io.StringIO()
    rc2 = run_mcp_stdio(["--url", "http://127.0.0.1:8765/mcp"], stdin_stream=framed_in, stdout_stream=framed_out, forward_fn=fake_forward)
    assert rc2 == 0
    raw_framed = framed_out.getvalue()
    assert raw_framed.count("Content-Length:") == 2
    assert '"id":7' in raw_framed and '"id":8' in raw_framed

    bin_in = io.BytesIO(raw_frames.encode("utf-8"))
    bin_out = io.BytesIO()
    rc2_bin = run_mcp_stdio(["--url", "http://127.0.0.1:8765/mcp"], stdin_stream=bin_in, stdout_stream=bin_out, forward_fn=fake_forward)
    assert rc2_bin == 0
    bin_decoded = bin_out.getvalue().decode("utf-8")
    assert bin_decoded.count("Content-Length:") == 2
    assert '"id":7' in bin_decoded and '"id":8' in bin_decoded and "听析正常" in bin_decoded

    # 3. Real subprocess against an unreachable local port: returns clear JSON-RPC error, zero stray stdout, exits cleanly on EOF
    repo_root = Path(__file__).resolve().parent.parent
    proc = subprocess.run(
        [sys.executable, str(repo_root / "desktop" / "mcp_cli.py"), "--url", "http://127.0.0.1:1/mcp", "--timeout", "1"],
        input=(json.dumps({"jsonrpc": "2.0", "id": 99, "method": "initialize", "params": {"note": "中文测试"}}, ensure_ascii=False) + "\n").encode("utf-8"),
        capture_output=True,
        timeout=10,
    )
    assert proc.returncode == 0
    stdout_text = proc.stdout.decode("utf-8")
    lines = [ln for ln in stdout_text.splitlines() if ln.strip()]
    assert len(lines) == 1
    err_obj = json.loads(lines[0])
    assert err_obj["jsonrpc"] == "2.0"
    assert err_obj["id"] == 99
    assert err_obj["error"]["code"] == -32001
    assert "听析" in err_obj["error"]["message"]
