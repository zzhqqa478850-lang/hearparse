from __future__ import annotations

import json
import os
import time
from pathlib import Path

from backend.repo_indexer import INDEX_FILENAME, RepoIndexer, extract_file_symbols
from backend.workspace_sync import WorkspaceSyncManager
from backend.workspace_tools import build_repo_map, scan_workspace_hotword_candidates


def test_build_repo_map_classifies_key_files_and_skips_ignored(sample_workspace: Path) -> None:
    (sample_workspace / "node_modules" / "pkg").mkdir(parents=True)
    (sample_workspace / "node_modules" / "pkg" / "index.js").write_text("export {}\n", encoding="utf-8")
    (sample_workspace / "__pycache__").mkdir()
    (sample_workspace / "__pycache__" / "server.cpython-312.pyc").write_bytes(b"\x00\x01")
    (sample_workspace / "pyproject.toml").write_text("[project]\nname='orderhub'\n", encoding="utf-8")

    info = build_repo_map(sample_workspace)
    assert info["ready"] is True
    assert info["key_file_count"] >= 2
    assert "backend/models.py" in info["text"]
    assert "pyproject.toml" in info["text"]
    assert "node_modules" not in info["text"]
    assert "__pycache__" not in info["text"]


def test_scan_workspace_hotword_candidates_extracts_readme_and_folder_terms(sample_workspace: Path) -> None:
    (sample_workspace / "billing_engine").mkdir()
    cands = scan_workspace_hotword_candidates(sample_workspace)
    lower = {c.lower() for c in cands}
    assert "billing_engine" in lower
    assert "refundservice" in lower
    assert "paymentgateway" in lower
    assert "backend" not in lower


def test_multilang_symbol_route_and_table_extraction(tmp_path: Path) -> None:
    # Python
    py_f = tmp_path / "orders.py"
    py_f.write_text(
        "class RefundOrder(BaseModel):\n"
        "    __tablename__ = 'refund_orders'\n"
        "    id: int\n\n"
        "@router.post('/api/refunds/apply')\n"
        "async def apply_refund(req):\n"
        "    return req\n",
        encoding="utf-8",
    )
    syms, routes, tables = extract_file_symbols(py_f, "python")
    assert any(s["name"] == "RefundOrder" and s["kind"] == "model" and s["line_start"] == 1 for s in syms)
    assert any(s["name"] == "apply_refund" and s["line_start"] == 6 for s in syms)
    assert any(r["method"] == "POST" and r["path"] == "/api/refunds/apply" and r["line"] == 5 for r in routes)
    assert "refund_orders" in tables

    # TypeScript
    ts_f = tmp_path / "coupon.ts"
    ts_f.write_text(
        "export interface CouponRule { id: string }\n"
        "export class CouponDispatcher {\n"
        "  dispatch() {}\n"
        "}\n"
        "router.get('/api/coupons/:id', handleGet);\n"
        "export const couponTable = pgTable('promo_coupons', {});\n",
        encoding="utf-8",
    )
    syms, routes, tables = extract_file_symbols(ts_f, "typescript")
    assert any(s["name"] == "CouponRule" and s["kind"] == "interface" for s in syms)
    assert any(s["name"] == "CouponDispatcher" and s["kind"] == "class" for s in syms)
    assert any(r["method"] == "GET" and r["path"] == "/api/coupons/:id" for r in routes)
    assert "promo_coupons" in tables

    # Go
    go_f = tmp_path / "settlement.go"
    go_f.write_text(
        "package billing\n"
        "type SettlementBatch struct { ID int }\n"
        "func (s *SettlementBatch) TableName() string { return \"settlement_batches\" }\n"
        "func RegisterRoutes(r *gin.Engine) {\n"
        "    r.POST(\"/api/settlements/run\", runBatch)\n"
        "}\n",
        encoding="utf-8",
    )
    syms, routes, tables = extract_file_symbols(go_f, "go")
    assert any(s["name"] == "SettlementBatch" and s["kind"] == "struct" for s in syms)
    assert any(r["method"] == "POST" and r["path"] == "/api/settlements/run" for r in routes)
    assert "settlement_batches" in tables

    # Java
    java_f = tmp_path / "InvoiceController.java"
    java_f.write_text(
        "@Table(name = \"tax_invoices\")\n"
        "@RequestMapping(\"/api/invoices\")\n"
        "public class InvoiceController {\n"
        "    @GetMapping(\"/{id}\")\n"
        "    public void detail() {}\n"
        "}\n",
        encoding="utf-8",
    )
    syms, routes, tables = extract_file_symbols(java_f, "java")
    assert any(s["name"] == "InvoiceController" for s in syms)
    assert any(r["method"] == "GET" and r["path"] == "/api/invoices/{id}" for r in routes)
    assert "tax_invoices" in tables

    # SQL + Prisma
    sql_f = tmp_path / "init.sql"
    sql_f.write_text("CREATE TABLE IF NOT EXISTS ledger_entries (id BIGINT PRIMARY KEY);\n", encoding="utf-8")
    _, _, sql_tables = extract_file_symbols(sql_f, "sql")
    assert "ledger_entries" in sql_tables

    prisma_f = tmp_path / "schema.prisma"
    prisma_f.write_text("model MerchantAccount {\n  id Int @id\n}\n", encoding="utf-8")
    p_syms, _, p_tables = extract_file_symbols(prisma_f, "prisma")
    assert "MerchantAccount" in p_tables
    assert any(s["name"] == "MerchantAccount" and s["kind"] == "model" for s in p_syms)


def test_repo_indexer_posix_paths_gitignore_and_incremental_changes(tmp_path: Path) -> None:
    ws = tmp_path / "shop_repo"
    ws.mkdir()
    (ws / ".gitignore").write_text(
        "# ignore generated files\n"
        "generated/\n"
        "*.gen.ts\n"
        "tmp_secret.py\n",
        encoding="utf-8",
    )
    (ws / "generated").mkdir()
    (ws / "generated" / "skip.py").write_text("class ShouldIgnore: pass\n", encoding="utf-8")
    (ws / "api.gen.ts").write_text("export class ShouldIgnoreTs {}\n", encoding="utf-8")
    (ws / "tmp_secret.py").write_text("class SecretSkip: pass\n", encoding="utf-8")
    (ws / "services" / "payment").mkdir(parents=True)
    pay_file = ws / "services" / "payment" / "gateway.py"
    pay_file.write_text(
        "class AlipayGateway:\n"
        "    __tablename__ = 'payment_transactions'\n"
        "@app.post('/api/payments/charge')\n"
        "def charge_order():\n"
        "    return True\n",
        encoding="utf-8",
    )

    indexer = RepoIndexer(ws)
    first = indexer.sync()
    assert first["ready"] is True
    assert indexer.index_path.is_file()
    assert indexer.index_path.name == INDEX_FILENAME
    assert not indexer.index_path.with_suffix(".json.tmp").exists()

    # All internal keys and summary_text paths strictly use forward slashes `/`
    for rel_key in first["files"].keys():
        assert "\\" not in rel_key
    assert "\\" not in first["summary_text"]
    assert "services/payment/gateway.py" in first["files"]
    assert "generated/skip.py" not in first["files"]
    assert "api.gen.ts" not in first["files"]
    assert "tmp_secret.py" not in first["files"]
    assert first["stats"]["added"] == 1

    # Second run with no changes: pure incremental cache hit
    second = indexer.sync()
    assert second["stats"]["added"] == 0
    assert second["stats"]["updated"] == 0
    assert second["stats"]["removed"] == 0
    assert second["stats"]["incremental_hit"] is True

    # Add a new file, modify existing file, then delete new file
    new_file = ws / "services" / "coupon" / "engine.ts"
    new_file.parent.mkdir(parents=True)
    new_file.write_text("export class VoucherAllocator {}\n", encoding="utf-8")
    time.sleep(0.02)
    pay_file.write_text(
        "class AlipayGateway:\n"
        "    __tablename__ = 'payment_transactions'\n"
        "class WechatGateway:\n"
        "    pass\n",
        encoding="utf-8",
    )
    os.utime(pay_file, None)

    third = indexer.sync()
    assert third["stats"]["added"] == 1
    assert third["stats"]["updated"] == 1
    assert third["stats"]["removed"] == 0
    assert "services/coupon/engine.ts" in third["files"]
    assert any(s["name"] == "WechatGateway" for s in third["files"]["services/payment/gateway.py"]["symbols"])

    new_file.unlink()
    fourth = indexer.sync()
    assert fourth["stats"]["removed"] == 1
    assert "services/coupon/engine.ts" not in fourth["files"]

    # Check persisted JSON on disk also has forward slashes
    raw_disk = json.loads(indexer.index_path.read_text(encoding="utf-8"))
    assert all("\\" not in k for k in raw_disk["files"])


def test_deep_hotwords_and_per_term_mute_persistence(tmp_data_dir: Path, sample_workspace: Path) -> None:
    (sample_workspace / "schema.sql").write_text(
        "CREATE TABLE loyalty_points_ledger (id INT PRIMARY KEY);\n",
        encoding="utf-8",
    )
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(sample_workspace))
    _, hw = mgr.refresh_workspace_index(force_rebuild=True)

    auto_lower = [t.lower() for t in hw["auto"]]
    assert "loyalty_points_ledger" in auto_lower
    assert "ordermodel" in auto_lower
    assert "loyalty_points_ledger" in [t.lower() for t in hw["effective"]]

    # Mute a single auto-extracted term and verify it leaves `auto`/`effective` and persists
    hw_muted = mgr.set_workspace_hotwords(mute_term="loyalty_points_ledger")
    assert "loyalty_points_ledger" not in [t.lower() for t in hw_muted["auto"]]
    assert "loyalty_points_ledger" not in [t.lower() for t in hw_muted["effective"]]
    assert "loyalty_points_ledger" in [t.lower() for t in hw_muted["muted"]]

    # Reload manager from disk to confirm persistence
    mgr2 = WorkspaceSyncManager(data_dir=tmp_data_dir)
    hw_reloaded = mgr2.get_workspace_hotwords(allow_sync_scan=True)
    assert "loyalty_points_ledger" in [t.lower() for t in hw_reloaded["muted"]]
    assert "loyalty_points_ledger" not in [t.lower() for t in hw_reloaded["effective"]]

    # Unmute restores it cleanly
    hw_restored = mgr2.set_workspace_hotwords(unmute_term="loyalty_points_ledger")
    assert "loyalty_points_ledger" not in [t.lower() for t in hw_restored["muted"]]
    assert "loyalty_points_ledger" in [t.lower() for t in hw_restored["effective"]]


def test_repo_indexer_500_plus_files_incremental_refresh_under_1s(tmp_path: Path) -> None:
    ws = tmp_path / "medium_repo_520"
    ws.mkdir()
    # Generate 520 realistic source files across 13 modules
    for mod_idx in range(13):
        mod_dir = ws / "src" / f"domain_{mod_idx:02d}"
        mod_dir.mkdir(parents=True)
        for f_idx in range(40):
            f = mod_dir / f"service_{f_idx:02d}.py"
            f.write_text(
                f"class Domain{mod_idx}Service{f_idx}:\n"
                f"    __tablename__ = 'tbl_domain_{mod_idx}_{f_idx}'\n"
                f"def handle_action_{mod_idx}_{f_idx}():\n"
                f"    return {f_idx}\n",
                encoding="utf-8",
            )

    indexer = RepoIndexer(ws)
    first = indexer.sync(force_rebuild=True)
    assert first["stats"]["file_count"] == 520

    # Modify 2 files, add 1 file, then measure secondary incremental refresh latency
    changed_1 = ws / "src" / "domain_00" / "service_00.py"
    changed_2 = ws / "src" / "domain_05" / "service_12.py"
    added_1 = ws / "src" / "domain_12" / "extra_handler.py"
    changed_1.write_text("class Domain0Service0Updated:\n    pass\n", encoding="utf-8")
    changed_2.write_text("class Domain5Service12Updated:\n    pass\n", encoding="utf-8")
    added_1.write_text("class ExtraHandler:\n    pass\n", encoding="utf-8")

    t0 = time.monotonic()
    inc = indexer.sync(force_rebuild=False)
    elapsed_sec = time.monotonic() - t0

    assert inc["stats"]["file_count"] == 521
    assert inc["stats"]["added"] == 1
    assert inc["stats"]["updated"] == 2
    assert inc["stats"]["removed"] == 0
    assert elapsed_sec < 1.0, f"Incremental refresh on 521 files took {elapsed_sec:.3f}s (>= 1.0s)"
