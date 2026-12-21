from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import queue
import re
import secrets
import sys
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import unquote

from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# Guard against corrupted Windows registry MIME mappings (e.g. .js -> text/plain)
# that cause Edge WebView2 to reject native ES Modules and render a blank screen.
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("application/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")

from backend.ai_runner import ManagedAIRunner
from backend.antigravity_bridge import AntigravityBridge
from backend.asr_engine import ASREngine, ensure_silero_vad_model, find_silero_vad_model, list_bundled_models
from backend.audio_capture import AudioCaptureManager, SpeechSegment
from backend.extensions import load_optional_extensions
from backend.ide_launcher import detect_installed_ides, open_file_in_ide
from backend.mcp_installer import (
    install_mcp_client,
    reveal_mcp_client_config,
    scan_mcp_clients,
    uninstall_mcp_client,
)
from backend.mcp_server import (
    MCP_TOOLS,
    get_mcp_stdio_command_info,
    handle_mcp_jsonrpc,
    validate_mcp_request_security,
)
from backend.telemetry import TelemetryClient
from backend.paths import (
    APP_DISPLAY_NAME,
    APP_NAME,
    GITHUB_PAGES_LATEST_URL,
    GITHUB_PAGES_URL,
    GITHUB_RELEASES_API_URL,
    GITHUB_RELEASES_URL,
    GITHUB_REPO,
    get_bundle_dir,
    get_frontend_dir,
    get_frontend_html,
    get_icon_ico,
    get_platform_key,
    get_version,
    is_frozen,
    is_newer_version,
    parse_version_tuple,
)
from backend.workspace_sync import WorkspaceSyncManager
from backend.workspace_tools import read_file_structured, sanitize_repo_alias

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("hearparse")

APP_ROOT = get_bundle_dir()
FRONTEND_DIR = get_frontend_dir()
FRONTEND_HTML = get_frontend_html()
APP_ICON_ICO = get_icon_ico()


class _NoCacheStaticFiles(StaticFiles):
    """Serves split frontend CSS/JS assets with strict MIME types and no-cache headers."""

    async def get_response(self, path: str, scope: Any) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            response.headers["Cache-Control"] = "no-cache, must-revalidate"
            lower = path.lower()
            if lower.endswith((".js", ".mjs")):
                response.headers["Content-Type"] = "application/javascript; charset=utf-8"
            elif lower.endswith(".css"):
                response.headers["Content-Type"] = "text/css; charset=utf-8"
        return response

_custom_folder_picker: Optional[Callable[[str], str]] = None
_desktop_activate_token: str = ""
_desktop_activate_cb: Optional[Callable[[], None]] = None
_desktop_hotkey_updater: Optional[Callable[[str], Tuple[bool, str]]] = None
_desktop_update_notifier: Optional[Callable[[Dict[str, Any]], None]] = None
_notified_update_version: str = ""
_hotkey_state: Dict[str, Any] = {
    "supported": False,
    "registered": False,
    "hotkey": "",
    "message": "仅在 Windows 桌面端托盘模式下启用全局热键",
}
_last_watcher_analysis_mtime: float = 0.0
_last_watcher_prd_mtime: float = 0.0
_UPDATE_CACHE_TTL_SEC = 6 * 3600.0
_UPDATE_HTTP_TIMEOUT_SEC = 6.0
_update_cache: Dict[str, Any] = {"ts": 0.0, "data": None}
_RELEASE_TAG_RE = re.compile(r"/releases/tag/([^/?#]+)")


def _safe_release_url(raw_url: str) -> str:
    url = str(raw_url or "").strip()
    allowed_prefixes = (
        f"https://github.com/{GITHUB_REPO}/",
        f"{GITHUB_PAGES_URL.rstrip('/')}/",
    )
    if any(url.startswith(p) for p in allowed_prefixes) or url == GITHUB_PAGES_URL.rstrip("/"):
        return url
    return GITHUB_RELEASES_URL


def _extract_tag_from_release_location(location: str) -> str:
    m = _RELEASE_TAG_RE.search(str(location or "").strip())
    if not m:
        return ""
    return unquote(m.group(1)).strip()


async def _probe_pages_latest(client: Any, current: str) -> Optional[Dict[str, Any]]:
    """Tier 1: Zero-rate-limit static manifest hosted on GitHub Pages CDN."""
    try:
        headers = {
            "Accept": "application/json",
            "Cache-Control": "no-cache",
            "User-Agent": f"{APP_NAME}/{current}",
        }
        resp = await client.get(GITHUB_PAGES_LATEST_URL, headers=headers, follow_redirects=True)
        if resp.status_code != 200:
            return None
        payload = resp.json()
        if not isinstance(payload, dict):
            return None
        raw_ver = str(payload.get("version") or payload.get("tag") or "").strip()
        latest_clean = raw_ver.lstrip("vV")
        if not latest_clean or parse_version_tuple(latest_clean) is None:
            return None
        return {
            "source": "pages",
            "latest_version": latest_clean,
            "release_url": _safe_release_url(
                str(payload.get("release_url") or f"https://github.com/{GITHUB_REPO}/releases/tag/v{latest_clean}")
            ),
            "release_name": str(payload.get("release_name") or f"{APP_DISPLAY_NAME} {APP_NAME} v{latest_clean}").strip()[:80],
            "release_notes": str(payload.get("notes") or "").strip()[:240],
            "published_at": str(payload.get("published_at") or "").strip()[:32],
        }
    except Exception as exc:
        logger.debug("Update probe [pages] skipped: %s", exc)
        return None


async def _probe_github_redirect(client: Any, current: str) -> Optional[Dict[str, Any]]:
    """Tier 2: GitHub web /releases/latest 302 Location header (no REST API rate limit)."""
    headers = {"User-Agent": f"{APP_NAME}/{current}"}
    for method in ("HEAD", "GET"):
        try:
            resp = await client.request(method, GITHUB_RELEASES_URL, headers=headers, follow_redirects=False)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = str(resp.headers.get("location") or "")
                tag = _extract_tag_from_release_location(loc)
                latest_clean = tag.lstrip("vV")
                if latest_clean and parse_version_tuple(latest_clean) is not None:
                    return {
                        "source": "github_redirect",
                        "latest_version": latest_clean,
                        "release_url": _safe_release_url(f"https://github.com/{GITHUB_REPO}/releases/tag/{tag}"),
                        "release_name": f"{APP_DISPLAY_NAME} {APP_NAME} v{latest_clean}",
                        "release_notes": "",
                        "published_at": "",
                    }
        except Exception as exc:
            logger.debug("Update probe [github_redirect %s] skipped: %s", method, exc)
    return None


async def _probe_github_api(client: Any, current: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Tier 3: GitHub REST API fallback (subject to 60 req/hr unauthenticated IP quota)."""
    try:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": f"{APP_NAME}/{current}",
        }
        resp = await client.get(GITHUB_RELEASES_API_URL, headers=headers, follow_redirects=True)
        if resp.status_code == 403:
            body_l = (resp.text or "").lower()
            if "rate limit" in body_l or resp.headers.get("x-ratelimit-remaining") == "0":
                return None, "rate_limited"
            return None, "http_403"
        if resp.status_code != 200:
            return None, f"http_{resp.status_code}"
        payload = resp.json()
        if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
            return None, ""
        tag = str(payload.get("tag_name") or "").strip()
        latest_clean = tag.lstrip("vV")
        if not latest_clean or parse_version_tuple(latest_clean) is None:
            return None, ""
        return (
            {
                "source": "github_api",
                "latest_version": latest_clean,
                "release_url": _safe_release_url(str(payload.get("html_url") or "")),
                "release_name": str(payload.get("name") or tag).strip()[:80],
                "release_notes": "",
                "published_at": str(payload.get("published_at") or "").strip()[:32],
            },
            "",
        )
    except Exception as exc:
        logger.debug("Update probe [github_api] skipped: %s", exc)
        return None, "network_error"


def _pick_newer_release(a: Optional[Dict[str, Any]], b: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if a is None:
        return b
    if b is None:
        return a
    if is_newer_version(str(b.get("latest_version") or ""), str(a.get("latest_version") or "")):
        return b
    return a


async def _fetch_latest_release(force: bool = False) -> Dict[str, Any]:
    global _notified_update_version
    current = get_version()
    dismissed = str(workspace_mgr.config.get("dismissed_update_version", "") or "").strip().lstrip("vV")
    base: Dict[str, Any] = {
        "checked": False,
        "source": "",
        "current_version": current,
        "latest_version": "",
        "has_update": False,
        "dismissed": False,
        "release_url": GITHUB_RELEASES_URL,
        "release_name": "",
        "release_notes": "",
        "published_at": "",
        "checked_at": "",
        "error": "",
    }
    if os.environ.get("HEARPARSE_DISABLE_UPDATE_CHECK", "").strip() in ("1", "true", "TRUE", "yes"):
        return base

    now = time.monotonic()
    cached = _update_cache.get("data")
    if (
        not force
        and isinstance(cached, dict)
        and cached.get("checked")
        and (now - float(_update_cache.get("ts", 0.0))) < _UPDATE_CACHE_TTL_SEC
    ):
        res = dict(cached)
        latest_clean = str(res.get("latest_version") or "").lstrip("vV")
        res["dismissed"] = bool(res.get("has_update") and dismissed and latest_clean == dismissed)
        return res

    last_err = ""
    chosen: Optional[Dict[str, Any]] = None
    try:
        import httpx

        async with httpx.AsyncClient(timeout=_UPDATE_HTTP_TIMEOUT_SEC) as client:
            pages_info = await _probe_pages_latest(client, current)
            chosen = pages_info

            # Probe zero-rate-limit GitHub web redirect if Pages failed, OR when force-checking
            # and Pages hasn't caught up to a freshly published GitHub Release yet.
            need_redirect = (chosen is None) or (
                force and not is_newer_version(str(chosen.get("latest_version") or ""), current)
            )
            if need_redirect:
                redir_info = await _probe_github_redirect(client, current)
                chosen = _pick_newer_release(chosen, redir_info)

            # Only hit rate-limited GitHub REST API if both Pages and web redirect failed.
            if chosen is None:
                api_info, api_err = await _probe_github_api(client, current)
                if api_info is not None:
                    chosen = api_info
                elif api_err:
                    last_err = api_err
    except Exception as exc:
        logger.debug("Update check aborted: %s", exc)
        last_err = "network_error"

    if chosen is None:
        return {**base, "error": last_err or "network_error"}

    latest_clean = str(chosen.get("latest_version") or "").lstrip("vV")
    has_upd = bool(latest_clean and is_newer_version(latest_clean, current))
    is_dismissed = bool(has_upd and dismissed and latest_clean == dismissed)
    result = {
        "checked": True,
        "source": str(chosen.get("source") or ""),
        "current_version": current,
        "latest_version": latest_clean,
        "has_update": has_upd,
        "dismissed": is_dismissed,
        "release_url": _safe_release_url(str(chosen.get("release_url") or "")),
        "release_name": str(chosen.get("release_name") or f"v{latest_clean}").strip()[:80],
        "release_notes": str(chosen.get("release_notes") or "").strip()[:240],
        "published_at": str(chosen.get("published_at") or "").strip()[:32],
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "error": "",
    }
    _update_cache["ts"] = now
    _update_cache["data"] = dict(result)

    if has_upd and not is_dismissed and _desktop_update_notifier is not None and _notified_update_version != latest_clean:
        _notified_update_version = latest_clean
        try:
            _desktop_update_notifier(dict(result))
        except Exception:
            logger.debug("Desktop update notifier failed", exc_info=True)

    try:
        await broadcast({"type": "update_status", "update": result})
    except Exception:
        pass
    return result


def set_update_notifier(notifier: Optional[Callable[[Dict[str, Any]], None]]) -> None:
    """Registers a desktop tray callback invoked once when a newer release is discovered."""
    global _desktop_update_notifier
    _desktop_update_notifier = notifier


def set_folder_picker(picker: Optional[Callable[[str], str]]) -> None:
    """Allows the desktop shell (e.g. pywebview) to inject a native folder dialog."""
    global _custom_folder_picker
    _custom_folder_picker = picker


def set_desktop_activator(token: str, callback: Optional[Callable[[], None]]) -> None:
    """Registers a token-gated callback used by single-instance relaunches."""
    global _desktop_activate_token, _desktop_activate_cb
    _desktop_activate_token = token
    _desktop_activate_cb = callback


def set_hotkey_updater(updater: Optional[Callable[[str], Tuple[bool, str]]]) -> None:
    """Registers the desktop tray global hotkey updater callback."""
    global _desktop_hotkey_updater
    _desktop_hotkey_updater = updater


def set_hotkey_status(supported: bool, registered: bool, hotkey: str, message: str) -> None:
    _hotkey_state.update({
        "supported": bool(supported),
        "registered": bool(registered),
        "hotkey": str(hotkey or ""),
        "message": str(message or ""),
    })


def get_hotkey_status() -> Dict[str, Any]:
    return dict(_hotkey_state)


def _apply_hotkey_setting(hotkey: str) -> Dict[str, Any]:
    hk = (hotkey or "").strip()
    if _desktop_hotkey_updater is None:
        set_hotkey_status(False, False, hk, "当前以浏览器/服务模式运行；启动桌面端后全局热键生效")
        return get_hotkey_status()
    try:
        ok, msg = _desktop_hotkey_updater(hk)
        set_hotkey_status(True, bool(ok and hk), hk, msg)
    except Exception as exc:
        set_hotkey_status(True, False, hk, f"注册热键失败：{exc}")
    return get_hotkey_status()


def _on_ai_runner_event(event: Dict[str, Any]) -> None:
    global _last_watcher_analysis_mtime, _last_watcher_prd_mtime
    cdir = workspace_mgr.copilot_dir
    if cdir and cdir.exists():
        etype = event.get("type")
        if etype == "analysis_updated":
            af = cdir / "analysis.json"
            if af.exists():
                _last_watcher_analysis_mtime = af.stat().st_mtime
        elif etype == "prd_updated":
            pf = cdir / "PRD_draft.md"
            if pf.exists():
                _last_watcher_prd_mtime = pf.stat().st_mtime
    broadcast_threadsafe(event)


workspace_mgr = WorkspaceSyncManager()
asr_engine = ASREngine(on_status_change=lambda st: broadcast_threadsafe({"type": "asr_status", "asr": st}))
bridge = AntigravityBridge()
ai_runner = ManagedAIRunner(workspace_mgr, on_event=_on_ai_runner_event)
telemetry_mgr = TelemetryClient(workspace_mgr)


def _current_ai_engine_tag() -> str:
    st = workspace_mgr.get_agent_status()
    if not st.get("connected"):
        return "none"
    if st.get("managed"):
        eng = str(st.get("engine") or "").strip().lower()
        return eng if eng in ("cli", "api") else "cli"
    return "external"

# Sync settings into ASR engine on startup
asr_engine.configure(
    engine=workspace_mgr.config.get("asr_engine", "sherpa-onnx"),
    local_model=workspace_mgr.config.get("local_model", "sensevoice"),
    use_hf_mirror=bool(workspace_mgr.config.get("use_hf_mirror", True)),
)

# Async event broadcasting
ws_clients: Set[WebSocket] = set()
main_loop: Optional[asyncio.AbstractEventLoop] = None
segment_queue: "queue.Queue[SpeechSegment]" = queue.Queue(maxsize=64)
audio_levels: Dict[str, int] = {"loopback": 0, "mic": 0}


async def broadcast(event: Dict[str, Any]) -> None:
    if not ws_clients:
        return
    dead: List[WebSocket] = []
    for ws in list(ws_clients):
        try:
            await ws.send_json(event)
        except Exception:
            dead.append(ws)
    for ws in dead:
        ws_clients.discard(ws)


def broadcast_threadsafe(event: Dict[str, Any]) -> None:
    if main_loop and main_loop.is_running():
        asyncio.run_coroutine_threadsafe(broadcast(event), main_loop)


def _on_audio_segment(seg: SpeechSegment) -> None:
    # Don't buffer audio segments while model is still downloading/unloaded
    if asr_engine.status != "ready":
        return
    try:
        segment_queue.put_nowait(seg)
    except queue.Full:
        logger.warning("ASR queue full, dropping oldest speech segment")


def _drain_segment_queue(speaker_filter: Optional[str] = None) -> None:
    if speaker_filter is None:
        while True:
            try:
                segment_queue.get_nowait()
            except queue.Empty:
                break
        return
    kept: List[SpeechSegment] = []
    while True:
        try:
            item = segment_queue.get_nowait()
            if item.speaker != speaker_filter:
                kept.append(item)
        except queue.Empty:
            break
    for item in kept:
        try:
            segment_queue.put_nowait(item)
        except queue.Full:
            break


def _on_audio_level(channel: str, level: int) -> None:
    audio_levels[channel] = level
    broadcast_threadsafe({"type": "audio_level", "channel": channel, "level": level})


audio_mgr = AudioCaptureManager(on_segment=_on_audio_segment, on_level=_on_audio_level)

_worker_stop = threading.Event()


def _asr_worker_loop() -> None:
    while not _worker_stop.is_set():
        try:
            seg = segment_queue.get(timeout=0.3)
        except queue.Empty:
            continue

        try:
            # Skip segments belonging to a channel the user just muted
            if seg.speaker == "我" and not audio_mgr.mic_enabled:
                continue
            if seg.speaker in ("对方发言", "飞书语音") and not audio_mgr.loopback_enabled:
                continue

            prev_status = asr_engine.status
            asr_hotwords = (
                workspace_mgr.get_workspace_hotwords(allow_sync_scan=False).get("effective")
                if asr_engine.engine == "gemini"
                else None
            )
            text = asr_engine.transcribe(seg.audio, hotwords=asr_hotwords)
            if asr_engine.status != prev_status:
                broadcast_threadsafe({"type": "asr_status", "asr": asr_engine.get_status()})

            # Re-check after inference in case user muted mid-transcription
            if seg.speaker == "我" and not audio_mgr.mic_enabled:
                continue
            if seg.speaker in ("对方发言", "飞书语音") and not audio_mgr.loopback_enabled:
                continue

            if text:
                entry = workspace_mgr.append_transcript(
                    seg.speaker,
                    text,
                    source="asr",
                    is_me=(seg.speaker == "我"),
                )
                if entry:
                    broadcast_threadsafe({"type": "transcript_entry", "entry": entry})
                    if workspace_mgr.should_auto_trigger():
                        trig = workspace_mgr.trigger_analysis(reason="auto_speech_batch")
                        if main_loop and main_loop.is_running():
                            main_loop.call_soon_threadsafe(ai_runner.notify_trigger, "auto_speech_batch")
                        broadcast_threadsafe({"type": "trigger_sent", "trigger": trig})
        except Exception as exc:
            logger.exception("ASR worker error: %s", exc)
            asr_engine.status = "error"
            asr_engine.status_message = f"语音转写失败: {exc}"
            broadcast_threadsafe({"type": "asr_status", "asr": asr_engine.get_status()})


async def _workspace_watcher_loop() -> None:
    """Watches the selected workspace's analysis.json, PRD_draft.md, and heartbeat for AI updates."""
    global _last_watcher_analysis_mtime, _last_watcher_prd_mtime
    last_agent_status: Dict[str, Any] = {}

    while True:
        try:
            cdir = workspace_mgr.copilot_dir
            if cdir and cdir.exists():
                analysis_file = cdir / "analysis.json"
                prd_file = cdir / "PRD_draft.md"

                if analysis_file.exists():
                    mt = analysis_file.stat().st_mtime
                    if mt != _last_watcher_analysis_mtime:
                        _last_watcher_analysis_mtime = mt
                        await broadcast({"type": "analysis_updated", "analysis": workspace_mgr.get_analysis()})

                if prd_file.exists():
                    mt = prd_file.stat().st_mtime
                    if mt != _last_watcher_prd_mtime:
                        _last_watcher_prd_mtime = mt
                        await broadcast({"type": "prd_updated", "prd_markdown": workspace_mgr.get_prd_markdown()})

                agent_status = workspace_mgr.get_agent_status()
                if (
                    agent_status.get("status") != last_agent_status.get("status")
                    or agent_status.get("connected") != last_agent_status.get("connected")
                    or agent_status.get("agent_name") != last_agent_status.get("agent_name")
                ):
                    last_agent_status = agent_status
                    await broadcast({
                        "type": "agent_status",
                        "agent_status": agent_status,
                        "ai_runner": ai_runner.get_status(),
                    })

                # Also check time-based auto trigger even when speech paused
                if workspace_mgr.should_auto_trigger():
                    trig = workspace_mgr.trigger_analysis(reason="auto_timer")
                    ai_runner.notify_trigger("auto_timer")
                    await broadcast({"type": "trigger_sent", "trigger": trig})
        except Exception as exc:
            logger.debug("Workspace watcher error: %s", exc)

        await asyncio.sleep(1.0)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global main_loop
    main_loop = asyncio.get_running_loop()
    _worker_stop.clear()
    load_optional_extensions(app=app, app_version=get_version())
    asr_thread = threading.Thread(target=_asr_worker_loop, daemon=True, name="asr-worker")
    asr_thread.start()
    watcher_task = asyncio.create_task(_workspace_watcher_loop())
    telemetry_mgr.schedule_startup_ping(ai_engine=_current_ai_engine_tag())
    try:
        yield
    finally:
        _worker_stop.set()
        audio_mgr.stop()
        try:
            workspace_mgr.mark_recording_stopped()
        except Exception:
            pass
        try:
            await telemetry_mgr.shutdown()
        except Exception:
            pass
        try:
            await ai_runner.disconnect(silent=True)
        except Exception:
            pass
        watcher_task.cancel()


app = FastAPI(title="听析 HearParse - 实时会议需求助手", lifespan=lifespan)

if (FRONTEND_DIR / "css").is_dir():
    app.mount("/css", _NoCacheStaticFiles(directory=str(FRONTEND_DIR / "css")), name="frontend-css")
if (FRONTEND_DIR / "js").is_dir():
    app.mount("/js", _NoCacheStaticFiles(directory=str(FRONTEND_DIR / "js")), name="frontend-js")


class WorkspaceSelectReq(BaseModel):
    path: str


class AudioStartReq(BaseModel):
    loopback_enabled: bool = True
    mic_enabled: bool = True
    loopback_device_index: Optional[int] = None
    mic_device_index: Optional[int] = None
    auto_connect_ai: Optional[bool] = None


class AudioChannelsReq(BaseModel):
    loopback_enabled: Optional[bool] = None
    mic_enabled: Optional[bool] = None


class ManualTranscriptReq(BaseModel):
    speaker: str = "手动补充"
    text: str


class SettingsReq(BaseModel):
    asr_engine: Optional[str] = None
    local_model: Optional[str] = None
    use_hf_mirror: Optional[bool] = None
    auto_trigger_enabled: Optional[bool] = None
    my_name: Optional[str] = None
    my_aliases: Optional[str] = None
    my_role: Optional[str] = None
    ai_mode: Optional[str] = None
    ai_auto_connect: Optional[bool] = None
    ai_cli_provider: Optional[str] = None
    ai_cli_model: Optional[str] = None
    ai_cli_custom_cmd: Optional[str] = None
    ai_api_preset: Optional[str] = None
    ai_api_base_url: Optional[str] = None
    ai_api_key: Optional[str] = None
    clear_api_key: Optional[bool] = None
    ai_api_model: Optional[str] = None
    ai_api_fast_model: Optional[str] = None
    ai_api_enable_tools: Optional[bool] = None
    ai_dual_pass_enabled: Optional[bool] = None
    memory_ledger_enabled: Optional[bool] = None
    mcp_enabled: Optional[bool] = None
    preferred_ide: Optional[str] = None
    custom_ide_cmd: Optional[str] = None
    quick_hotkey: Optional[str] = None
    prompt_on_stop: Optional[bool] = None
    telemetry_enabled: Optional[bool] = None
    workspace_hotwords: Optional[Any] = None


class HotwordsUpdateReq(BaseModel):
    hotwords: Optional[Any] = None
    muted: Optional[Any] = None
    mute_term: Optional[str] = None
    unmute_term: Optional[str] = None


class LinkedRepoItemReq(BaseModel):
    alias: str = ""
    path: str
    enabled: bool = True


class LinkedReposUpdateReq(BaseModel):
    action: Optional[str] = None  # "add" | "toggle" | "rename" | "remove" | "replace"
    path: Optional[str] = None
    alias: Optional[str] = None
    new_alias: Optional[str] = None
    enabled: Optional[bool] = None
    repos: Optional[List[LinkedRepoItemReq]] = None


class UpdateDismissReq(BaseModel):
    version: str = ""


class UpdateOpenReq(BaseModel):
    url: str = ""


class SessionClearReq(BaseModel):
    action: str = "archive"  # "archive" | "delete"
    title: str = ""
    export_prd: bool = False
    disconnect_ai: bool = False


class ArchiveRestoreReq(BaseModel):
    archive_current: bool = True


class AIConfigReq(BaseModel):
    ai_mode: Optional[str] = None
    ai_auto_connect: Optional[bool] = None
    ai_cli_provider: Optional[str] = None
    ai_cli_model: Optional[str] = None
    ai_cli_custom_cmd: Optional[str] = None
    ai_api_preset: Optional[str] = None
    ai_api_base_url: Optional[str] = None
    ai_api_key: Optional[str] = None
    clear_api_key: Optional[bool] = None
    ai_api_model: Optional[str] = None
    ai_api_fast_model: Optional[str] = None
    ai_api_enable_tools: Optional[bool] = None
    ai_dual_pass_enabled: Optional[bool] = None
    memory_ledger_enabled: Optional[bool] = None
    mcp_enabled: Optional[bool] = None
    preferred_ide: Optional[str] = None
    custom_ide_cmd: Optional[str] = None
    quick_hotkey: Optional[str] = None
    connect_now: bool = False
    connect_mode: Optional[str] = None


class AIConnectReq(BaseModel):
    mode: Optional[str] = None  # "auto" | "cli" | "api"
    cli_provider: Optional[str] = None
    run_initial: bool = True


class APITestReq(BaseModel):
    ai_api_preset: Optional[str] = None
    ai_api_base_url: Optional[str] = None
    ai_api_key: Optional[str] = None
    clear_api_key: bool = False
    ai_api_model: Optional[str] = None


class QuickToggleReq(BaseModel):
    source: str = "ui"
    disconnect_ai_on_stop: bool = False


class AnalysisItemPatchReq(BaseModel):
    deleted: Optional[bool] = None
    action: Optional[str] = None
    summary: Optional[str] = None
    question: Optional[str] = None
    reason: Optional[str] = None
    priority: Optional[str] = None
    resolved: Optional[bool] = None
    title: Optional[str] = None
    detail: Optional[str] = None
    severity: Optional[str] = None
    file: Optional[str] = None
    module: Optional[str] = None
    owner_type: Optional[str] = None
    owner: Optional[str] = None
    owner_reason: Optional[str] = None
    content: Optional[str] = None
    proposal: Optional[str] = None
    related_files: Optional[Any] = None
    line_start: Optional[int] = None
    line_end: Optional[int] = None


class QuestionConvertReq(BaseModel):
    target: str  # "requirement" | "rejected"
    content: Optional[str] = None
    module: Optional[str] = None
    owner_type: Optional[str] = None
    owner: Optional[str] = None
    owner_reason: Optional[str] = None
    proposal: Optional[str] = None
    reason: Optional[str] = None
    related_files: Optional[Any] = None


class OpenInIdeReq(BaseModel):
    path: str
    repo: Optional[str] = None
    line: Optional[int] = None
    column: Optional[int] = None


class McpConfigReq(BaseModel):
    enabled: Optional[bool] = None
    action: Optional[str] = None  # "generate_token" | "clear_token" | "save"
    token: Optional[str] = None


class McpClientInstallReq(BaseModel):
    transport: Optional[str] = None  # "stdio" | "http" | None (auto default)


@app.get("/")
async def serve_index():
    if not FRONTEND_HTML.exists():
        return PlainTextResponse("frontend/index.html not found", status_code=404)
    return FileResponse(
        FRONTEND_HTML,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate, max-age=0"},
    )


@app.get("/favicon.ico")
async def serve_favicon():
    if APP_ICON_ICO.is_file():
        return FileResponse(APP_ICON_ICO, media_type="image/x-icon")
    return Response(status_code=204)


@app.get("/api/version")
async def get_app_version():
    audio_st = audio_mgr.get_status()
    return {
        "name": APP_NAME,
        "display_name": APP_DISPLAY_NAME,
        "version": get_version(),
        "platform": get_platform_key(),
        "frozen": is_frozen(),
        "audio_driver": audio_mgr.platform_name,
        "vad_backend": audio_st.get("vad_backend", "rms-fallback"),
        "vad_model_available": bool(audio_st.get("vad_model_available", False)),
        "bundled_models": list_bundled_models(),
    }


@app.get("/api/update/check")
async def check_for_update(force: bool = False):
    """Checks for newer stable release via Pages CDN -> GitHub redirect -> API fallback."""
    return await _fetch_latest_release(force=force)


@app.post("/api/update/dismiss")
async def dismiss_update(req: UpdateDismissReq):
    ver = str(req.version or "").strip().lstrip("vV")[:32]
    workspace_mgr.update_settings({"dismissed_update_version": ver})
    return {"ok": True, "dismissed_update_version": ver}


@app.post("/api/update/open")
async def open_update_release(req: UpdateOpenReq):
    """Opens the validated official release/download URL in the system default browser."""
    safe_url = _safe_release_url(req.url)
    try:
        webbrowser.open(safe_url)
    except Exception as exc:
        logger.warning("Failed to open release URL %s: %s", safe_url, exc)
        return {"ok": False, "url": safe_url, "error": str(exc)}
    return {"ok": True, "url": safe_url}


@app.post("/api/desktop/activate")
async def activate_desktop_window(x_hearparse_token: str = Header(default="")):
    import hmac

    if (
        _desktop_activate_cb is None
        or not _desktop_activate_token
        or not hmac.compare_digest(x_hearparse_token, _desktop_activate_token)
    ):
        raise HTTPException(status_code=403, detail="Forbidden")
    try:
        _desktop_activate_cb()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
    return {"ok": True}


@app.get("/api/devices")
async def list_devices():
    return audio_mgr.list_devices()


@app.get("/api/live")
async def get_live(after_id: int = 0, analysis_mtime: float = 0.0, prd_mtime: float = 0.0):
    """Lightweight real-time delta endpoint used by the Antigravity MCP App panel."""
    cdir = workspace_mgr.copilot_dir
    cur_a_mt = 0.0
    cur_p_mt = 0.0
    analysis = None
    prd_markdown = None

    if cdir and cdir.exists():
        af = cdir / "analysis.json"
        pf = cdir / "PRD_draft.md"
        if af.exists():
            cur_a_mt = af.stat().st_mtime
            if abs(cur_a_mt - analysis_mtime) > 1e-4:
                analysis = workspace_mgr.get_analysis()
        if pf.exists():
            cur_p_mt = pf.stat().st_mtime
            if abs(cur_p_mt - prd_mtime) > 1e-4:
                prd_markdown = workspace_mgr.get_prd_markdown()

    all_tx = workspace_mgr.get_transcript(limit=300)
    reset_tx = bool(after_id > 0 and (not all_tx or all_tx[-1]["id"] < after_id))
    new_entries = all_tx if reset_tx else [e for e in all_tx if int(e.get("id", 0)) > after_id]

    return {
        "current_workspace": str(workspace_mgr.current_workspace) if workspace_mgr.current_workspace else "",
        "workspace_name": workspace_mgr.current_workspace.name if workspace_mgr.current_workspace else "",
        "audio_levels": dict(audio_levels),
        "audio": audio_mgr.get_status(),
        "asr": asr_engine.get_status(),
        "agent_status": workspace_mgr.get_agent_status(),
        "my_profile": workspace_mgr.get_my_profile(),
        "reset_transcript": reset_tx,
        "new_entries": new_entries,
        "latest_entry_id": all_tx[-1]["id"] if all_tx else 0,
        "analysis_mtime": cur_a_mt,
        "prd_mtime": cur_p_mt,
        "analysis": analysis,
        "prd_markdown": prd_markdown,
    }


@app.get("/api/state")
async def get_state():
    state = workspace_mgr.get_state_snapshot()
    state["audio"] = audio_mgr.get_status()
    state["devices"] = audio_mgr.list_devices()
    state["asr"] = asr_engine.get_status()
    state["bridge"] = bridge.get_capabilities()
    state["ai_runner"] = ai_runner.get_status()
    state["hotkey"] = get_hotkey_status()
    state["installed_ides"] = await asyncio.to_thread(detect_installed_ides)
    state["telemetry"] = telemetry_mgr.get_status(ai_engine=_current_ai_engine_tag())
    state["mcp"] = {
        "enabled": bool(workspace_mgr.config.get("mcp_enabled", True)),
        "token_set": bool(str(workspace_mgr.config.get("mcp_auth_token", "") or "").strip()),
        "stdio": get_mcp_stdio_command_info(),
        "tools_count": len(MCP_TOOLS),
    }
    state["app"] = {
        "name": APP_NAME,
        "display_name": APP_DISPLAY_NAME,
        "version": get_version(),
        "platform": get_platform_key(),
        "frozen": is_frozen(),
    }
    if state["current_workspace"]:
        hw = state.get("hotwords")
        state["short_command"] = bridge.build_short_command(state["current_workspace"])
        state["full_prompt"] = bridge.build_prompt(state["current_workspace"], state.get("my_profile"), hotwords=hw)
    else:
        state["short_command"] = ""
        state["full_prompt"] = ""
    return state


@app.post("/api/workspace/select")
async def select_workspace(req: WorkspaceSelectReq):
    try:
        snapshot = workspace_mgr.select_workspace(req.path)
        if workspace_mgr.current_workspace:
            await ai_runner.on_workspace_changed(workspace_mgr.current_workspace)
        snapshot["agent_status"] = workspace_mgr.get_agent_status()
        snapshot["ai_runner"] = ai_runner.get_status()
        snapshot["short_command"] = bridge.build_short_command(snapshot["current_workspace"])
        snapshot["full_prompt"] = bridge.build_prompt(
            snapshot["current_workspace"], snapshot.get("my_profile"), hotwords=snapshot.get("hotwords")
        )
        await broadcast({"type": "workspace_changed", "state": snapshot})
        return snapshot
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/workspace/browse")
async def browse_workspace():
    """Opens a native OS folder picker dialog so the user can pick a workspace."""
    initial = workspace_mgr.config.get("current_workspace") or str(Path.home())

    def _pick_folder() -> str:
        if _custom_folder_picker is not None:
            return _custom_folder_picker(initial) or ""

        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        folder = filedialog.askdirectory(title="选择要让 AI 助手接入的项目工作区", initialdir=initial)
        root.destroy()
        return folder or ""

    try:
        selected = await asyncio.to_thread(_pick_folder)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"打开文件夹选择器失败: {exc}")

    if not selected:
        return {"cancelled": True}

    snapshot = workspace_mgr.select_workspace(selected)
    if workspace_mgr.current_workspace:
        await ai_runner.on_workspace_changed(workspace_mgr.current_workspace)
    snapshot["agent_status"] = workspace_mgr.get_agent_status()
    snapshot["ai_runner"] = ai_runner.get_status()
    snapshot["short_command"] = bridge.build_short_command(snapshot["current_workspace"])
    snapshot["full_prompt"] = bridge.build_prompt(
        snapshot["current_workspace"], snapshot.get("my_profile"), hotwords=snapshot.get("hotwords")
    )
    await broadcast({"type": "workspace_changed", "state": snapshot})
    return {"cancelled": False, "state": snapshot}


@app.get("/api/workspace/hotwords")
async def get_workspace_hotwords():
    if not workspace_mgr.current_workspace:
        return {
            "workspace": "",
            "auto": [],
            "muted": [],
            "manual": [],
            "manual_text": "",
            "candidates": [],
            "effective": [],
        }
    return await asyncio.to_thread(workspace_mgr.get_workspace_hotwords, allow_sync_scan=True)


@app.post("/api/workspace/hotwords")
async def update_workspace_hotwords(req: HotwordsUpdateReq):
    try:
        hw = await asyncio.to_thread(
            workspace_mgr.set_workspace_hotwords,
            req.hotwords,
            muted=req.muted,
            mute_term=req.mute_term,
            unmute_term=req.unmute_term,
        )
        await broadcast({"type": "hotwords_updated", "hotwords": hw})
        return hw
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/index/status")
async def get_index_status(sync: bool = False):
    if not workspace_mgr.current_workspace:
        return workspace_mgr.get_index_status(allow_sync=False)
    if sync:
        return await asyncio.to_thread(workspace_mgr.get_index_status, allow_sync=True)
    return workspace_mgr.get_index_status(allow_sync=False)


@app.get("/api/workspace/linked-repos")
async def get_workspace_linked_repos():
    if not workspace_mgr.current_workspace:
        return {"workspace": "", "linked_repos": [], "index": workspace_mgr.get_repo_map_status()}
    return {
        "workspace": str(workspace_mgr.current_workspace),
        "linked_repos": workspace_mgr.get_linked_repos_with_status(),
        "index": workspace_mgr.get_repo_map_status(),
    }


@app.post("/api/workspace/linked-repos/browse")
async def browse_linked_repo_folder():
    """Opens a native OS folder picker to select an associated read-only repository without switching main workspace."""
    initial = workspace_mgr.config.get("current_workspace") or str(Path.home())

    def _pick_folder() -> str:
        if _custom_folder_picker is not None:
            return _custom_folder_picker(initial) or ""

        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        folder = filedialog.askdirectory(title="选择要关联的只读代码仓库目录", initialdir=initial)
        root.destroy()
        return folder or ""

    try:
        selected = await asyncio.to_thread(_pick_folder)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"打开文件夹选择器失败: {exc}")

    if not selected:
        return {"cancelled": True, "path": "", "suggested_alias": ""}

    p = Path(selected).expanduser().resolve()
    return {
        "cancelled": False,
        "path": str(p),
        "suggested_alias": sanitize_repo_alias(p.name),
    }


@app.post("/api/workspace/linked-repos")
async def update_workspace_linked_repos(req: LinkedReposUpdateReq):
    if not workspace_mgr.current_workspace:
        raise HTTPException(status_code=400, detail="请先选择一个项目工作区")

    action = str(req.action or "").strip().lower()
    if not action:
        if req.repos is not None:
            action = "replace"
        elif req.path:
            action = "add"
        elif req.alias and req.new_alias is not None:
            action = "rename"
        elif req.alias and req.enabled is not None:
            action = "toggle"
        else:
            raise HTTPException(status_code=400, detail="请指定有效的关联仓库操作（add / toggle / rename / remove / replace）")

    try:
        if action == "add":
            if not req.path:
                raise ValueError("关联仓库路径不能为空")
            workspace_mgr.add_linked_repo(
                req.path,
                alias=str(req.alias or ""),
                enabled=True if req.enabled is None else bool(req.enabled),
            )
        elif action == "toggle":
            if not req.alias or req.enabled is None:
                raise ValueError("切换启用状态需要提供 alias 与 enabled")
            workspace_mgr.toggle_linked_repo(req.alias, bool(req.enabled))
        elif action == "rename":
            if not req.alias or not req.new_alias:
                raise ValueError("修改别名需要提供 alias 与 new_alias")
            workspace_mgr.rename_linked_repo(req.alias, req.new_alias)
        elif action == "remove":
            if not req.alias:
                raise ValueError("移除关联仓库需要提供 alias")
            workspace_mgr.remove_linked_repo(req.alias)
        elif action == "replace":
            raw_items = [item.model_dump() for item in (req.repos or [])]
            workspace_mgr.set_linked_repos(raw_items, require_existing=True)
        else:
            raise ValueError(f"不支持的关联仓库操作: {action}")

        index_meta, hw = await asyncio.to_thread(workspace_mgr.refresh_workspace_index, force_rebuild=False)
        linked_statuses = workspace_mgr.get_linked_repos_with_status()
        await broadcast({
            "type": "repo_map_updated",
            "repo_map": index_meta,
            "index": index_meta,
            "hotwords": hw,
            "linked_repos": linked_statuses,
        })
        return {
            "ok": True,
            "workspace": str(workspace_mgr.current_workspace),
            "linked_repos": linked_statuses,
            "index": index_meta,
            "repo_map": index_meta,
            "hotwords": hw,
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/memory/ledger")
async def get_memory_ledger(archive_id: Optional[str] = None, sync: bool = False):
    if not workspace_mgr.current_workspace:
        return {
            "enabled": bool(workspace_mgr.config.get("memory_ledger_enabled", True)),
            "schema_version": 1,
            "updated_at": "",
            "source_archive_count": 0,
            "decision_count": 0,
            "requirement_count": 0,
            "rejected_count": 0,
            "archives": [],
            "decisions": [],
            **({"archive_id": archive_id, "detail": None} if archive_id else {}),
        }
    return await asyncio.to_thread(
        workspace_mgr.get_memory_ledger_view,
        archive_id=archive_id,
        auto_sync=bool(sync or archive_id),
    )


@app.post("/api/memory/rebuild")
async def rebuild_memory_ledger():
    try:
        view = await asyncio.to_thread(workspace_mgr.rebuild_memory_ledger)
        status = workspace_mgr.get_memory_ledger_status()
        await broadcast({"type": "memory_ledger_updated", "memory_ledger": status})
        return {"ok": True, "memory_ledger": status, "ledger": view}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/index/rebuild")
async def rebuild_workspace_index():
    try:
        index_meta, hw = await asyncio.to_thread(workspace_mgr.refresh_workspace_index, force_rebuild=True)
        linked_statuses = workspace_mgr.get_linked_repos_with_status()
        await broadcast({
            "type": "repo_map_updated",
            "repo_map": index_meta,
            "index": index_meta,
            "hotwords": hw,
            "linked_repos": linked_statuses,
        })
        return {
            "ok": True,
            "index": index_meta,
            "repo_map": index_meta,
            "hotwords": hw,
            "linked_repos": linked_statuses,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/workspace/repo-map")
async def get_workspace_repo_map(include_text: bool = False):
    if not workspace_mgr.current_workspace:
        info: Dict[str, Any] = workspace_mgr.get_index_status(allow_sync=False)
        if include_text:
            info["text"] = ""
        return info
    if include_text:
        return await asyncio.to_thread(workspace_mgr.get_repo_map, allow_sync=True)
    return workspace_mgr.get_repo_map_status()


@app.post("/api/workspace/repo-map/refresh")
async def refresh_workspace_repo_map():
    try:
        repo_map_meta, hw = await asyncio.to_thread(workspace_mgr.refresh_workspace_index, force_rebuild=True)
        linked_statuses = workspace_mgr.get_linked_repos_with_status()
        await broadcast({
            "type": "repo_map_updated",
            "repo_map": repo_map_meta,
            "index": repo_map_meta,
            "hotwords": hw,
            "linked_repos": linked_statuses,
        })
        return {
            "ok": True,
            "repo_map": repo_map_meta,
            "index": repo_map_meta,
            "hotwords": hw,
            "linked_repos": linked_statuses,
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/workspace/open-in-ide")
async def open_workspace_file_in_ide(req: OpenInIdeReq):
    ws = workspace_mgr.current_workspace
    if not ws:
        raise HTTPException(status_code=400, detail="请先选择一个项目工作区")
    preferred_ide = str(workspace_mgr.config.get("preferred_ide", "vscode") or "vscode")
    custom_ide_cmd = str(workspace_mgr.config.get("custom_ide_cmd", "") or "")
    linked_repos = workspace_mgr.get_linked_repos(ws)
    try:
        res = await asyncio.to_thread(
            open_file_in_ide,
            ws,
            req.path,
            line=req.line,
            column=req.column,
            preferred_ide=preferred_ide,
            custom_ide_cmd=custom_ide_cmd,
            linked_repos=linked_repos,
            repo=req.repo,
        )
        return res
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"启动本地编辑器失败: {exc}")


@app.get("/api/workspace/file")
async def preview_workspace_file(
    path: str,
    start_line: Optional[int] = None,
    end_line: Optional[int] = None,
    repo: Optional[str] = None,
):
    ws = workspace_mgr.current_workspace
    if not ws:
        raise HTTPException(status_code=400, detail="请先选择一个项目工作区")
    linked_repos = workspace_mgr.get_linked_repos(ws)
    try:
        return await asyncio.to_thread(
            read_file_structured,
            ws,
            path,
            start_line=start_line,
            end_line=end_line,
            linked_repos=linked_repos,
            repo=repo,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/settings")
async def update_settings(req: SettingsReq):
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    hotkey_changed = "quick_hotkey" in updates and str(updates["quick_hotkey"]).strip() != str(
        workspace_mgr.config.get("quick_hotkey", "")
    ).strip()
    cfg = workspace_mgr.update_settings(updates)
    asr_engine.configure(
        engine=cfg.get("asr_engine", "sherpa-onnx"),
        local_model=cfg.get("local_model", "sensevoice"),
        use_hf_mirror=bool(cfg.get("use_hf_mirror", True)),
    )
    hk_status = _apply_hotkey_setting(str(cfg.get("quick_hotkey", "") or "")) if hotkey_changed else get_hotkey_status()
    status = asr_engine.get_status()
    my_profile = workspace_mgr.get_my_profile()
    pub_settings = workspace_mgr.get_public_settings()
    runner_status = ai_runner.get_status()
    tel_status = telemetry_mgr.get_status(ai_engine=_current_ai_engine_tag())
    hw = workspace_mgr.get_workspace_hotwords(allow_sync_scan=False)
    await broadcast({"type": "asr_status", "asr": status})
    await broadcast({
        "type": "profile_updated",
        "my_profile": my_profile,
        "settings": pub_settings,
        "hotwords": hw,
        "ai_runner": runner_status,
        "hotkey": hk_status,
        "telemetry": tel_status,
    })
    return {
        "settings": pub_settings,
        "hotwords": hw,
        "asr": status,
        "my_profile": my_profile,
        "ai_runner": runner_status,
        "hotkey": hk_status,
        "telemetry": tel_status,
    }


def _build_mcp_config_payload(request: Request) -> Dict[str, Any]:
    enabled = bool(workspace_mgr.config.get("mcp_enabled", True))
    token = str(workspace_mgr.config.get("mcp_auth_token", "") or "").strip()
    base_url = str(request.base_url).rstrip("/")
    # Always advertise clean 127.0.0.1 loopback URL when served locally
    if not base_url or "testserver" in base_url:
        base_url = "http://127.0.0.1:8765"
    endpoint_url = f"{base_url}/mcp"
    return {
        "enabled": enabled,
        "token": token,
        "token_set": bool(token),
        "endpoint_url": endpoint_url,
        "stdio": get_mcp_stdio_command_info(),
        "tools": [{"name": t["name"], "description": t["description"]} for t in MCP_TOOLS],
    }


@app.get("/api/mcp/config")
async def get_mcp_config(request: Request):
    return _build_mcp_config_payload(request)


@app.post("/api/mcp/config")
async def update_mcp_config(req: McpConfigReq, request: Request):
    updates: Dict[str, Any] = {}
    if req.enabled is not None:
        updates["mcp_enabled"] = bool(req.enabled)
    act = str(req.action or "").strip().lower()
    if act == "generate_token":
        updates["mcp_auth_token"] = f"hp_mcp_{secrets.token_urlsafe(24)}"
    elif act == "clear_token":
        updates["clear_mcp_auth_token"] = True
    elif req.token is not None:
        updates["mcp_auth_token"] = str(req.token).strip()[:128]

    if updates:
        workspace_mgr.update_settings(updates)
    payload = _build_mcp_config_payload(request)
    pub_settings = workspace_mgr.get_public_settings()
    await broadcast({
        "type": "mcp_config_updated",
        "mcp": {
            "enabled": payload["enabled"],
            "token_set": payload["token_set"],
            "stdio": payload["stdio"],
            "tools_count": len(MCP_TOOLS),
        },
        "settings": pub_settings,
    })
    return {"ok": True, **payload, "settings": pub_settings}


@app.get("/api/mcp/clients")
async def list_mcp_clients(request: Request):
    cfg = _build_mcp_config_payload(request)
    scan = await asyncio.to_thread(scan_mcp_clients, stdio_info=cfg["stdio"])
    return {
        "ok": True,
        "endpoint_url": cfg["endpoint_url"],
        "token_set": cfg["token_set"],
        **scan,
    }


@app.post("/api/mcp/clients/{client_id}/install")
async def install_mcp_for_client(
    client_id: str,
    request: Request,
    req: Optional[McpClientInstallReq] = None,
):
    cfg = _build_mcp_config_payload(request)
    transport = req.transport if req else None
    try:
        res = await asyncio.to_thread(
            install_mcp_client,
            client_id,
            endpoint_url=cfg["endpoint_url"],
            token=cfg["token"],
            transport=transport,
            stdio_info=cfg["stdio"],
        )
        return res
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"写入客户端配置失败：{exc}")


@app.post("/api/mcp/clients/{client_id}/uninstall")
async def uninstall_mcp_for_client(client_id: str, request: Request):
    cfg = _build_mcp_config_payload(request)
    try:
        return await asyncio.to_thread(
            uninstall_mcp_client,
            client_id,
            stdio_info=cfg["stdio"],
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"移除客户端配置失败：{exc}")


@app.post("/api/mcp/clients/{client_id}/reveal")
async def reveal_mcp_for_client(client_id: str):
    try:
        return await asyncio.to_thread(reveal_mcp_client_config, client_id)
    except (KeyError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"打开配置目录失败：{exc}")


@app.post("/mcp")
async def mcp_http_endpoint(request: Request):
    """Local strictly read-only MCP Streamable HTTP JSON-RPC 2.0 endpoint."""
    client_host = request.client.host if request.client else ""
    status_code, err_msg = validate_mcp_request_security(
        enabled=bool(workspace_mgr.config.get("mcp_enabled", True)),
        expected_token=str(workspace_mgr.config.get("mcp_auth_token", "") or ""),
        client_host=client_host,
        host_header=request.headers.get("host"),
        origin_header=request.headers.get("origin"),
        authorization_header=request.headers.get("authorization"),
    )
    if status_code != 200:
        return JSONResponse(
            status_code=status_code,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": err_msg}},
        )

    try:
        raw_body = await request.body()
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception as exc:
        return JSONResponse(
            status_code=400,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}},
        )

    result = await asyncio.to_thread(handle_mcp_jsonrpc, payload, workspace_mgr, audio_mgr)
    if result is None:
        return Response(status_code=202)
    return JSONResponse(status_code=200, content=result, media_type="application/json; charset=utf-8")


@app.get("/mcp")
async def mcp_http_get_guard(request: Request):
    """Guards GET /mcp with the same loopback checks and returns 405 per Streamable HTTP stateless server spec."""
    client_host = request.client.host if request.client else ""
    status_code, err_msg = validate_mcp_request_security(
        enabled=bool(workspace_mgr.config.get("mcp_enabled", True)),
        expected_token=str(workspace_mgr.config.get("mcp_auth_token", "") or ""),
        client_host=client_host,
        host_header=request.headers.get("host"),
        origin_header=request.headers.get("origin"),
        authorization_header=request.headers.get("authorization"),
    )
    if status_code != 200:
        return JSONResponse(
            status_code=status_code,
            content={"jsonrpc": "2.0", "id": None, "error": {"code": -32000, "message": err_msg}},
        )
    return JSONResponse(
        status_code=405,
        headers={"Allow": "POST"},
        content={"detail": "HearParse MCP Streamable HTTP endpoint accepts POST JSON-RPC 2.0 requests only."},
    )


@app.get("/api/telemetry/status")
async def get_telemetry_status():
    return telemetry_mgr.get_status(ai_engine=_current_ai_engine_tag())


@app.post("/api/telemetry/reset-id")
async def reset_telemetry_id():
    telemetry_mgr.reset_install_id()
    st = telemetry_mgr.get_status(ai_engine=_current_ai_engine_tag())
    return {"ok": True, "telemetry": st}


def _preload_asr_background() -> None:
    def _load() -> None:
        try:
            asr_engine.status = "loading"
            asr_engine.status_message = f"正在加载本地模型 ({asr_engine.local_model})..."
            broadcast_threadsafe({"type": "asr_status", "asr": asr_engine.get_status()})
            asr_engine.ensure_loaded()
            if asr_engine.engine == "sherpa-onnx" and find_silero_vad_model() is None:
                if ensure_silero_vad_model(use_hf_mirror=asr_engine.use_hf_mirror) is not None:
                    broadcast_threadsafe({"type": "audio_status", "audio": audio_mgr.get_status()})
        except Exception as exc:
            logger.exception("ASR preload failed: %s", exc)
            asr_engine.status = "error"
            asr_engine.status_message = f"模型加载失败: {exc}"
        finally:
            broadcast_threadsafe({"type": "asr_status", "asr": asr_engine.get_status()})

    threading.Thread(target=_load, daemon=True, name="asr-preload").start()


@app.post("/api/asr/preload")
async def preload_asr():
    """Preloads Whisper model in background thread so first utterance has zero delay."""
    _preload_asr_background()
    return {"ok": True, "asr": asr_engine.get_status()}


@app.post("/api/audio/start")
async def start_audio(req: AudioStartReq):
    if not workspace_mgr.current_workspace:
        raise HTTPException(status_code=400, detail="请先选择一个项目工作区，再开始语音收听")

    # Preload ASR model asynchronously on first start
    if asr_engine.status == "idle":
        _preload_asr_background()

    try:
        st = audio_mgr.start(
            loopback_enabled=req.loopback_enabled,
            mic_enabled=req.mic_enabled,
            loopback_device_index=req.loopback_device_index,
            mic_device_index=req.mic_device_index,
        )
        workspace_mgr.mark_recording_started()
        await broadcast({"type": "audio_status", "audio": st})
        ai_connect_res: Dict[str, Any] = {"ok": False, "skipped": True}
        should_auto = (
            bool(req.auto_connect_ai)
            if req.auto_connect_ai is not None
            else bool(workspace_mgr.config.get("ai_auto_connect", True))
        )
        if should_auto:
            ai_connect_res = await ai_runner.auto_connect_if_enabled(force=(req.auto_connect_ai is True))
        telemetry_mgr.schedule_meeting_ping(ai_engine=_current_ai_engine_tag())
        return {
            "audio": st,
            "asr": asr_engine.get_status(),
            "ai_connect": ai_connect_res,
            "agent_status": workspace_mgr.get_agent_status(),
            "ai_runner": ai_runner.get_status(),
        }
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/audio/channels")
async def update_audio_channels(req: AudioChannelsReq):
    """Live-mutes or live-enables system loopback / microphone without restarting capture."""
    st = audio_mgr.set_channels(
        loopback_enabled=req.loopback_enabled,
        mic_enabled=req.mic_enabled,
    )
    if req.mic_enabled is False:
        _drain_segment_queue(speaker_filter="我")
        audio_levels["mic"] = 0
        await broadcast({"type": "audio_level", "channel": "mic", "level": 0})
    if req.loopback_enabled is False:
        _drain_segment_queue(speaker_filter="对方发言")
        audio_levels["loopback"] = 0
        await broadcast({"type": "audio_level", "channel": "loopback", "level": 0})
    await broadcast({"type": "audio_status", "audio": st})
    return {"audio": st}


@app.post("/api/audio/stop")
async def stop_audio():
    st = audio_mgr.stop()
    workspace_mgr.mark_recording_stopped()
    _drain_segment_queue()
    await ai_runner.on_recording_stopped()
    await broadcast({"type": "audio_status", "audio": st})
    return {"audio": st}


async def _do_quick_toggle_meeting(source: str = "hotkey", disconnect_ai_on_stop: bool = False) -> Dict[str, Any]:
    """Starts listening + auto-connects AI in one shot, or stops if already recording."""
    if audio_mgr.is_running:
        st = audio_mgr.stop()
        workspace_mgr.mark_recording_stopped()
        _drain_segment_queue()
        if disconnect_ai_on_stop:
            await ai_runner.disconnect()
        else:
            await ai_runner.on_recording_stopped()
        await broadcast({"type": "audio_status", "audio": st})
        msg = "已停止会议收听"
        await broadcast({"type": "quick_meeting_event", "action": "stopped", "source": source, "message": msg})
        return {"ok": True, "action": "stopped", "audio": st, "message": msg}

    if not workspace_mgr.current_workspace:
        msg = "请先在听析中选择一个项目工作区，再一键应急开会"
        await broadcast({"type": "quick_meeting_event", "action": "need_workspace", "source": source, "message": msg})
        return {"ok": False, "action": "need_workspace", "message": msg}

    if asr_engine.status == "idle":
        _preload_asr_background()

    try:
        st = audio_mgr.start(loopback_enabled=True, mic_enabled=True)
    except Exception as exc:
        msg = f"启动语音收听失败：{exc}"
        await broadcast({"type": "quick_meeting_event", "action": "error", "source": source, "message": msg})
        return {"ok": False, "action": "error", "message": msg}

    workspace_mgr.mark_recording_started()
    await broadcast({"type": "audio_status", "audio": st})
    ai_res = await ai_runner.auto_connect_if_enabled()
    telemetry_mgr.schedule_meeting_ping(ai_engine=_current_ai_engine_tag())
    if ai_res.get("ok"):
        name = ai_res.get("display_name") or "AI 助手"
        msg = f"已秒开收听 · {name} 在线"
    elif ai_res.get("skipped"):
        msg = "已开始收听（未开启自动接入 AI，仅实时转写）"
    else:
        msg = f"已开始收听（AI 未自动连上：{ai_res.get('message', '请手动接入')}）"

    await broadcast({
        "type": "quick_meeting_event",
        "action": "started",
        "source": source,
        "message": msg,
        "ai_connect": ai_res,
    })
    return {
        "ok": True,
        "action": "started",
        "audio": st,
        "ai_connect": ai_res,
        "agent_status": workspace_mgr.get_agent_status(),
        "ai_runner": ai_runner.get_status(),
        "message": msg,
    }


def quick_toggle_meeting_from_thread(source: str = "hotkey") -> Dict[str, Any]:
    """Thread-safe bridge invoked by Windows tray menu & global hotkey callbacks."""
    if not main_loop or not main_loop.is_running():
        return {"ok": False, "message": "本地服务尚未就绪"}
    fut = asyncio.run_coroutine_threadsafe(_do_quick_toggle_meeting(source=source), main_loop)
    try:
        return fut.result(timeout=8.0)
    except Exception as exc:
        return {"ok": False, "message": f"操作失败：{exc}"}


@app.post("/api/meeting/quick-toggle")
async def quick_toggle_meeting(req: Optional[QuickToggleReq] = None):
    body = req or QuickToggleReq()
    return await _do_quick_toggle_meeting(
        source=body.source,
        disconnect_ai_on_stop=body.disconnect_ai_on_stop,
    )


@app.post("/api/transcript/manual")
async def add_manual_transcript(req: ManualTranscriptReq):
    if not workspace_mgr.current_workspace:
        raise HTTPException(status_code=400, detail="请先选择一个工作区")
    entry = workspace_mgr.append_transcript(
        req.speaker,
        req.text,
        source="manual",
        is_me=(req.speaker in ("我", "me") or req.speaker.endswith("(我)")),
    )
    if not entry:
        raise HTTPException(status_code=400, detail="内容不能为空")
    await broadcast({"type": "transcript_entry", "entry": entry})
    return {"entry": entry}


@app.post("/api/transcript/clear")
async def clear_transcript(req: Optional[SessionClearReq] = None):
    body = req or SessionClearReq()
    try:
        # Stop live capture if user ends/deletes a meeting while still recording
        if audio_mgr.is_running:
            st = audio_mgr.stop()
            workspace_mgr.mark_recording_stopped()
            _drain_segment_queue()
            await broadcast({"type": "audio_status", "audio": st})
        if body.disconnect_ai:
            await ai_runner.disconnect()
        snapshot = workspace_mgr.clear_session(
            action=body.action,
            title=body.title,
            export_prd=body.export_prd,
        )
        ai_runner.on_session_cleared()
        snapshot["agent_status"] = workspace_mgr.get_agent_status()
        snapshot["ai_runner"] = ai_runner.get_status()
        await broadcast({"type": "workspace_changed", "state": snapshot})
        return snapshot
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/sessions/archives")
async def list_session_archives():
    if not workspace_mgr.current_workspace:
        return {"archives": [], "workspace": ""}
    return {
        "workspace": str(workspace_mgr.current_workspace),
        "workspace_name": workspace_mgr.current_workspace.name,
        "archives": workspace_mgr.list_archives(),
    }


@app.delete("/api/sessions/archives/{archive_id}")
async def delete_session_archive(archive_id: str):
    try:
        removed = workspace_mgr.delete_archive(archive_id)
        if not removed:
            raise HTTPException(status_code=404, detail="归档记录不存在")
        archives = workspace_mgr.list_archives()
        mem_status = workspace_mgr.get_memory_ledger_status()
        await broadcast({
            "type": "archives_updated",
            "archive_count": len(archives),
            "memory_ledger": mem_status,
        })
        return {"ok": True, "archives": archives, "memory_ledger": mem_status}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/sessions/archives/{archive_id}/restore")
async def restore_session_archive(archive_id: str, req: Optional[ArchiveRestoreReq] = None):
    body = req or ArchiveRestoreReq()
    try:
        if audio_mgr.is_running:
            st = audio_mgr.stop()
            workspace_mgr.mark_recording_stopped()
            _drain_segment_queue()
            await broadcast({"type": "audio_status", "audio": st})
        snapshot = workspace_mgr.restore_archive(archive_id, archive_current=body.archive_current)
        ai_runner.on_session_cleared()
        snapshot["agent_status"] = workspace_mgr.get_agent_status()
        snapshot["ai_runner"] = ai_runner.get_status()
        await broadcast({"type": "workspace_changed", "state": snapshot})
        return snapshot
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/antigravity/trigger")
async def trigger_antigravity():
    try:
        auto_connected = None
        if not ai_runner.get_status()["active"] and not ai_runner.is_external_agent_alive():
            res = await ai_runner.auto_connect_if_enabled(force=True)
            if res.get("ok"):
                auto_connected = res.get("display_name")
        trig = workspace_mgr.trigger_analysis(reason="manual_button")
        ai_runner.notify_trigger("manual_button")
        await broadcast({"type": "trigger_sent", "trigger": trig})
        return {
            "ok": True,
            "trigger": trig,
            "auto_connected": auto_connected,
            "agent_status": workspace_mgr.get_agent_status(),
        }
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/ai/status")
async def get_ai_status(refresh: bool = False):
    return {
        "ai_runner": ai_runner.get_status(refresh_clis=refresh),
        "agent_status": workspace_mgr.get_agent_status(),
        "hotkey": get_hotkey_status(),
    }


@app.post("/api/ai/config")
async def update_ai_config(req: AIConfigReq):
    raw = req.model_dump()
    connect_now = bool(raw.pop("connect_now", False))
    connect_mode = raw.pop("connect_mode", None)
    updates = {k: v for k, v in raw.items() if v is not None}

    hotkey_changed = "quick_hotkey" in updates and str(updates["quick_hotkey"]).strip() != str(
        workspace_mgr.config.get("quick_hotkey", "")
    ).strip()
    cfg = workspace_mgr.update_settings(updates)
    hk_status = _apply_hotkey_setting(str(cfg.get("quick_hotkey", "") or "")) if hotkey_changed else get_hotkey_status()

    connect_res: Optional[Dict[str, Any]] = None
    if connect_now:
        connect_res = await ai_runner.connect(mode=connect_mode or cfg.get("ai_mode", "auto"))

    runner_status = ai_runner.get_status()
    pub_settings = workspace_mgr.get_public_settings()
    await broadcast({
        "type": "ai_config_updated",
        "settings": pub_settings,
        "ai_runner": runner_status,
        "agent_status": workspace_mgr.get_agent_status(),
        "hotkey": hk_status,
    })
    return {
        "ok": True if connect_res is None else bool(connect_res.get("ok")),
        "message": (connect_res or {}).get("message") or "AI 配置已保存",
        "connect": connect_res,
        "settings": pub_settings,
        "ai_runner": runner_status,
        "agent_status": workspace_mgr.get_agent_status(),
        "hotkey": hk_status,
    }


@app.post("/api/ai/connect")
async def connect_managed_ai(req: Optional[AIConnectReq] = None):
    if not workspace_mgr.current_workspace:
        raise HTTPException(status_code=400, detail="请先选择一个项目工作区")
    body = req or AIConnectReq()
    res = await ai_runner.connect(
        mode=body.mode,
        cli_provider=body.cli_provider,
        run_initial_if_transcript=body.run_initial,
    )
    res["agent_status"] = workspace_mgr.get_agent_status()
    return res


@app.post("/api/ai/disconnect")
async def disconnect_managed_ai():
    await ai_runner.disconnect()
    return {
        "ok": True,
        "ai_runner": ai_runner.get_status(),
        "agent_status": workspace_mgr.get_agent_status(),
    }


@app.post("/api/ai/test")
async def test_api_connection(req: Optional[APITestReq] = None):
    override = req.model_dump() if req else None
    return await ai_runner.test_api_connection(override=override)


@app.get("/api/agents/guides")
async def get_agent_guides():
    if not workspace_mgr.current_workspace:
        raise HTTPException(status_code=400, detail="请先选择一个工作区")
    ws = str(workspace_mgr.current_workspace)
    prof = workspace_mgr.get_my_profile()
    hw = await asyncio.to_thread(workspace_mgr.get_workspace_hotwords, allow_sync_scan=True)
    return {
        "workspace": ws,
        "workspace_name": workspace_mgr.current_workspace.name,
        "auto_create_available": bridge.get_capabilities()["auto_create_available"],
        "agent_guides": bridge.build_agent_guides(ws, prof, hotwords=hw),
    }


@app.post("/api/antigravity/launch")
async def launch_antigravity():
    if not workspace_mgr.current_workspace:
        raise HTTPException(status_code=400, detail="请先选择一个工作区")
    hw = await asyncio.to_thread(workspace_mgr.get_workspace_hotwords, allow_sync_scan=True)
    result = await bridge.create_conversation(
        str(workspace_mgr.current_workspace),
        workspace_mgr.current_workspace.name,
        workspace_mgr.get_my_profile(),
        hotwords=hw,
    )
    if result.get("conversation_id"):
        workspace_mgr.record_conversation_id(result["conversation_id"])
    return result


@app.post("/api/antigravity/stop")
async def stop_antigravity_listener():
    await ai_runner.disconnect()
    workspace_mgr.request_agent_stop()
    return {"ok": True, "agent_status": workspace_mgr.get_agent_status(), "ai_runner": ai_runner.get_status()}


def _sync_watcher_mtimes() -> None:
    global _last_watcher_analysis_mtime, _last_watcher_prd_mtime
    cdir = workspace_mgr.copilot_dir
    if not cdir or not cdir.exists():
        return
    af = cdir / "analysis.json"
    pf = cdir / "PRD_draft.md"
    if af.exists():
        _last_watcher_analysis_mtime = af.stat().st_mtime
    if pf.exists():
        _last_watcher_prd_mtime = pf.stat().st_mtime


@app.post("/api/questions/{qid}/toggle")
async def toggle_question(qid: str):
    try:
        analysis = workspace_mgr.toggle_question_resolved(qid)
        prd_md = workspace_mgr.get_prd_markdown()
        _sync_watcher_mtimes()
        await broadcast({"type": "analysis_updated", "source": "user_edit", "analysis": analysis})
        await broadcast({"type": "prd_updated", "prd_markdown": prd_md})
        return {"analysis": analysis, "prd_markdown": prd_md}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.patch("/api/analysis/items/{category}/{item_id}")
async def patch_analysis_item(category: str, item_id: str, req: AnalysisItemPatchReq):
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    try:
        analysis, prd_md = workspace_mgr.update_analysis_item(category, item_id, updates)
        _sync_watcher_mtimes()
        await broadcast({
            "type": "analysis_updated",
            "source": "user_edit",
            "edited_category": category,
            "edited_item_id": item_id,
            "analysis": analysis,
        })
        await broadcast({"type": "prd_updated", "prd_markdown": prd_md})
        return {"ok": True, "analysis": analysis, "prd_markdown": prd_md}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/analysis/questions/{qid}/convert")
async def convert_analysis_question(qid: str, req: QuestionConvertReq):
    payload = {k: v for k, v in req.model_dump().items() if v is not None}
    try:
        created_id, analysis, prd_md = workspace_mgr.convert_question(qid, payload)
        _sync_watcher_mtimes()
        await broadcast({
            "type": "analysis_updated",
            "source": "user_edit",
            "converted_qid": qid,
            "created_id": created_id,
            "analysis": analysis,
        })
        await broadcast({"type": "prd_updated", "prd_markdown": prd_md})
        return {"ok": True, "created_id": created_id, "analysis": analysis, "prd_markdown": prd_md}
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/prd/export")
async def export_prd():
    try:
        out_path = workspace_mgr.export_prd_to_workspace()
        return {"ok": True, "path": str(out_path)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    ws_clients.add(ws)
    try:
        while True:
            # Keep alive; client may send ping
            await ws.receive_text()
    except WebSocketDisconnect:
        ws_clients.discard(ws)
    except Exception:
        ws_clients.discard(ws)


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "--wait":
        from backend.waiter import run_waiter

        raise SystemExit(run_waiter(sys.argv[2:]))

    import uvicorn

    port = int(os.environ.get("COPILOT_PORT", "8765"))
    logger.info("Starting 听析 (HearParse) v%s at http://127.0.0.1:%d", get_version(), port)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="info")


if __name__ == "__main__":
    main()
