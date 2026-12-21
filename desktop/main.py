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
    use_frameless = sys.platform == "win32"

    class _DesktopWindowApi:
        """Bridge exposed to frontend/index.html for integrated Win11 window chrome."""

        def __init__(self) -> None:
            self._window: Any = None
            self._resize_origin: tuple[int, int, int, int, int, int, int, int] | None = None
            self._pending_resize = False
            self._pending_dir = ""
            self._is_on_top = False
            self._is_compact = False
            self._compact_auto_pinned = False
            self._normal_bounds: tuple[int, int, int, int, bool] | None = None
            self._normal_min_size: tuple[int, int] | None = None

        def _bind(self, win: Any) -> None:
            self._window = win

        def _invoke_ui(self, fn: Any) -> None:
            win = self._window
            if win is None:
                return
            form = getattr(win, "native", None)
            if form is None:
                try:
                    fn(None)
                except Exception:
                    logger.debug("Window action fallback failed", exc_info=True)
                return
            try:
                from System import Action

                def _wrapped() -> None:
                    try:
                        if not getattr(form, "IsDisposed", False):
                            fn(form)
                    except Exception:
                        logger.debug("Window UI callback error", exc_info=True)

                form.BeginInvoke(Action(_wrapped))
            except Exception:
                logger.debug("BeginInvoke failed", exc_info=True)

        @staticmethod
        def _hwnd(form: Any) -> int:
            try:
                return int(form.Handle.ToInt64())
            except Exception:
                return int(form.Handle.ToInt32())

        @staticmethod
        def _set_win11_corners(hwnd: int, maximized: bool) -> None:
            if sys.platform != "win32" or not hwnd:
                return
            try:
                import ctypes

                dwm = ctypes.windll.dwmapi
                # DWMWA_WINDOW_CORNER_PREFERENCE = 33; 1 = DONOTROUND, 2 = ROUND
                pref = ctypes.c_int(1 if maximized else 2)
                dwm.DwmSetWindowAttribute(
                    ctypes.c_void_p(hwnd),
                    ctypes.c_uint(33),
                    ctypes.byref(pref),
                    ctypes.sizeof(pref),
                )
            except Exception:
                pass

        @staticmethod
        def _sync_working_area(form: Any) -> None:
            try:
                import System.Drawing as Drawing
                import System.Windows.Forms as WinForms

                scr = WinForms.Screen.FromHandle(form.Handle)
                wa = scr.WorkingArea
                sb = scr.Bounds
                form.MaximizedBounds = Drawing.Rectangle(
                    int(wa.X - sb.X),
                    int(wa.Y - sb.Y),
                    int(wa.Width),
                    int(wa.Height),
                )
            except Exception:
                pass

        def _notify_js_maximized(self, is_max: bool) -> None:
            win = self._window
            if win is None:
                return
            try:
                val = "true" if is_max else "false"
                win.evaluate_js(f"window.__hpSetMaximized && window.__hpSetMaximized({val})")
            except Exception:
                pass

        def _apply_chrome(self) -> None:
            if not use_frameless:
                return

            def _apply(form: Any) -> None:
                if form is None:
                    return
                import ctypes
                import ctypes.wintypes as wt
                import System.Windows.Forms as WinForms

                hwnd = self._hwnd(form)
                user32 = ctypes.windll.user32
                user32.GetWindowLongW.argtypes = [wt.HWND, ctypes.c_int]
                user32.GetWindowLongW.restype = wt.LONG
                user32.SetWindowLongW.argtypes = [wt.HWND, ctypes.c_int, wt.LONG]
                user32.SetWindowLongW.restype = wt.LONG
                user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
                user32.SendMessageW.restype = ctypes.c_ssize_t
                user32.SetWindowPos.argtypes = [wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT]
                user32.SetWindowPos.restype = wt.BOOL
                GWL_STYLE = -16
                WS_MINIMIZEBOX = 0x00020000
                WS_MAXIMIZEBOX = 0x00010000
                WS_SYSMENU = 0x00080000
                style = int(user32.GetWindowLongW(hwnd, GWL_STYLE))
                new_style = style | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU
                if new_style != style:
                    user32.SetWindowLongW(hwnd, GWL_STYLE, new_style)
                self._sync_working_area(form)
                is_max = form.WindowState == WinForms.FormWindowState.Maximized
                self._set_win11_corners(hwnd, is_max)

            self._invoke_ui(_apply)

        def _sync_state(self, is_max: bool) -> None:
            if use_frameless:
                def _upd(form: Any) -> None:
                    if form is None:
                        return
                    self._sync_working_area(form)
                    self._set_win11_corners(self._hwnd(form), is_max)

                self._invoke_ui(_upd)
            self._notify_js_maximized(is_max)

        @staticmethod
        def _scale_px(form: Any, logical_px: int) -> int:
            dpi = 96
            if form is not None:
                try:
                    raw = int(getattr(form, "DeviceDpi", 96) or 96)
                    dpi = max(96, min(384, raw))
                except Exception:
                    dpi = 96
            return max(1, int(round(logical_px * dpi / 96.0)))

        def _notify_js_flags(self, is_max: Optional[bool] = None) -> None:
            win = self._window
            if win is None:
                return
            payload: dict[str, Any] = {
                "desktop": use_frameless,
                "on_top": self._is_on_top,
                "compact": self._is_compact,
            }
            if is_max is not None:
                payload["maximized"] = bool(is_max)

            def _push() -> None:
                try:
                    encoded = json.dumps(payload)
                    win.evaluate_js(f"window.__hpSetWindowFlags && window.__hpSetWindowFlags({encoded})")
                except Exception:
                    pass

            threading.Thread(target=_push, daemon=True).start()

        def _apply_topmost(self, form: Any, enabled: bool) -> None:
            flag = bool(enabled)
            if form is not None and sys.platform == "win32":
                form.TopMost = flag
            elif self._window is not None:
                self._window.on_top = flag

        def _exit_compact_on_form(self, form: Any, *, restore_bounds: bool) -> bool:
            """Resets compact minimum size (and optionally saved bounds). Returns restored maximized state."""
            import ctypes
            import System.Drawing as Drawing
            import System.Windows.Forms as WinForms

            was_max = False
            self._is_compact = False
            if self._normal_min_size is not None:
                mw, mh = self._normal_min_size
            else:
                mw, mh = self._scale_px(form, 960), self._scale_px(form, 620)
            form.MinimumSize = Drawing.Size(int(mw), int(mh))
            saved = self._normal_bounds
            self._normal_bounds = None
            if restore_bounds and saved is not None:
                sx, sy, sw, sh, was_max = saved
                scr = WinForms.Screen.FromHandle(form.Handle)
                wa = scr.WorkingArea
                nw = max(int(mw), min(int(sw), int(wa.Width)))
                nh = max(int(mh), min(int(sh), int(wa.Height)))
                nx = max(int(wa.Left), min(int(sx), int(wa.Right - nw)))
                ny = max(int(wa.Top), min(int(sy), int(wa.Bottom - nh)))
                hwnd = self._hwnd(form)
                form.WindowState = WinForms.FormWindowState.Normal
                ctypes.windll.user32.SetWindowPos(hwnd, 0, nx, ny, nw, nh, 0x0014)
                if was_max:
                    self._sync_working_area(form)
                    form.WindowState = WinForms.FormWindowState.Maximized
                self._set_win11_corners(hwnd, was_max)
            if self._compact_auto_pinned:
                self._compact_auto_pinned = False
                self._is_on_top = False
                self._apply_topmost(form, False)
            return was_max

        def get_state(self) -> dict[str, bool]:
            win = self._window
            form = getattr(win, "native", None) if win is not None else None
            is_max = False
            if form is not None and sys.platform == "win32":
                try:
                    import System.Windows.Forms as WinForms

                    is_max = form.WindowState == WinForms.FormWindowState.Maximized
                except Exception:
                    pass
            return {
                "desktop": use_frameless,
                "maximized": bool(is_max),
                "on_top": bool(self._is_on_top),
                "compact": bool(self._is_compact),
            }

        def set_on_top(self, enabled: bool) -> dict[str, bool]:
            flag = bool(enabled)
            self._is_on_top = flag
            self._compact_auto_pinned = False

            def _pin(form: Any) -> None:
                self._apply_topmost(form, flag)
                self._notify_js_flags()

            self._invoke_ui(_pin)
            return {"desktop": use_frameless, "on_top": self._is_on_top, "compact": self._is_compact}

        def toggle_on_top(self) -> dict[str, bool]:
            return self.set_on_top(not self._is_on_top)

        def set_compact_mode(self, enabled: bool) -> dict[str, bool]:
            target = bool(enabled)
            if target == self._is_compact:
                self._notify_js_flags()
                return {"desktop": use_frameless, "on_top": self._is_on_top, "compact": self._is_compact}

            def _apply_compact(form: Any) -> None:
                if form is None or sys.platform != "win32":
                    self._is_compact = target
                    self._notify_js_flags()
                    return
                import ctypes
                import System.Drawing as Drawing
                import System.Windows.Forms as WinForms

                hwnd = self._hwnd(form)
                scr = WinForms.Screen.FromHandle(form.Handle)
                wa = scr.WorkingArea
                if target:
                    if self._normal_min_size is None:
                        cur_mw = int(form.MinimumSize.Width or 0)
                        cur_mh = int(form.MinimumSize.Height or 0)
                        self._normal_min_size = (
                            cur_mw if cur_mw > 0 else self._scale_px(form, 960),
                            cur_mh if cur_mh > 0 else self._scale_px(form, 620),
                        )
                    was_max = form.WindowState == WinForms.FormWindowState.Maximized
                    if was_max:
                        rb = form.RestoreBounds
                        bx = int(rb.Left) if rb.Width > 0 else int(form.Left)
                        by = int(rb.Top) if rb.Height > 0 else int(form.Top)
                        bw = int(rb.Width) if rb.Width > 0 else self._scale_px(form, 1420)
                        bh = int(rb.Height) if rb.Height > 0 else self._scale_px(form, 880)
                        self._normal_bounds = (bx, by, bw, bh, True)
                        form.WindowState = WinForms.FormWindowState.Normal
                    else:
                        self._normal_bounds = (
                            int(form.Left),
                            int(form.Top),
                            int(form.Width),
                            int(form.Height),
                            False,
                        )
                    min_cw = min(int(wa.Width), self._scale_px(form, 340))
                    min_ch = min(int(wa.Height), self._scale_px(form, 480))
                    form.MinimumSize = Drawing.Size(min_cw, min_ch)
                    cw = min(int(wa.Width), max(min_cw, self._scale_px(form, 420)))
                    ch = max(min_ch, int(wa.Height))
                    cx = int(wa.Right - cw)
                    cy = int(wa.Top)
                    self._is_compact = True
                    self._set_win11_corners(hwnd, False)
                    ctypes.windll.user32.SetWindowPos(hwnd, 0, cx, cy, cw, ch, 0x0014)
                    if not self._is_on_top:
                        self._is_on_top = True
                        self._compact_auto_pinned = True
                        self._apply_topmost(form, True)
                    self._notify_js_flags(is_max=False)
                else:
                    restored_max = self._exit_compact_on_form(form, restore_bounds=True)
                    self._notify_js_flags(is_max=restored_max)

            self._invoke_ui(_apply_compact)
            return {
                "desktop": use_frameless,
                "on_top": True if (target and not self._is_on_top) else (False if (not target and self._compact_auto_pinned) else self._is_on_top),
                "compact": target,
            }

        def toggle_compact_mode(self) -> dict[str, bool]:
            return self.set_compact_mode(not self._is_compact)

        def start_drag(self, rel_x: float = 0.5) -> None:
            if not use_frameless:
                return
            ratio = max(0.12, min(0.88, float(rel_x if rel_x is not None else 0.5)))

            def _drag(form: Any) -> None:
                if form is None:
                    return
                import ctypes
                import System.Windows.Forms as WinForms

                hwnd = self._hwnd(form)
                if form.WindowState == WinForms.FormWindowState.Maximized:
                    cur = WinForms.Cursor.Position
                    form.WindowState = WinForms.FormWindowState.Normal
                    self._set_win11_corners(hwnd, False)
                    form.Left = int(cur.X - form.Width * ratio)
                    form.Top = int(cur.Y - 22)
                    self._sync_working_area(form)
                user32 = ctypes.windll.user32
                user32.ReleaseCapture()
                # WM_NCLBUTTONDOWN = 0x00A1, HTCAPTION = 2
                user32.SendMessageW(hwnd, 0x00A1, 2, 0)

            self._invoke_ui(_drag)

        def begin_resize(self) -> None:
            if not use_frameless:
                return

            def _begin(form: Any) -> None:
                if form is None:
                    return
                import System.Windows.Forms as WinForms

                if form.WindowState == WinForms.FormWindowState.Maximized:
                    self._resize_origin = None
                    return
                cur = WinForms.Cursor.Position
                if self._is_compact:
                    min_w = max(300, int(form.MinimumSize.Width or self._scale_px(form, 340)))
                    min_h = max(400, int(form.MinimumSize.Height or self._scale_px(form, 480)))
                else:
                    min_w = max(640, int(form.MinimumSize.Width or 960))
                    min_h = max(480, int(form.MinimumSize.Height or 620))
                self._resize_origin = (
                    int(cur.X),
                    int(cur.Y),
                    int(form.Left),
                    int(form.Top),
                    int(form.Width),
                    int(form.Height),
                    min_w,
                    min_h,
                )

            self._invoke_ui(_begin)

        def step_resize(self, direction: str) -> None:
            if not use_frameless or direction not in ("n", "s", "e", "w", "nw", "ne", "sw", "se"):
                return
            self._pending_dir = direction
            if self._pending_resize:
                return
            self._pending_resize = True

            def _step(form: Any) -> None:
                self._pending_resize = False
                origin = self._resize_origin
                if form is None or origin is None:
                    return
                import ctypes
                import System.Windows.Forms as WinForms

                cur = WinForms.Cursor.Position
                sx, sy, ox, oy, ow, oh, min_w, min_h = origin
                dx = int(cur.X) - sx
                dy = int(cur.Y) - sy
                d = self._pending_dir
                nx, ny, nw, nh = ox, oy, ow, oh
                if "e" in d:
                    nw = max(min_w, ow + dx)
                if "s" in d:
                    nh = max(min_h, oh + dy)
                if "w" in d:
                    nw = max(min_w, ow - dx)
                    nx = ox + (ow - nw)
                if "n" in d:
                    nh = max(min_h, oh - dy)
                    ny = oy + (oh - nh)
                # SWP_NOZORDER (0x0004) | SWP_NOACTIVATE (0x0010)
                ctypes.windll.user32.SetWindowPos(
                    self._hwnd(form),
                    0,
                    nx,
                    ny,
                    nw,
                    nh,
                    0x0014,
                )

            self._invoke_ui(_step)

        def end_resize(self) -> None:
            self._resize_origin = None
            self._pending_resize = False

        def minimize(self) -> None:
            def _min(form: Any) -> None:
                if form is not None:
                    import System.Windows.Forms as WinForms

                    form.WindowState = WinForms.FormWindowState.Minimized
                elif self._window is not None:
                    self._window.minimize()

            self._invoke_ui(_min)

        def toggle_maximize(self) -> None:
            def _tog(form: Any) -> None:
                if form is None:
                    return
                import System.Windows.Forms as WinForms

                hwnd = self._hwnd(form)
                self._sync_working_area(form)
                if form.WindowState == WinForms.FormWindowState.Maximized:
                    form.WindowState = WinForms.FormWindowState.Normal
                    self._set_win11_corners(hwnd, False)
                    threading.Thread(target=self._notify_js_maximized, args=(False,), daemon=True).start()
                else:
                    if self._is_compact:
                        self._exit_compact_on_form(form, restore_bounds=False)
                    form.WindowState = WinForms.FormWindowState.Maximized
                    self._set_win11_corners(hwnd, True)
                    self._notify_js_flags(is_max=True)
                    threading.Thread(target=self._notify_js_maximized, args=(True,), daemon=True).start()

            self._invoke_ui(_tog)

        def close(self) -> None:
            def _cls(form: Any) -> None:
                if form is not None:
                    form.Close()
                elif self._window is not None:
                    self._window.destroy()

            self._invoke_ui(_cls)

    win_api = _DesktopWindowApi()
    desktop_url = f"{url.rstrip('/')}/?desktop=1" if use_frameless else url
    icon_path = get_icon_ico()
    window = webview.create_window(
        title="听析 HearParse",
        url=desktop_url,
        js_api=win_api,
        width=1420,
        height=880,
        min_size=(960, 620),
        resizable=True,
        frameless=use_frameless,
        easy_drag=False,
        shadow=True,
        background_color="#f5f5f7",
        text_select=True,
        confirm_close=False,
    )
    win_api._bind(window)
    if use_frameless:
        window.events.shown += win_api._apply_chrome
        window.events.maximized += lambda: win_api._sync_state(True)
        window.events.restored += lambda: win_api._sync_state(False)

    def _show_window() -> None:
        try:
            window.show()
            window.restore()
            # Brief topmost pulse nudges window above unfocused apps without clearing pinned state
            if sys.platform == "win32":
                window.on_top = True
                if not win_api._is_on_top:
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

    def _notify_update_available(info: dict[str, Any]) -> None:
        ti = tray_icon_holder.get("icon")
        if ti is None or not getattr(ti, "HAS_NOTIFICATION", False):
            return
        latest = str(info.get("latest_version") or "").strip()
        curr = str(info.get("current_version") or version).strip()
        if not latest:
            return
        try:
            ti.notify(
                f"发现新版本 v{latest}（当前 v{curr}），打开窗口点击顶栏或「设置 → 检查更新」即可下载。",
                "听析 HearParse · 发现新版本",
            )
        except Exception:
            pass

    def _check_update_from_tray() -> None:
        def _worker() -> None:
            ti = tray_icon_holder.get("icon")
            try:
                req = urllib.request.Request(
                    f"http://127.0.0.1:{port}/api/update/check?force=true",
                    method="GET",
                )
                with urllib.request.urlopen(req, timeout=14.0) as resp:
                    info = json.loads(resp.read().decode("utf-8", errors="replace"))
            except Exception as exc:
                logger.warning("Tray update check failed: %s", exc)
                if ti is not None and getattr(ti, "HAS_NOTIFICATION", False):
                    try:
                        ti.notify("暂时无法连接更新服务，请检查网络后重试。", "听析 HearParse · 检查更新")
                    except Exception:
                        pass
                return

            if not isinstance(info, dict) or not info.get("checked"):
                if ti is not None and getattr(ti, "HAS_NOTIFICATION", False):
                    try:
                        ti.notify("暂时无法连接更新服务，请检查网络后重试。", "听析 HearParse · 检查更新")
                    except Exception:
                        pass
                return

            if info.get("has_update") and info.get("latest_version"):
                latest = str(info.get("latest_version"))
                curr = str(info.get("current_version") or version)
                _show_window()
                try:
                    window.evaluate_js("window.openSettingsModal && window.openSettingsModal('ai', 'updateSettingsRow')")
                except Exception:
                    pass
                if ti is not None and getattr(ti, "HAS_NOTIFICATION", False):
                    try:
                        ti.notify(f"发现新版本 v{latest}（当前 v{curr}），请在设置页点击「前往下载」。", "听析 HearParse · 发现新版本")
                    except Exception:
                        pass
            else:
                curr = str(info.get("current_version") or version)
                if ti is not None and getattr(ti, "HAS_NOTIFICATION", False):
                    try:
                        ti.notify(f"当前已是最新版本 v{curr}。", "听析 HearParse · 检查更新")
                    except Exception:
                        pass

        threading.Thread(target=_worker, daemon=True, name="hearparse-tray-update").start()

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
                TrayItem("检查更新", _check_update_from_tray),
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
                srv.set_update_notifier(_notify_update_available)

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
        srv.set_update_notifier(None)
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
