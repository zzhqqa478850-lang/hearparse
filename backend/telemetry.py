"""Privacy-first, opt-out anonymous active-user telemetry for 听析 (HearParse).

Design principles:
- **Zero PII & zero content**: Never transmits audio, transcripts, workspace
  paths, source code, user names/aliases/roles, API keys, hostnames, or
  hardware serials/MAC addresses.
- **Random install ID**: A single random UUIDv4 stored in the user's writable
  `config.json` (`telemetry_install_id`), rotatable anytime from Settings.
- **Minimal cadence**: At most 1 `app_start` ping and 1 `meeting_start` ping
  per local calendar day (`YYYY-MM-DD`).
- **Offline safe**: Strict 3.0s timeout on a background task; all network, DNS,
  TLS, or proxy failures are swallowed silently so offline startup is never
  delayed or interrupted.
- **Disabled until configured**: When `DEFAULT_TELEMETRY_ENDPOINT` and env
  `HEARPARSE_TELEMETRY_URL` are both empty, sends zero network requests.
"""
from __future__ import annotations

import asyncio
import logging
import os
import platform
import uuid
from datetime import date, datetime
from typing import Any, Dict, Optional
from urllib.parse import urlparse

import httpx

from backend.paths import get_platform_key, get_version, is_frozen

logger = logging.getLogger("hearparse.telemetry")

# Fill in your deployed Cloudflare Worker URL before running `scripts/build_windows.ps1`,
# e.g. "https://hearparse-stats.<your-subdomain>.workers.dev" (or leave empty to stay 100% offline).
DEFAULT_TELEMETRY_ENDPOINT = ""

PING_TIMEOUT_SEC = 3.0
STARTUP_DELAY_SEC = 4.0


def _today_str() -> str:
    return date.today().strftime("%Y-%m-%d")


def _safe_os_label() -> str:
    sys_name = platform.system() or "Unknown"
    rel = platform.release() or ""
    if sys_name == "Windows":
        try:
            ver = platform.version()
            build = int(ver.split(".")[-1]) if ver and ver.split(".")[-1].isdigit() else 0
            if rel == "10" and build >= 22000:
                rel = "11"
        except Exception:
            pass
    label = f"{sys_name}-{rel}".strip("-")
    return label[:32]


def resolve_telemetry_endpoint() -> str:
    env_url = os.environ.get("HEARPARSE_TELEMETRY_URL", "").strip()
    raw = env_url or DEFAULT_TELEMETRY_ENDPOINT.strip()
    if not raw:
        return ""
    raw = raw.rstrip("/")
    if not (raw.startswith("https://") or raw.startswith("http://127.0.0.1") or raw.startswith("http://localhost")):
        logger.warning("Ignoring non-HTTPS telemetry endpoint: %s", raw)
        return ""
    if raw.lower().endswith("/ping"):
        return raw
    return raw + "/ping"


class TelemetryClient:
    """Rate-limited, fire-and-forget anonymous telemetry sender."""

    def __init__(self, workspace_mgr: Any) -> None:
        self._ws_mgr = workspace_mgr
        self._lock = asyncio.Lock()
        self._last_status: str = "idle"  # idle | unconfigured | disabled | sent | skipped_today | error
        self._last_detail: str = ""
        self._last_attempt_at: str = ""
        self._pending_tasks: set[asyncio.Task[Any]] = set()

    def ensure_install_id(self) -> str:
        existing = str(self._ws_mgr.config.get("telemetry_install_id", "") or "").strip()
        if existing:
            try:
                uuid.UUID(existing, version=4)
                return existing
            except ValueError:
                pass
        new_id = str(uuid.uuid4())
        self._ws_mgr.config["telemetry_install_id"] = new_id
        self._ws_mgr.save_config()
        return new_id

    def reset_install_id(self) -> str:
        new_id = str(uuid.uuid4())
        self._ws_mgr.config["telemetry_install_id"] = new_id
        self._ws_mgr.config["telemetry_last_ping_date"] = ""
        self._ws_mgr.config["telemetry_last_meeting_date"] = ""
        self._ws_mgr.save_config()
        self._last_status = "idle"
        self._last_detail = "已生成新的随机匿名 ID"
        return new_id

    @property
    def enabled(self) -> bool:
        return bool(self._ws_mgr.config.get("telemetry_enabled", True))

    def build_payload(self, event: str = "app_start", ai_engine: str = "") -> Dict[str, Any]:
        cfg = self._ws_mgr.config
        ev = event if event in ("app_start", "meeting_start") else "app_start"
        mode = str(cfg.get("ai_mode", "auto") or "auto").strip().lower()
        if mode not in ("auto", "cli", "api", "manual"):
            mode = "auto"
        eng = (ai_engine or "").strip().lower()
        if eng not in ("cli", "api", "external", "none"):
            eng = "none"
        asr_eng = str(cfg.get("asr_engine", "sherpa-onnx") or "sherpa-onnx").strip().lower()
        asr_model = (
            str(cfg.get("local_model", "sensevoice") or "sensevoice").strip().lower()
            if asr_eng == "sherpa-onnx"
            else "gemini"
        )
        return {
            "install_id": self.ensure_install_id(),
            "event": ev,
            "app_version": get_version()[:24],
            "platform": get_platform_key(),
            "os_version": _safe_os_label(),
            "arch": (platform.machine() or "unknown")[:20],
            "frozen": bool(is_frozen()),
            "ai_mode": mode,
            "ai_engine": eng,
            "asr_model": asr_model[:24],
        }

    def get_status(self, ai_engine: str = "") -> Dict[str, Any]:
        endpoint = resolve_telemetry_endpoint()
        host = ""
        if endpoint:
            try:
                host = urlparse(endpoint).netloc
            except Exception:
                host = ""
        cfg = self._ws_mgr.config
        today = _today_str()
        last_ping = str(cfg.get("telemetry_last_ping_date", "") or "")
        last_meeting = str(cfg.get("telemetry_last_meeting_date", "") or "")

        if not self.enabled:
            summary = "已关闭 · 客户端不发送任何统计请求"
        elif not endpoint:
            summary = "未配置统计端点 · 当前保持 100% 离线零联网"
        elif last_ping == today:
            summary = f"今日已发送匿名心跳（目标：{host}）"
        elif self._last_status == "error":
            summary = f"已开启（上次静默超时/离线，不影响使用）"
        else:
            summary = f"已开启 · 每日最多发送 1 次（目标：{host}）"

        return {
            "enabled": self.enabled,
            "configured": bool(endpoint),
            "endpoint_host": host,
            "last_ping_date": last_ping,
            "last_meeting_date": last_meeting,
            "last_status": self._last_status,
            "last_attempt_at": self._last_attempt_at,
            "summary": summary,
            "sample_payload": self.build_payload("app_start", ai_engine=ai_engine),
        }

    async def send_event(
        self,
        event: str = "app_start",
        *,
        ai_engine: str = "",
        force: bool = False,
        delay_sec: float = 0.0,
    ) -> Dict[str, Any]:
        if delay_sec > 0:
            await asyncio.sleep(delay_sec)

        if not self.enabled:
            self._last_status = "disabled"
            return {"sent": False, "reason": "disabled"}

        endpoint = resolve_telemetry_endpoint()
        if not endpoint:
            self._last_status = "unconfigured"
            return {"sent": False, "reason": "unconfigured"}

        ev = event if event in ("app_start", "meeting_start") else "app_start"
        date_key = "telemetry_last_meeting_date" if ev == "meeting_start" else "telemetry_last_ping_date"
        today = _today_str()

        async with self._lock:
            if not force and str(self._ws_mgr.config.get(date_key, "") or "") == today:
                self._last_status = "skipped_today"
                return {"sent": False, "reason": "already_sent_today"}

            payload = self.build_payload(ev, ai_engine=ai_engine)
            self._last_attempt_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            is_local = endpoint.startswith(("http://127.0.0.1", "http://localhost"))
            try:
                async with httpx.AsyncClient(timeout=PING_TIMEOUT_SEC, trust_env=not is_local) as client:
                    resp = await client.post(
                        endpoint,
                        json=payload,
                        headers={
                            "Content-Type": "application/json",
                            "User-Agent": f"HearParse/{payload['app_version']}",
                        },
                    )
                if 200 <= resp.status_code < 300:
                    self._ws_mgr.config[date_key] = today
                    self._ws_mgr.save_config()
                    self._last_status = "sent"
                    self._last_detail = f"HTTP {resp.status_code}"
                    return {"sent": True, "status_code": resp.status_code, "event": ev}
                self._last_status = "error"
                self._last_detail = f"HTTP {resp.status_code}"
                logger.debug("Telemetry ping (%s) returned HTTP %d", ev, resp.status_code)
                return {"sent": False, "reason": f"http_{resp.status_code}"}
            except Exception as exc:
                self._last_status = "error"
                self._last_detail = str(exc)[:120]
                logger.debug("Telemetry ping (%s) skipped offline: %s", ev, exc)
                return {"sent": False, "reason": "network_error"}

    def _track_task(self, task: asyncio.Task[Any]) -> None:
        self._pending_tasks.add(task)
        task.add_done_callback(self._pending_tasks.discard)

    def schedule_startup_ping(self, ai_engine: str = "") -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(
            self.send_event("app_start", ai_engine=ai_engine, delay_sec=STARTUP_DELAY_SEC),
            name="telemetry-startup",
        )
        self._track_task(task)

    def schedule_meeting_ping(self, ai_engine: str = "") -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        task = loop.create_task(
            self.send_event("meeting_start", ai_engine=ai_engine, delay_sec=0.0),
            name="telemetry-meeting",
        )
        self._track_task(task)

    async def shutdown(self) -> None:
        for task in list(self._pending_tasks):
            if not task.done():
                task.cancel()
        if self._pending_tasks:
            await asyncio.gather(*list(self._pending_tasks), return_exceptions=True)
        self._pending_tasks.clear()
