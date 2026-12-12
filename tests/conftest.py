from __future__ import annotations

from pathlib import Path

import pytest

from backend.workspace_sync import WorkspaceSyncManager


@pytest.fixture
def tmp_data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "app_data"
    d.mkdir(parents=True, exist_ok=True)
    return d


@pytest.fixture
def sample_workspace(tmp_path: Path) -> Path:
    ws = tmp_path / "demo_repo"
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "README.md").write_text(
        "# OrderHub 订单履约中心\n\n## 核心模块 `RefundService`\n\n### 支付网关 PaymentGateway\n",
        encoding="utf-8",
    )
    (ws / "backend").mkdir()
    (ws / "backend" / "server.py").write_text(
        "from fastapi import FastAPI\n\n"
        "app = FastAPI()\n\n"
        "@app.post('/api/orders/refund')\n"
        "def create_refund(order_id: str):\n"
        "    return {'ok': True, 'order_id': order_id}\n",
        encoding="utf-8",
    )
    (ws / "backend" / "models.py").write_text(
        "class OrderModel:\n"
        "    __tablename__ = 'orders'\n"
        "    id: int\n"
        "    coupon_amount: int\n",
        encoding="utf-8",
    )
    (ws / ".env").write_text("SECRET_KEY=super-secret-value\n", encoding="utf-8")
    (ws / ".env.example").write_text("SECRET_KEY=change-me\n", encoding="utf-8")
    return ws


@pytest.fixture
def ws_mgr(tmp_data_dir: Path, sample_workspace: Path) -> WorkspaceSyncManager:
    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(sample_workspace))
    return mgr
