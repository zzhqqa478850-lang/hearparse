"""Zero-dependency native Windows system tray icon built on Win32 Shell_NotifyIconW.

Replaces `pystray` (LGPL-3.0) with direct Windows API calls via stdlib `ctypes`
so binary distributions carry no LGPL runtime dependency. Supports:
- Crisp DPI-appropriate `.ico` loading (`LR_LOADFROMFILE | LR_DEFAULTSIZE`)
- Left-click / double-click default action (restore window)
- Right-click native popup menu (default bold item, disabled items, separators)
- Balloon/toast notification (`NIF_INFO`)
- Automatic icon re-registration when `explorer.exe` restarts (`TaskbarCreated`)
- Thread-safe `run_detached()` and `stop()` lifecycle
"""
from __future__ import annotations

import ctypes
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Sequence

if sys.platform == "win32":
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    shell32 = ctypes.windll.shell32
    kernel32 = ctypes.windll.kernel32

    LRESULT = ctypes.c_ssize_t
    WPARAM = ctypes.c_size_t
    LPARAM = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

    WM_DESTROY = 0x0002
    WM_CLOSE = 0x0010
    WM_COMMAND = 0x0111
    WM_HOTKEY = 0x0312
    WM_LBUTTONUP = 0x0202
    WM_LBUTTONDBLCLK = 0x0203
    WM_RBUTTONUP = 0x0205
    WM_CONTEXTMENU = 0x007B
    WM_USER = 0x0400
    WM_TRAY = WM_USER + 20
    WM_SET_HOTKEY = WM_USER + 21

    MOD_ALT = 0x0001
    MOD_CONTROL = 0x0002
    MOD_SHIFT = 0x0004
    MOD_WIN = 0x0008
    MOD_NOREPEAT = 0x4000
    _HOTKEY_ID = 1

    NIM_ADD = 0x00000000
    NIM_MODIFY = 0x00000001
    NIM_DELETE = 0x00000002

    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004
    NIF_INFO = 0x00000010
    NIIF_INFO = 0x00000001

    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x0010
    LR_SHARED = 0x8000
    IDI_APPLICATION = 32512
    SM_CXSMICON = 49
    SM_CYSMICON = 50

    MF_STRING = 0x0000
    MF_GRAYED = 0x0001
    MF_SEPARATOR = 0x0800
    TPM_RIGHTBUTTON = 0x0002
    TPM_NONOTIFY = 0x0080
    TPM_RETURNCMD = 0x0100

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", wintypes.DWORD),
            ("Data2", wintypes.WORD),
            ("Data3", wintypes.WORD),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class _WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class _NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", _GUID),
            ("hBalloonIcon", wintypes.HICON),
        ]

    # Explicit 64-bit safe prototypes
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterWindowMessageW.restype = wintypes.UINT
    user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wintypes.ATOM
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.UnregisterClassW.restype = wintypes.BOOL
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
    user32.PostMessageW.restype = wintypes.BOOL
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.PostQuitMessage.restype = None
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.TranslateMessage.restype = wintypes.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.LoadImageW.restype = wintypes.HANDLE
    user32.DestroyIcon.argtypes = [wintypes.HICON]
    user32.DestroyIcon.restype = wintypes.BOOL
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.CreatePopupMenu.argtypes = []
    user32.CreatePopupMenu.restype = wintypes.HMENU
    user32.DestroyMenu.argtypes = [wintypes.HMENU]
    user32.DestroyMenu.restype = wintypes.BOOL
    user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.AppendMenuW.restype = wintypes.BOOL
    user32.SetMenuDefaultItem.argtypes = [wintypes.HMENU, wintypes.UINT, wintypes.UINT]
    user32.SetMenuDefaultItem.restype = wintypes.BOOL
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.TrackPopupMenu.argtypes = [
        wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, wintypes.HWND, ctypes.c_void_p,
    ]
    user32.TrackPopupMenu.restype = wintypes.BOOL
    shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)]
    shell32.Shell_NotifyIconW.restype = wintypes.BOOL
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL


def parse_hotkey(hotkey_str: str) -> Optional[tuple[int, int, str]]:
    """Parses strings like 'Ctrl+Alt+L' into `(modifiers, vk, normalized_label)`."""
    raw = (hotkey_str or "").strip()
    if not raw:
        return None
    parts = [p.strip() for p in raw.replace(" ", "").split("+") if p.strip()]
    if len(parts) < 2:
        return None
    mods = 0
    mod_names: list[str] = []
    key_part = parts[-1]
    for tok in parts[:-1]:
        tl = tok.lower()
        if tl in ("ctrl", "control"):
            if not (mods & 0x0002):
                mods |= 0x0002
                mod_names.append("Ctrl")
        elif tl == "alt":
            if not (mods & 0x0001):
                mods |= 0x0001
                mod_names.append("Alt")
        elif tl == "shift":
            if not (mods & 0x0004):
                mods |= 0x0004
                mod_names.append("Shift")
        elif tl in ("win", "meta", "super"):
            if not (mods & 0x0008):
                mods |= 0x0008
                mod_names.append("Win")
        else:
            return None
    if mods == 0:
        return None
    ku = key_part.upper()
    vk = 0
    key_label = ku
    if len(ku) == 1 and ("A" <= ku <= "Z" or "0" <= ku <= "9"):
        vk = ord(ku)
    elif ku.startswith("F") and ku[1:].isdigit():
        num = int(ku[1:])
        if 1 <= num <= 12:
            vk = 0x70 + (num - 1)
    elif ku == "SPACE":
        vk = 0x20
        key_label = "Space"
    if vk == 0:
        return None
    return (mods | 0x4000, vk, "+".join([*mod_names, key_label]))


@dataclass(frozen=True)
class TrayItem:
    label: str = ""
    callback: Optional[Callable[[], None]] = None
    enabled: bool = True
    default: bool = False
    separator: bool = False
    label_fn: Optional[Callable[[], str]] = None


class WinTrayIcon:
    """Windows system tray icon running its own lightweight Win32 message loop."""

    HAS_NOTIFICATION = sys.platform == "win32"

    def __init__(
        self,
        tooltip: str,
        icon_path: Optional[Path],
        items: Sequence[TrayItem],
        class_prefix: str = "HearParseTray",
    ) -> None:
        self._tooltip = (tooltip or "HearParse")[:127]
        self._icon_path = Path(icon_path) if icon_path else None
        self._items = list(items)
        self._class_name = f"{class_prefix}_{id(self)}"
        self._hwnd: int = 0
        self._hicon: int = 0
        self._owns_icon: bool = False
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()
        self._started_ok = False
        self._stopped = threading.Event()
        self._lock = threading.Lock()
        self._wndproc_ref = None  # Keep WNDPROC callback alive against GC
        self._taskbar_msg: int = 0
        self._default_cb: Optional[Callable[[], None]] = None
        self._hotkey_cb: Optional[Callable[[], None]] = None
        self._hotkey_registered: bool = False
        self._hotkey_req: Optional[dict[str, object]] = None
        for it in self._items:
            if it.default and it.callback is not None:
                self._default_cb = it.callback
                break

    def run_detached(self, timeout: float = 3.0) -> bool:
        if sys.platform != "win32":
            return False
        self._thread = threading.Thread(target=self._loop, name="hearparse-tray", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=timeout)
        return self._started_ok

    def notify(self, message: str, title: str = "") -> None:
        if sys.platform != "win32" or self._stopped.is_set():
            return
        with self._lock:
            hwnd = self._hwnd
            hicon = self._hicon
        if not hwnd:
            return
        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_INFO
        nid.hIcon = hicon
        nid.szInfo = (message or "")[:255]
        nid.szInfoTitle = (title or self._tooltip)[:63]
        nid.dwInfoFlags = NIIF_INFO
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))

    def set_hotkey(self, hotkey_str: str, callback: Optional[Callable[[], None]]) -> tuple[bool, str]:
        """Thread-safely registers, updates, or disables the global Windows hotkey."""
        if sys.platform != "win32":
            return False, "当前平台不支持 Windows 全局热键"
        if self._stopped.is_set():
            return False, "托盘未运行"
        with self._lock:
            hwnd = self._hwnd
        if not hwnd:
            return False, "托盘窗口未就绪"

        hk = (hotkey_str or "").strip()
        parsed = parse_hotkey(hk) if hk else None
        if hk and parsed is None:
            return False, f"无效快捷键格式：{hk}（需包含 Ctrl/Alt/Shift + 字母/数字/F1-F12）"

        done = threading.Event()
        req: dict[str, object] = {
            "parsed": parsed,
            "raw": hk,
            "callback": callback,
            "done": done,
            "ok": False,
            "message": "",
        }
        with self._lock:
            self._hotkey_req = req
        user32.PostMessageW(hwnd, WM_SET_HOTKEY, 0, 0)
        if not done.wait(timeout=2.0):
            return False, "注册全局热键超时"
        return bool(req["ok"]), str(req["message"])

    def _apply_hotkey_on_thread(self, hwnd: int) -> None:
        with self._lock:
            req = self._hotkey_req
            self._hotkey_req = None
        if req is None:
            return
        try:
            if self._hotkey_registered:
                user32.UnregisterHotKey(hwnd, _HOTKEY_ID)
                self._hotkey_registered = False
            parsed = req.get("parsed")
            if parsed is None:
                self._hotkey_cb = None
                req["ok"] = True
                req["message"] = "已关闭全局快捷键"
                return
            mods, vk, label = parsed  # type: ignore[misc]
            ok = bool(user32.RegisterHotKey(hwnd, _HOTKEY_ID, mods, vk))
            if ok:
                self._hotkey_registered = True
                self._hotkey_cb = req.get("callback")  # type: ignore[assignment]
                req["ok"] = True
                req["message"] = f"已生效：{label}（任意窗口一键开始/停止应急开会）"
            else:
                self._hotkey_cb = None
                req["ok"] = False
                req["message"] = f"快捷键 {label} 已被其他软件占用，请在设置中更换"
        except Exception as exc:
            req["ok"] = False
            req["message"] = f"注册热键失败：{exc}"
        finally:
            done = req.get("done")
            if isinstance(done, threading.Event):
                done.set()

    def stop(self) -> None:
        if sys.platform != "win32" or self._stopped.is_set():
            return
        self._stopped.set()
        with self._lock:
            hwnd = self._hwnd
        if hwnd:
            try:
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        th = self._thread
        if th is not None and th.is_alive() and th is not threading.current_thread():
            th.join(timeout=2.0)

    def _load_hicon(self) -> tuple[int, bool]:
        if self._icon_path and self._icon_path.is_file():
            cx = user32.GetSystemMetrics(SM_CXSMICON) or 16
            cy = user32.GetSystemMetrics(SM_CYSMICON) or 16
            h = user32.LoadImageW(None, str(self._icon_path), IMAGE_ICON, cx, cy, LR_LOADFROMFILE)
            if h:
                return int(h), True
        # Fallback to standard Windows application icon
        h = user32.LoadImageW(None, ctypes.cast(IDI_APPLICATION, wintypes.LPCWSTR), IMAGE_ICON, 0, 0, LR_SHARED)
        return int(h or 0), False

    def _add_icon(self, hwnd: int, hicon: int) -> bool:
        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = hicon
        nid.szTip = self._tooltip
        return bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))

    def _delete_icon(self, hwnd: int) -> None:
        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))

    def _invoke(self, cb: Optional[Callable[[], None]]) -> None:
        if cb is None:
            return
        # Run user callbacks off the Win32 message thread so window.destroy()/stop() never deadlocks
        threading.Thread(target=cb, daemon=True, name="hearparse-tray-cb").start()

    def _show_menu(self, hwnd: int) -> None:
        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            return
        callbacks: dict[int, Callable[[], None]] = {}
        try:
            cmd_id = 1001
            for it in self._items:
                if it.separator:
                    user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                    continue
                flags = MF_STRING | (0 if it.enabled else MF_GRAYED)
                text = it.label
                if it.label_fn is not None:
                    try:
                        text = it.label_fn()
                    except Exception:
                        text = it.label
                user32.AppendMenuW(hmenu, flags, cmd_id, text)
                if it.default:
                    user32.SetMenuDefaultItem(hmenu, cmd_id, 0)
                if it.enabled and it.callback is not None:
                    callbacks[cmd_id] = it.callback
                cmd_id += 1

            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            chosen = user32.TrackPopupMenu(
                hmenu,
                TPM_RIGHTBUTTON | TPM_NONOTIFY | TPM_RETURNCMD,
                pt.x,
                pt.y,
                0,
                hwnd,
                None,
            )
            # Per MSDN Q135788, post benign message so the menu dismisses cleanly
            user32.PostMessageW(hwnd, 0, 0, 0)
            if chosen and chosen in callbacks:
                self._invoke(callbacks[chosen])
        finally:
            user32.DestroyMenu(hmenu)

    def _loop(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        self._taskbar_msg = user32.RegisterWindowMessageW("TaskbarCreated")

        def _wndproc(hwnd: int, msg: int, wparam: int, lparam: int) -> int:
            if msg == WM_TRAY:
                ev = lparam & 0xFFFF
                if ev in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self._invoke(self._default_cb)
                    return 0
                if ev in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._show_menu(hwnd)
                    return 0
            elif msg == WM_HOTKEY and wparam == _HOTKEY_ID:
                self._invoke(self._hotkey_cb)
                return 0
            elif msg == WM_SET_HOTKEY:
                self._apply_hotkey_on_thread(hwnd)
                return 0
            elif self._taskbar_msg and msg == self._taskbar_msg:
                if self._hicon:
                    self._add_icon(hwnd, self._hicon)
                return 0
            elif msg == WM_CLOSE:
                if self._hotkey_registered:
                    try:
                        user32.UnregisterHotKey(hwnd, _HOTKEY_ID)
                    except Exception:
                        pass
                    self._hotkey_registered = False
                self._delete_icon(hwnd)
                user32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return int(user32.DefWindowProcW(hwnd, msg, wparam, lparam))

        self._wndproc_ref = WNDPROC(_wndproc)
        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.lpszClassName = self._class_name

        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            self._ready.set()
            return

        hwnd = 0
        try:
            hwnd = user32.CreateWindowExW(
                0, self._class_name, "HearParseTray", 0,
                0, 0, 0, 0,
                None, None, hinst, None,
            )
            if not hwnd:
                self._ready.set()
                return

            hicon, owns = self._load_hicon()
            with self._lock:
                self._hwnd = int(hwnd)
                self._hicon = hicon
                self._owns_icon = owns

            self._started_ok = self._add_icon(int(hwnd), hicon)
            if not self._started_ok:
                user32.DestroyWindow(hwnd)
                return
            self._ready.set()

            msg = wintypes.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            with self._lock:
                if self._hwnd:
                    try:
                        self._delete_icon(self._hwnd)
                    except Exception:
                        pass
                    self._hwnd = 0
                if self._hicon and self._owns_icon:
                    try:
                        user32.DestroyIcon(self._hicon)
                    except Exception:
                        pass
                self._hicon = 0
                self._owns_icon = False
            try:
                user32.UnregisterClassW(self._class_name, hinst)
            except Exception:
                pass
            self._ready.set()
