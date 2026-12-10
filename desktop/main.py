"""Native desktop launcher for 听析 (HearParse).

Architecture:
- Single-process desktop shell combining an embedded FastAPI/uvicorn server on
  127.0.0.1 (prefers port 8765 for mcp-ui compatibility, auto-falls back if busy)
  with a native OS WebView window (`pywebview` -> Edge WebView2 on Windows,
  WKWebView on macOS, WebKitGTK on Linux) and a system tray icon (`pystray`).
- Single-instance enforcement on Windows via a named kernel mutex: relaunching
  `HearParse.exe` activates & restores the existing window (including from tray).
- Closing the window minimizes to the system tray so live meeting audio capture
  is never interrupted accidentally; right-click tray -> "退出听析" shuts down
  audio capture, server, and tray cleanly with zero orphan processes.
- Supports headless CLI submodes:
    HearParse.exe --wait --workspace <dir> [--agent <name>] [--timeout <sec>]
    HearParse.exe --server-only [--port <n>]
    HearParse.exe --version
"""
from __future__ import annotations

import argparse
import ctypes
import json
import logging
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional

# Ensure repository root is importable when executed directly in source mode
if not getattr(sys, "frozen", False):
    _REPO_ROOT = Path(__file__).resolve().parent.parent
    if str(_REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(_REPO_ROOT))


# ── Ultra-fast CLI short-circuits (avoid loading FastAPI / WebView2 / ONNX) ──
def _maybe_run_cli_submode() -> Optional[int]:
    if len(sys.argv) <= 1:
        return None
    flag = sys.argv[1]
    if flag == "--wait":
        from backend.waiter import run_waiter

        return run_waiter(sys.argv[2:])
    if flag in ("--version", "-V"):
        from backend.paths import get_version

        try:
            print(f"HearParse {get_version()}")
        except Exception:
            pass
        return 0
    return None


def _ensure_safe_stdio() -> None:
    """Prevents uvicorn/logging crashes under Windows GUI subsystem (`console=False`)."""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")


def _configure_logging() -> logging.Logger:
    from backend.paths import get_logs_dir, is_frozen

    logs_dir = get_logs_dir()
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_file = logs_dir / "hearparse.log"

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    fh = RotatingFileHandler(
        log_file,
        maxBytes=2 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
    )
    fh.setFormatter(fmt)
    root.addHandler(fh)

    if not is_frozen() and sys.__stderr__ is not None:
        sh = logging.StreamHandler(sys.__stderr__)
        sh.setFormatter(fmt)
        root.addHandler(sh)

    return logging.getLogger("hearparse.desktop")


def _runtime_file() -> Path:
    from backend.paths import get_user_data_dir

    return get_user_data_dir() / "runtime.json"


def _write_runtime(port: int, token: str) -> None:
    rf = _runtime_file()
    rf.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "pid": os.getpid(),
        "port": port,
        "url": f"http://127.0.0.1:{port}",
        "token": token,
        "started_at": time.time(),
    }
    tmp = rf.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    os.replace(tmp, rf)


def _clear_runtime() -> None:
    rf = _runtime_file()
    try:
        if rf.is_file():
            data = json.loads(rf.read_text(encoding="utf-8"))
            if int(data.get("pid", -1)) == os.getpid():
                rf.unlink(missing_ok=True)
    except Exception:
        pass


def _notify_existing_instance() -> bool:
    """Asks an already-running HearParse desktop instance to raise its window."""
    rf = _runtime_file()
    if not rf.is_file():
        return False
    try:
        data = json.loads(rf.read_text(encoding="utf-8"))
        port = int(data.get("port", 0))
        token = str(data.get("token", ""))
        if port <= 0 or not token:
            return False
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/desktop/activate",
            data=b"{}",
            method="POST",
            headers={
                "Content-Type": "application/json",
                "X-HearParse-Token": token,
            },
        )
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            return resp.status == 200
    except Exception:
        return False


class _SingleInstanceGuard:
    """Windows named mutex preventing duplicate desktop app instances."""

    def __init__(self, name: str = "Local\\HearParse.Desktop.SingleInstance.v1") -> None:
        self._name = name
        self._handle: Any = None
        self.already_running = False

    def acquire(self) -> bool:
        if sys.platform != "win32":
            return True
        # Allow isolated test runs with custom HEARPARSE_DATA_DIR to coexist safely
        custom_dir = os.environ.get("HEARPARSE_DATA_DIR", "").strip()
        mutex_name = self._name
        if custom_dir:
            import hashlib

            digest = hashlib.sha1(custom_dir.lower().encode("utf-8")).hexdigest()[:12]
            mutex_name = f"{self._name}.{digest}"
        kernel32 = ctypes.windll.kernel32
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        handle = kernel32.CreateMutexW(None, False, mutex_name)
        last_err = kernel32.GetLastError()
        self._handle = handle
        ERROR_ALREADY_EXISTS = 183
        if last_err == ERROR_ALREADY_EXISTS:
            self.already_running = True
            return False
        return True

    def release(self) -> None:
        if sys.platform == "win32" and self._handle:
            try:
                ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._handle))
            except Exception:
                pass
            self._handle = None


def _is_port_free(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def _pick_port(preferred: int = 8765) -> int:
    if _is_port_free(preferred):
        return preferred
    for p in range(max(1025, preferred + 1), min(65535, preferred + 35)):
        if _is_port_free(p):
            return p
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_server_ready(port: int, timeout_sec: float = 15.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    url = f"http://127.0.0.1:{port}/api/version"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.6) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.08)
    return False


def _open_folder_in_os(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(path))  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def _set_windows_app_id(app_id: str = "HearParse.Desktop.App.1") -> None:
    """Ensures Windows taskbar groups the window under HearParse's own icon."""
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def _start_uvicorn_thread(app: Any, port: int, logger: logging.Logger) -> tuple[Any, threading.Thread]:
    import uvicorn

    config = uvicorn.Config(
        app,
        host="127.0.0.1",
        port=port,
        log_level="warning",
        access_log=False,
        log_config=None,
    )
    server = uvicorn.Server(config)
    # Disable uvicorn's own signal handlers since desktop shell owns lifecycle
    server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

    def _run() -> None:
        try:
            server.run()
        except Exception:
            logger.exception("Embedded uvicorn server exited unexpectedly")

    th = threading.Thread(target=_run, daemon=True, name="hearparse-uvicorn")
    th.start()
    return server, th


def _run_server_only(port_arg: Optional[int], open_browser: bool, logger: logging.Logger) -> int:
    from backend import server as srv
    from backend.paths import get_version

    preferred = port_arg or int(os.environ.get("HEARPARSE_PORT") or os.environ.get("COPILOT_PORT") or "8765")
    port = _pick_port(preferred)
    token = secrets.token_hex(16)
    uv_server, uv_thread = _start_uvicorn_thread(srv.app, port, logger)

    if not _wait_server_ready(port):
        logger.error("Server failed to start on port %d", port)
        return 1

    _write_runtime(port, token)
    logger.info("HearParse v%s server-only running at http://127.0.0.1:%d", get_version(), port)
    try:
        print(f"HEARPARSE_READY http://127.0.0.1:{port}", flush=True)
    except Exception:
        pass
    if open_browser:
        webbrowser.open(f"http://127.0.0.1:{port}/")

    try:
        while uv_thread.is_alive():
            uv_thread.join(timeout=0.5)
    except KeyboardInterrupt:
        logger.info("Shutting down server-only mode...")
    finally:
        try:
            srv.audio_mgr.stop()
        except Exception:
            pass
        uv_server.should_exit = True
        uv_thread.join(timeout=3.0)
        _clear_runtime()
    return 0


def run_desktop(port_arg: Optional[int] = None, no_tray: bool = False) -> int:
    _ensure_safe_stdio()
    _set_windows_app_id()
    logger = _configure_logging()

    # Disable hf-xet early before any ASR code runs
    os.environ["HF_HUB_DISABLE_XET"] = "1"

    guard = _SingleInstanceGuard()
    if not guard.acquire():
        logger.info("Another HearParse instance is already running; activating existing window.")
        _notify_existing_instance()
        return 0

    from backend import server as srv
    from backend.paths import get_icon_ico, get_user_data_dir, get_version

    preferred = port_arg or int(os.environ.get("HEARPARSE_PORT") or os.environ.get("COPILOT_PORT") or "8765")
    port = _pick_port(preferred)
    token = secrets.token_hex(16)
    url = f"http://127.0.0.1:{port}/"
    version = get_version()
    logger.info("Launching 听析 (HearParse) v%s on %s", version, url)

    uv_server, uv_thread = _start_uvicorn_thread(srv.app, port, logger)
    if not _wait_server_ready(port, timeout_sec=18.0):
        logger.error("Embedded FastAPI backend failed to respond on port %d", port)
        guard.release()
        return 1

    _write_runtime(port, token)

    try:
        import webview
    except Exception as exc:
        logger.warning("pywebview unavailable (%s); falling back to browser mode.", exc)
        guard.release()
        webbrowser.open(url)
        try:
            while uv_thread.is_alive():
                uv_thread.join(timeout=0.5)
        except KeyboardInterrupt:
            pass
        finally:
            try:
                srv.audio_mgr.stop()
            except Exception:
                pass
            uv_server.should_exit = True
            uv_thread.join(timeout=3.0)
            _clear_runtime()
        return 0

    quitting = threading.Event()
    tray_hint_shown = False
    tray_icon_holder: dict[str, Any] = {"icon": None}

    icon_path = get_icon_ico()
    window = webview.create_window(
        title=f"听析 HearParse · 会议声音到需求规格",
        url=url,
        width=1420,
        height=880,
        min_size=(960, 620),
        resizable=True,
        background_color="#f5f5f7",
        text_select=True,
        confirm_close=False,
    )

    def _show_window() -> None:
        try:
            window.show()
            window.restore()
            # Brief topmost pulse nudges window above unfocused apps on Windows
            if sys.platform == "win32":
                window.on_top = True
                window.on_top = False
        except Exception:
            logger.exception("Failed to show/restore main window")

    def _quit_app() -> None:
        if quitting.is_set():
            return
        quitting.set()
        logger.info("User requested quit; stopping audio, server, and tray...")
        try:
            srv.audio_mgr.stop()
        except Exception:
            pass
        try:
            ti = tray_icon_holder.get("icon")
            if ti is not None:
                ti.stop()
        except Exception:
            pass
        try:
            window.destroy()
        except Exception:
            pass

    def _on_closing() -> bool:
        nonlocal tray_hint_shown
        if quitting.is_set() or tray_icon_holder.get("icon") is None:
            return True
        # Minimize to system tray so active meeting recording continues seamlessly
        try:
            window.hide()
            if not tray_hint_shown:
                tray_hint_shown = True
                ti = tray_icon_holder.get("icon")
                if ti is not None and getattr(ti, "HAS_NOTIFICATION", False):
                    msg = (
                        "正在后台继续收听会议，点击托盘图标恢复窗口。"
                        if srv.audio_mgr.is_running
                        else "听析已最小化到系统托盘，点击图标恢复，右键可退出。"
                    )
                    try:
                        ti.notify(msg, "听析 HearParse")
                    except Exception:
                        pass
        except Exception:
            return True
        return False

    window.events.closing += _on_closing

    # Inject native OS folder dialog through pywebview (no tkinter popup)
    def _native_folder_picker(initial_dir: str) -> str:
        try:
            dialog_type = getattr(getattr(webview, "FileDialog", None), "FOLDER", None)
            if dialog_type is None:
                dialog_type = getattr(webview, "FOLDER_DIALOG")
            res = window.create_file_dialog(dialog_type, directory=initial_dir or str(Path.home()))
            if res and len(res) > 0:
                return str(res[0])
            return ""
        except Exception:
            logger.exception("pywebview folder picker failed")
            return ""

    srv.set_folder_picker(_native_folder_picker)
    srv.set_desktop_activator(token, _show_window)

    def _quick_toggle_from_shell(source: str = "tray") -> None:
        try:
            res = srv.quick_toggle_meeting_from_thread(source=source)
            action = str(res.get("action") or "")
            msg = str(res.get("message") or "")
            if action in ("started", "need_workspace", "error"):
                _show_window()
            ti = tray_icon_holder.get("icon")
            if ti is not None and getattr(ti, "HAS_NOTIFICATION", False) and msg:
                try:
                    ti.notify(msg, "听析 HearParse · 应急开会")
                except Exception:
                    pass
        except Exception:
            logger.exception("Quick meeting toggle failed")

    def _quick_toggle_label() -> str:
        hk = str(srv.workspace_mgr.config.get("quick_hotkey", "") or "").strip()
        suffix = f" ({hk})" if hk else ""
        if srv.audio_mgr.is_running:
            return f"停止会议收听{suffix}"
        return f"一键应急开会 · 收听+连 AI{suffix}"

    # Start native Windows system tray icon in background thread (zero LGPL dependencies)
    if not no_tray and sys.platform == "win32":
        try:
            from desktop.win_tray import TrayItem, WinTrayIcon

            items = [
                TrayItem(
                    label="一键应急开会 · 收听+连 AI",
                    label_fn=_quick_toggle_label,
                    callback=lambda: _quick_toggle_from_shell("tray"),
                ),
                TrayItem(separator=True),
                TrayItem("显示主窗口", _show_window, default=True),
                TrayItem(f"在浏览器中打开 (:{port})", lambda: webbrowser.open(url)),
                TrayItem("打开数据目录", lambda: _open_folder_in_os(get_user_data_dir())),
                TrayItem(separator=True),
                TrayItem(f"版本 v{version}", enabled=False),
                TrayItem("退出听析", _quit_app),
            ]
            ti = WinTrayIcon(
                tooltip=f"听析 HearParse v{version}",
                icon_path=icon_path if icon_path.is_file() else None,
                items=items,
            )
            if ti.run_detached():
                tray_icon_holder["icon"] = ti

                def _update_hotkey(hk_str: str) -> tuple[bool, str]:
                    return ti.set_hotkey(hk_str, lambda: _quick_toggle_from_shell("hotkey"))

                srv.set_hotkey_updater(_update_hotkey)
                saved_hk = str(srv.workspace_mgr.config.get("quick_hotkey", "Ctrl+Alt+L") or "").strip()
                hk_ok, hk_msg = _update_hotkey(saved_hk)
                srv.set_hotkey_status(True, bool(hk_ok and saved_hk), saved_hk, hk_msg)
                logger.info("Global hotkey setup (%s): %s", saved_hk or "off", hk_msg)
            else:
                logger.warning("Native Windows tray failed to initialize; closing window will exit app.")
        except Exception as exc:
            logger.warning("System tray disabled (%s); closing window will exit app.", exc)
    else:
        srv.set_hotkey_status(False, False, str(srv.workspace_mgr.config.get("quick_hotkey", "") or ""), "托盘已禁用，全局热键未启用")

    storage_dir = get_user_data_dir() / "webview"
    storage_dir.mkdir(parents=True, exist_ok=True)
    start_kwargs: dict[str, Any] = {
        "debug": bool(os.environ.get("HEARPARSE_DEBUG")),
        "private_mode": False,
        "storage_path": str(storage_dir),
    }
    if sys.platform == "win32":
        start_kwargs["gui"] = "edgechromium"
    if icon_path.is_file():
        start_kwargs["icon"] = str(icon_path)

    try:
        webview.start(**start_kwargs)
    except TypeError:
        # Older pywebview versions on Windows do not accept `icon=` in start()
        start_kwargs.pop("icon", None)
        webview.start(**start_kwargs)
    finally:
        quitting.set()
        srv.set_folder_picker(None)
        srv.set_desktop_activator("", None)
        srv.set_hotkey_updater(None)
        try:
            ti = tray_icon_holder.get("icon")
            if ti is not None:
                ti.stop()
        except Exception:
            pass
        try:
            srv.audio_mgr.stop()
        except Exception:
            pass
        uv_server.should_exit = True
        uv_thread.join(timeout=3.0)
        _clear_runtime()
        guard.release()
        logger.info("HearParse exited cleanly.")
    return 0


def main() -> int:
    cli_rc = _maybe_run_cli_submode()
    if cli_rc is not None:
        return cli_rc

    parser = argparse.ArgumentParser(prog="HearParse", description="听析 (HearParse) 桌面端")
    parser.add_argument("--port", type=int, default=None, help="Preferred localhost port (default 8765)")
    parser.add_argument("--server-only", action="store_true", help="Run local backend without GUI window")
    parser.add_argument("--open-browser", action="store_true", help="Open system browser with --server-only")
    parser.add_argument("--no-tray", action="store_true", help="Exit directly on window close instead of tray")
    args = parser.parse_args()

    if args.server_only:
        _ensure_safe_stdio()
        os.environ["HF_HUB_DISABLE_XET"] = "1"
        logger = _configure_logging()
        return _run_server_only(args.port, args.open_browser, logger)

    return run_desktop(port_arg=args.port, no_tray=args.no_tray)


if __name__ == "__main__":
    raise SystemExit(main())
