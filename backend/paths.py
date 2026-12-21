"""Cross-platform path and runtime resolution for 听析 (HearParse).

Separates three completely independent locations:
1. Bundle dir (read-only app assets shipped with HearParse.exe / source repo):
   frontend/index.html, VERSION, assets/icons/, bundled_models/
2. User data dir (writable per-user app data, preserved across upgrades):
   - Source/dev mode: <repo>/data/  (backward-compatible)
   - Frozen Windows:  %LOCALAPPDATA%\\HearParse\\
   - Frozen macOS:    ~/Library/Application Support/HearParse/
   - Frozen Linux:    ${XDG_DATA_HOME:-~/.local/share}/HearParse/
   - Override:        HEARPARSE_DATA_DIR environment variable
3. User project workspace (chosen freely inside the UI, untouched by this module).
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path
from typing import Optional, Tuple

APP_NAME = "HearParse"
APP_DISPLAY_NAME = "听析"
DEFAULT_VERSION = "1.4.1"
GITHUB_REPO = "zzhqqa478850-lang/hearparse"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases/latest"
GITHUB_RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_PAGES_URL = "https://zzhqqa478850-lang.github.io/hearparse"
GITHUB_PAGES_LATEST_URL = f"{GITHUB_PAGES_URL}/latest.json"

_SEMVER_RE = re.compile(r"^\s*[vV]?(\d+)(?:\.(\d+))?(?:\.(\d+))?")


def parse_version_tuple(version_str: str) -> Optional[Tuple[int, int, int]]:
    """Extracts a comparable `(major, minor, patch)` tuple from strings like `v1.1.0` or `1.2`."""
    m = _SEMVER_RE.match(str(version_str or ""))
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2) or 0), int(m.group(3) or 0))


def is_newer_version(latest: str, current: str) -> bool:
    """Returns True strictly when `latest` has a higher numeric semver than `current`."""
    lt = parse_version_tuple(latest)
    ct = parse_version_tuple(current)
    if lt is None or ct is None:
        return False
    return lt > ct


def is_frozen() -> bool:
    """Returns True when running inside a PyInstaller / packaged executable."""
    return bool(getattr(sys, "frozen", False))


def get_platform_key(platform_name: Optional[str] = None) -> str:
    """Normalizes sys.platform into 'win' | 'mac' | 'linux'."""
    plat = (platform_name or sys.platform).lower()
    if plat.startswith("win"):
        return "win"
    if plat == "darwin":
        return "mac"
    return "linux"


def get_bundle_dir() -> Path:
    """Read-only directory holding bundled frontend, VERSION, icons, and scripts."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_app_dir() -> Path:
    """Executable install folder when frozen, or repository root in source mode."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def get_user_data_dir(
    *,
    frozen_override: Optional[bool] = None,
    platform_override: Optional[str] = None,
) -> Path:
    """Writable directory for config.json, logs, and optional on-demand ASR models."""
    env_override = os.environ.get("HEARPARSE_DATA_DIR", "").strip()
    if env_override:
        return Path(env_override).expanduser().resolve()

    frozen = is_frozen() if frozen_override is None else frozen_override
    if not frozen:
        return get_app_dir() / "data"

    plat = get_platform_key(platform_override)
    if plat == "win":
        base = os.environ.get("LOCALAPPDATA", "").strip()
        root = Path(base) if base else (Path.home() / "AppData" / "Local")
        return root / APP_NAME
    if plat == "mac":
        return Path.home() / "Library" / "Application Support" / APP_NAME
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    root = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return root / APP_NAME


def get_config_file() -> Path:
    return get_user_data_dir() / "config.json"


def get_logs_dir() -> Path:
    return get_user_data_dir() / "logs"


def get_user_models_dir() -> Path:
    """Writable directory for user-downloaded optional models (e.g. FireRed)."""
    return get_user_data_dir() / "models"


def get_hf_cache_dir() -> Path:
    """HuggingFace hub cache root used for optional on-demand model downloads.

    Honors explicit HF_HOME; in frozen builds defaults inside user data dir so
    models stay self-contained and survive app upgrades cleanly.
    """
    hf_home = os.environ.get("HF_HOME", "").strip()
    if hf_home:
        return Path(hf_home).expanduser() / "hub"
    if is_frozen():
        return get_user_models_dir() / "hf" / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def get_bundled_models_dirs() -> tuple[Path, ...]:
    """Candidate read-only directories for pre-bundled offline ASR models."""
    candidates: list[Path] = []
    for root in (get_bundle_dir(), get_app_dir()):
        d = root / "bundled_models"
        if d not in candidates:
            candidates.append(d)
    return tuple(candidates)


def get_frontend_dir() -> Path:
    return get_bundle_dir() / "frontend"


def get_frontend_html() -> Path:
    return get_frontend_dir() / "index.html"


def get_icons_dir() -> Path:
    return get_bundle_dir() / "assets" / "icons"


def get_icon_ico() -> Path:
    return get_icons_dir() / "hearparse.ico"


def get_waiter_script() -> Path:
    return get_bundle_dir() / "scripts" / "wait_for_meeting_update.py"


def get_waiter_command(
    workspace_path: str,
    agent_label: str,
    timeout_sec: Optional[int] = None,
    *,
    frozen_override: Optional[bool] = None,
    executable_override: Optional[str] = None,
) -> str:
    """Builds the reactive waiter CLI command for external AI coding agents.

    In packaged desktop builds, invokes `HearParse.exe --wait ...` directly so end
    users do NOT need Python installed on their system.
    """
    frozen = is_frozen() if frozen_override is None else frozen_override
    if frozen:
        exe_path = Path(executable_override) if executable_override else Path(sys.executable).resolve()
        # Prefer the dedicated console-subsystem companion executable when shipped next
        # to HearParse.exe so terminal/agent stdout piping never hits GUI subsystem quirks.
        wait_name = "hearparse-wait.exe" if get_platform_key() == "win" else "hearparse-wait"
        companion = exe_path.parent / wait_name
        if executable_override is None and companion.is_file():
            base = f'"{companion}"'
        else:
            base = f'"{exe_path}" --wait'
    else:
        base = f'python "{get_waiter_script()}"'
    cmd = f'{base} --workspace "{workspace_path}" --agent "{agent_label}"'
    if timeout_sec is not None:
        cmd += f" --timeout {int(timeout_sec)}"
    return cmd


def get_version() -> str:
    for root in (get_bundle_dir(), get_app_dir()):
        vf = root / "VERSION"
        if vf.is_file():
            txt = vf.read_text(encoding="utf-8").strip()
            if txt:
                return txt
    return DEFAULT_VERSION
