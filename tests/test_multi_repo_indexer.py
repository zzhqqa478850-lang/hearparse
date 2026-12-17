from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Tuple

import pytest
from fastapi.testclient import TestClient

from backend import ide_launcher, server
from backend.repo_indexer import (
    MULTI_REPO_HOTWORDS_LIMIT,
    linked_index_file_path,
    sync_multi_repo_index,
)
from backend.workspace_sync import WorkspaceSyncManager, _workspace_config_key
from backend.workspace_tools import (
    _safe_resolve_repo,
    execute_readonly_tool,
    list_dir,
    parse_file_reference,
    parse_repo_file_reference,
    read_file,
    read_file_structured,
    sanitize_repo_alias,
    search_code,
    validate_repo_alias,
)


def _snapshot_tree(root: Path) -> set[str]:
    items: set[str] = set()
    for p in root.rglob("*"):
        items.add(p.relative_to(root).as_posix())
    return items


def _make_multi_repo_fixture(tmp_path: Path) -> Tuple[Path, Path, Path]:
    main_ws = tmp_path / "order-backend"
    (main_ws / "backend").mkdir(parents=True)
    (main_ws / "backend" / "order_service.py").write_text(
        "class OrderLedgerService:\n"
        "    __tablename__ = 't_order_ledger'\n"
        "    def create_order_settlement(self, order_id: str):\n"
        "        return {'order_id': order_id, 'status': 'settled'}\n",
        encoding="utf-8",
    )
    (main_ws / "backend" / "routes.py").write_text(
        "@app.post('/api/orders/settlement')\n"
        "def post_order_settlement():\n"
        "    return {'ok': True}\n",
        encoding="utf-8",
    )

    web_admin = tmp_path / "order-web-admin"
    (web_admin / "src" / "api").mkdir(parents=True)
    (web_admin / "src" / "api" / "order.ts").write_text(
        "export interface OrderCheckoutPayload {\n"
        "  orderId: string;\n"
        "  couponCode?: string;\n"
        "}\n"
        "export async function submitOrderSettlement(payload: OrderCheckoutPayload) {\n"
        "  return fetch('/api/orders/settlement', { method: 'POST', body: JSON.stringify(payload) });\n"
        "}\n",
        encoding="utf-8",
    )
    (web_admin / ".env").write_text("VITE_SECRET=do-not-leak\n", encoding="utf-8")

    proto_common = tmp_path / "proto-common"
    (proto_common / "proto").mkdir(parents=True)
    (proto_common / "proto" / "coupon.proto").write_text(
        "syntax = \"proto3\";\n"
        "message CouponAllocationPacket {\n"
        "  string coupon_batch_id = 1;\n"
        "  int64 discount_cents = 2;\n"
        "}\n"
        "service CouponDispatchGateway {}\n",
        encoding="utf-8",
    )

    return main_ws, web_admin, proto_common


def test_alias_validation_and_repo_file_reference_parsing() -> None:
    assert validate_repo_alias("web-admin") == "web-admin"
    assert validate_repo_alias("proto_common") == "proto_common"
    assert validate_repo_alias("v2.api") == "v2.api"
    assert validate_repo_alias("前端仓库") == "前端仓库"

    for bad in ("", "   ", "a/b", "a\\b", "..", "a..b", "[web]", "web]", "a b", "main", "*", ".", "foo:bar"):
        with pytest.raises(ValueError):
            validate_repo_alias(bad)

    assert sanitize_repo_alias("my/[weird]\\..repo name") == "my-weird-repo-name"
    assert sanitize_repo_alias("///...") == "repo"

    # Backward-compatible 3-tuple parse_file_reference
    assert parse_file_reference("backend/order.py:128-140") == ("backend/order.py", 128, 140)
    assert parse_file_reference("[web-admin]/src/api/order.ts:42") == ("[web-admin]/src/api/order.ts", 42, 42)

    # Multi-repo 4-tuple parse_repo_file_reference
    assert parse_repo_file_reference("[web-admin]/src/api/order.ts:42-60") == (
        "web-admin",
        "src/api/order.ts",
        42,
        60,
    )
    assert parse_repo_file_reference("backend/order.py#L10-L20") == (
        None,
        "backend/order.py",
        10,
        20,
    )


def test_linked_repo_zero_writes_and_incremental_performance(tmp_path: Path) -> None:
    main_ws, web_admin, proto_common = _make_multi_repo_fixture(tmp_path)

    # Populate ~120 extra source files across repos to exercise realistic multi-repo incremental refresh
    for i in range(60):
        (web_admin / "src" / f"comp_{i:03d}.ts").write_text(
            f"export class AdminWidget{i:03d} {{ render() {{ return {i}; }} }}\n",
            encoding="utf-8",
        )
        (proto_common / "proto" / f"msg_{i:03d}.proto").write_text(
            f"message CommonEvent{i:03d} {{ string trace_id = 1; }}\n",
            encoding="utf-8",
        )

    before_web = _snapshot_tree(web_admin)
    before_proto = _snapshot_tree(proto_common)

    linked = [
        {"alias": "web-admin", "path": str(web_admin), "enabled": True},
        {"alias": "proto-common", "path": str(proto_common), "enabled": True},
    ]

    first = sync_multi_repo_index(main_ws, linked, force_rebuild=True)
    assert first["ready"] is True
    assert first["linked_repo_count"] == 2
    assert len(first["summary_text"]) <= 12000
    assert "### Repo: [web-admin]" in first["summary_text"]
    assert "### Repo: [proto-common]" in first["summary_text"]
    assert "[web-admin]/src/api/order.ts" in first["summary_text"]
    assert "[proto-common]/proto/coupon.proto" in first["summary_text"]

    # Zero-write redline: linked repositories MUST remain completely untouched
    assert _snapshot_tree(web_admin) == before_web
    assert _snapshot_tree(proto_common) == before_proto
    assert not (web_admin / ".meeting-copilot").exists()
    assert not (proto_common / ".meeting-copilot").exists()

    # Linked index JSON caches MUST live under `<main_workspace>/.meeting-copilot/linked_indexes/`
    idx_web = linked_index_file_path(main_ws, "web-admin", web_admin)
    idx_proto = linked_index_file_path(main_ws, "proto-common", proto_common)
    assert idx_web.is_file()
    assert idx_proto.is_file()

    # Secondary incremental refresh MUST be fast (< 1.5s) and hit cache
    t0 = time.monotonic()
    second = sync_multi_repo_index(main_ws, linked, force_rebuild=False)
    elapsed = time.monotonic() - t0
    assert elapsed < 1.5, f"Multi-repo incremental refresh took {elapsed:.3f}s (expected < 1.5s)"
    assert second["stats"]["incremental_hit"] is True
    assert second["stats"]["added"] == 0
    assert second["stats"]["updated"] == 0
    assert _snapshot_tree(web_admin) == before_web
    assert _snapshot_tree(proto_common) == before_proto


def test_cross_repo_hotwords_merge_and_muted_control(tmp_path: Path, tmp_data_dir: Path) -> None:
    main_ws, web_admin, proto_common = _make_multi_repo_fixture(tmp_path)
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(main_ws))
    mgr.add_linked_repo(str(web_admin), alias="web-admin")
    mgr.add_linked_repo(str(proto_common), alias="proto-common")

    _, hw = mgr.refresh_workspace_index(force_rebuild=True)
    auto_lower = {t.lower() for t in hw["auto"]}
    assert len(hw["auto"]) <= MULTI_REPO_HOTWORDS_LIMIT
    assert "t_order_ledger" in auto_lower or "orderledgerservice" in auto_lower
    assert "ordercheckoutpayload" in auto_lower
    assert "couponallocationpacket" in auto_lower or "coupondispatchgateway" in auto_lower

    # Main workspace muted list filters out cross-repo auto hotwords as well
    hw_muted = mgr.set_workspace_hotwords(mute_term="OrderCheckoutPayload")
    assert "ordercheckoutpayload" not in {t.lower() for t in hw_muted["auto"]}
    assert "ordercheckoutpayload" not in {t.lower() for t in hw_muted["effective"]}

    # Disabling a linked repo excludes its hotwords on next refresh
    mgr.toggle_linked_repo("proto-common", False)
    _, hw_after_disable = mgr.refresh_workspace_index(force_rebuild=False)
    after_lower = {t.lower() for t in hw_after_disable["auto"]}
    assert "couponallocationpacket" not in after_lower
    assert "coupondispatchgateway" not in after_lower


def test_workspace_linked_repos_config_dedup_self_rejection_and_key_norm(
    tmp_path: Path,
    tmp_data_dir: Path,
) -> None:
    main_ws, web_admin, proto_common = _make_multi_repo_fixture(tmp_path)
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(main_ws))

    # Reject adding main workspace itself (even via different slash/case variant)
    alt_main = str(main_ws).replace("\\", "/")
    if sys.platform == "win32":
        alt_main = alt_main.upper()
    with pytest.raises(ValueError, match="主工作区"):
        mgr.add_linked_repo(alt_main, alias="self-copy")

    # Add web-admin cleanly
    mgr.add_linked_repo(str(web_admin), alias="web-admin")

    # Reject duplicate path (even with different slash/case variant)
    alt_web = str(web_admin).replace("\\", "/")
    if sys.platform == "win32":
        alt_web = alt_web.upper()
    with pytest.raises(ValueError, match="重复"):
        mgr.add_linked_repo(alt_web, alias="web-admin-2")

    # Reject duplicate alias (case-insensitive)
    with pytest.raises(ValueError, match="重复"):
        mgr.add_linked_repo(str(proto_common), alias="WEB-ADMIN")

    # Reject illegal alias characters
    for bad_alias in ("a/b", "a\\b", "../escape", "[proto]", "proto]"):
        with pytest.raises(ValueError):
            mgr.add_linked_repo(str(proto_common), alias=bad_alias)

    # Config key matches `_workspace_config_key` (consistent with workspace_hotwords)
    saved_map = mgr.config["workspace_linked_repos"]
    assert _workspace_config_key(main_ws) in saved_map

    # Reload manager using alternate casing/slash main workspace path -> linked repos preserved
    mgr2 = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr2.select_workspace(alt_main)
    loaded = mgr2.get_linked_repos()
    assert len(loaded) == 1
    assert loaded[0]["alias"] == "web-admin"


def test_cross_repo_tools_and_sandbox_security(tmp_path: Path) -> None:
    main_ws, web_admin, proto_common = _make_multi_repo_fixture(tmp_path)
    outside = tmp_path / "outside_secret.txt"
    outside.write_text("TOP_SECRET_DATA", encoding="utf-8")

    linked = [
        {"alias": "web-admin", "path": str(web_admin), "enabled": True},
        {"alias": "proto-common", "path": str(proto_common), "enabled": False},
    ]

    # 1. Valid cross-repo read_file & list_dir & search_code(repo="*")
    res_read = read_file(main_ws, "[web-admin]/src/api/order.ts", 1, 10, linked_repos=linked)
    assert "FILE: [web-admin]/src/api/order.ts" in res_read
    assert "OrderCheckoutPayload" in res_read

    res_list = list_dir(main_ws, "[web-admin]/src", depth=2, linked_repos=linked)
    assert "[web-admin]/src/api/order.ts" in res_list

    res_list_all = list_dir(main_ws, ".", depth=2, linked_repos=linked, repo="*")
    assert "### Repo: [main]" in res_list_all
    assert "### Repo: [web-admin]" in res_list_all
    assert "### Repo: [proto-common]" not in res_list_all  # disabled

    res_search = execute_readonly_tool(
        main_ws,
        "search_code",
        {"query": "/api/orders/settlement", "repo": "*"},
        linked_repos=linked,
    )
    assert "backend/routes.py:1:" in res_search
    assert "[web-admin]/src/api/order.ts:6:" in res_search

    # 2. Structured preview for linked repo carries repo_alias and prefixed path
    preview = read_file_structured(main_ws, "[web-admin]/src/api/order.ts:5", linked_repos=linked)
    assert preview["ok"] is True
    assert preview["repo_alias"] == "web-admin"
    assert preview["rel_path"] == "src/api/order.ts"
    assert preview["path"] == "[web-admin]/src/api/order.ts"
    assert preview["highlight_start"] == 5

    # 3. Sandbox blocks: unknown alias, disabled alias, illegal alias, .. traversal, absolute escape, sensitive file
    for bad_ref in (
        "[ghost]/src/api/order.ts",
        "[proto-common]/proto/coupon.proto",
        "[../evil]/a.txt",
        "[a/b]/a.txt",
        "[]/a.txt",
        "[web-admin]/../outside_secret.txt",
        f"[web-admin]/{outside.resolve().as_posix()}",
    ):
        with pytest.raises(PermissionError):
            _safe_resolve_repo(main_ws, linked, bad_ref)
        with pytest.raises(PermissionError):
            read_file_structured(main_ws, bad_ref, linked_repos=linked)
        assert read_file(main_ws, bad_ref, linked_repos=linked).startswith("ERROR:")

    # Sensitive file inside linked repo blocked
    with pytest.raises(PermissionError, match="敏感文件"):
        read_file_structured(main_ws, "[web-admin]/.env", linked_repos=linked)

    # 4. Symlink / NTFS junction escape inside linked repo -> blocked
    escape_dir = tmp_path / "external_vault"
    escape_dir.mkdir()
    (escape_dir / "vault.txt").write_text("vault-secret", encoding="utf-8")
    link_path = web_admin / "escape_dir"
    created = False
    try:
        link_path.symlink_to(escape_dir, target_is_directory=True)
        created = True
    except OSError:
        if sys.platform == "win32":
            res = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link_path), str(escape_dir)],
                capture_output=True,
                text=True,
            )
            created = res.returncode == 0 and link_path.exists()
    if created:
        try:
            with pytest.raises(PermissionError):
                _safe_resolve_repo(main_ws, linked, "[web-admin]/escape_dir/vault.txt")
            with pytest.raises(PermissionError):
                read_file_structured(main_ws, "[web-admin]/escape_dir/vault.txt", linked_repos=linked)
        finally:
            if sys.platform == "win32" and link_path.is_dir() and not link_path.is_symlink():
                os.rmdir(link_path)
            else:
                link_path.unlink(missing_ok=True)


def test_cross_repo_ide_launcher_and_http_api_403_guards(
    monkeypatch,
    tmp_path: Path,
    tmp_data_dir: Path,
) -> None:
    main_ws, web_admin, proto_common = _make_multi_repo_fixture(tmp_path)
    outside = tmp_path / "outside.py"
    outside.write_text("SECRET = 1\n", encoding="utf-8")

    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(main_ws))
    monkeypatch.setattr(server, "workspace_mgr", mgr)

    launched: List[Tuple[List[str], Path]] = []
    monkeypatch.setattr(ide_launcher, "_default_spawn", lambda argv, cwd: launched.append((argv, cwd)))
    monkeypatch.setattr(ide_launcher, "resolve_ide_binary", lambda ide: r"C:\Fake\Code.exe" if ide == "vscode" else "")

    client = TestClient(server.app)

    # 1. Add two linked repos via HTTP API
    r_add1 = client.post(
        "/api/workspace/linked-repos",
        json={"action": "add", "path": str(web_admin), "alias": "web-admin"},
    )
    assert r_add1.status_code == 200
    assert r_add1.json()["ok"] is True
    assert len(r_add1.json()["linked_repos"]) == 1

    r_add2 = client.post(
        "/api/workspace/linked-repos",
        json={"action": "add", "path": str(proto_common), "alias": "proto-common"},
    )
    assert r_add2.status_code == 200
    assert r_add2.json()["index"]["linked_repo_count"] == 2

    # Self-repo / duplicate / illegal alias rejected with HTTP 400
    assert client.post(
        "/api/workspace/linked-repos",
        json={"action": "add", "path": str(main_ws), "alias": "self"},
    ).status_code == 400
    assert client.post(
        "/api/workspace/linked-repos",
        json={"action": "add", "path": str(web_admin), "alias": "dup"},
    ).status_code == 400
    assert client.post(
        "/api/workspace/linked-repos",
        json={"action": "add", "path": str(tmp_path), "alias": "bad/alias"},
    ).status_code == 400

    # 2. Preview linked repo file -> 200
    r_prev = client.get("/api/workspace/file", params={"path": "[web-admin]/src/api/order.ts:5"})
    assert r_prev.status_code == 200
    prev_body = r_prev.json()
    assert prev_body["repo_alias"] == "web-admin"
    assert prev_body["path"] == "[web-admin]/src/api/order.ts"
    assert prev_body["highlight_start"] == 5

    # 3. Open linked repo file in IDE -> 200 with linked repo root as cwd & absolute file path
    r_ide = client.post("/api/workspace/open-in-ide", json={"path": "[web-admin]/src/api/order.ts:6"})
    assert r_ide.status_code == 200
    ide_body = r_ide.json()
    assert ide_body["ok"] is True
    assert ide_body["repo_alias"] == "web-admin"
    assert ide_body["path"] == "[web-admin]/src/api/order.ts"
    assert ide_body["line"] == 6
    assert len(launched) == 1
    argv, cwd = launched[0]
    assert cwd == web_admin.resolve()
    assert argv[0] == r"C:\Fake\Code.exe"
    assert argv[1:] == ["-g", f"{(web_admin / 'src' / 'api' / 'order.ts').resolve()}:6:1"]

    # 4. Disable `proto-common`, then both preview & IDE launch MUST return HTTP 403
    r_off = client.post(
        "/api/workspace/linked-repos",
        json={"action": "toggle", "alias": "proto-common", "enabled": False},
    )
    assert r_off.status_code == 200
    assert client.get("/api/workspace/file", params={"path": "[proto-common]/proto/coupon.proto"}).status_code == 403
    assert client.post("/api/workspace/open-in-ide", json={"path": "[proto-common]/proto/coupon.proto:1"}).status_code == 403

    # 5. Unknown alias & path traversal MUST return HTTP 403
    assert client.get("/api/workspace/file", params={"path": "[unknown]/x.ts"}).status_code == 403
    assert client.get("/api/workspace/file", params={"path": "[web-admin]/../outside.py"}).status_code == 403
    assert client.post("/api/workspace/open-in-ide", json={"path": "[unknown]/x.ts:1"}).status_code == 403
    assert client.post("/api/workspace/open-in-ide", json={"path": "[web-admin]/../outside.py:1"}).status_code == 403

    # 6. Rename & remove lifecycle
    r_ren = client.post(
        "/api/workspace/linked-repos",
        json={"action": "rename", "alias": "web-admin", "new_alias": "admin-fe"},
    )
    assert r_ren.status_code == 200
    assert client.get("/api/workspace/file", params={"path": "[admin-fe]/src/api/order.ts"}).status_code == 200
    assert client.get("/api/workspace/file", params={"path": "[web-admin]/src/api/order.ts"}).status_code == 403

    r_rm = client.post(
        "/api/workspace/linked-repos",
        json={"action": "remove", "alias": "admin-fe"},
    )
    assert r_rm.status_code == 200
    assert client.get("/api/workspace/file", params={"path": "[admin-fe]/src/api/order.ts"}).status_code == 403

    # Verify /api/state exposes linked_repos
    st = client.get("/api/state").json()
    assert "linked_repos" in st
    assert len(st["linked_repos"]) == 1
    assert st["linked_repos"][0]["alias"] == "proto-common"
