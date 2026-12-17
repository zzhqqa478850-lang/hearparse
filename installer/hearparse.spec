# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller multi-executable build spec for 听析 (HearParse).

Produces a single clean directory (`dist/HearParse/`) containing:
- `HearParse.exe`      : Windowed GUI desktop app (Edge WebView2 + tray + FastAPI)
- `hearparse-wait.exe` : Tiny console-subsystem reactive waiter CLI sharing `_internal/`
- `hearparse-mcp.exe`  : Tiny console-subsystem UTF-8 MCP stdio bridge sharing `_internal/`
- `_internal/`       : Python runtime, sherpa-onnx + onnxruntime, pyaudiowpatch,
                       pywebview/WebView2 bindings, frontend, icons, VERSION,
                       and optional pre-bundled `bundled_models/sensevoice/` (~226 MB).

Toggle lite build (without bundled model) via env `HEARPARSE_LITE=1`.
"""
from __future__ import annotations

import os
from pathlib import Path
from PyInstaller.utils.hooks import collect_all, collect_submodules

SPEC_DIR = Path(SPECPATH).resolve()
REPO_ROOT = SPEC_DIR.parent
IS_LITE = os.environ.get("HEARPARSE_LITE", "").strip() in ("1", "true", "TRUE", "yes")

version_file = SPEC_DIR / "version_info.txt"
icon_ico = REPO_ROOT / "assets" / "icons" / "hearparse.ico"

# Collect native binaries & data for runtime libraries
datas = [
    (str(REPO_ROOT / "VERSION"), "."),
    (str(REPO_ROOT / "LICENSE"), "."),
    (str(REPO_ROOT / "NOTICE"), "."),
    (str(REPO_ROOT / "THIRD_PARTY_NOTICES.md"), "."),
    (str(REPO_ROOT / "frontend" / "index.html"), "frontend"),
    (str(REPO_ROOT / "frontend" / "css"), "frontend/css"),
    (str(REPO_ROOT / "frontend" / "js"), "frontend/js"),
    (str(REPO_ROOT / "assets" / "icons"), "assets/icons"),
    (str(REPO_ROOT / "scripts" / "wait_for_meeting_update.py"), "scripts"),
]
binaries = []
hiddenimports = [
    "backend",
    "backend.paths",
    "backend.server",
    "backend.audio_capture",
    "backend.asr_engine",
    "backend.workspace_sync",
    "backend.workspace_tools",
    "backend.repo_indexer",
    "backend.memory_ledger",
    "backend.mcp_server",
    "backend.mcp_installer",
    "backend.ide_launcher",
    "backend.ai_runner",
    "backend.telemetry",
    "backend.antigravity_bridge",
    "backend.waiter",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.protocols.websockets.wsproto_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "websockets",
    "websockets.legacy",
    "websockets.legacy.server",
    "anyio._backends._asyncio",
    "pydantic",
    "starlette",
    "desktop.win_tray",
]

for pkg in ("sherpa_onnx", "pyaudiowpatch", "webview", "pythonnet", "clr_loader"):
    try:
        d, b, h = collect_all(pkg)
        datas += d
        binaries += b
        hiddenimports += h
    except Exception as exc:
        print(f"[hearparse.spec] warning: collect_all({pkg}) skipped: {exc}")

for pkg in ("uvicorn",):
    try:
        hiddenimports += collect_submodules(pkg)
    except Exception:
        pass

# Pre-bundled offline SenseVoice-Small model (~226 MB) unless HEARPARSE_LITE=1
bundled_sv = REPO_ROOT / "bundled_models" / "sensevoice"
if not IS_LITE:
    req = ("model.int8.onnx", "tokens.txt")
    if all((bundled_sv / f).is_file() and (bundled_sv / f).stat().st_size > 0 for f in req):
        for f in req:
            datas.append((str(bundled_sv / f), "bundled_models/sensevoice"))
        print(f"[hearparse.spec] Bundling offline SenseVoice-Small from {bundled_sv}")
    else:
        raise FileNotFoundError(
            f"Missing bundled SenseVoice-Small in {bundled_sv}. "
            "Run `python scripts/prepare_bundled_model.py --model sensevoice` first, "
            "or set HEARPARSE_LITE=1 for a lite build."
        )
else:
    print("[hearparse.spec] HEARPARSE_LITE=1 -> skipping bundled SenseVoice weights")

# Pre-bundled lightweight Silero VAD ONNX model (~1.7 MB, shipped in both full and lite builds)
bundled_vad = REPO_ROOT / "bundled_models" / "silero_vad" / "silero_vad.onnx"
allow_no_vad = os.environ.get("HEARPARSE_ALLOW_NO_VAD", "").strip() in ("1", "true", "TRUE", "yes")
if bundled_vad.is_file() and bundled_vad.stat().st_size > 0:
    datas.append((str(bundled_vad), "bundled_models/silero_vad"))
    print(f"[hearparse.spec] Bundling offline Silero VAD from {bundled_vad}")
elif not allow_no_vad:
    raise FileNotFoundError(
        f"Missing bundled Silero VAD at {bundled_vad}. "
        "Run `python scripts/prepare_bundled_model.py --model silero_vad` first, "
        "or set HEARPARSE_ALLOW_NO_VAD=1 to fall back to RMS gating."
    )
else:
    print("[hearparse.spec] HEARPARSE_ALLOW_NO_VAD=1 -> skipping bundled Silero VAD (RMS fallback)")

excludes = [
    "pystray",
    "PIL",
    "matplotlib",
    "scipy",
    "pandas",
    "torch",
    "torchvision",
    "torchaudio",
    "tensorflow",
    "IPython",
    "jupyter",
    "notebook",
    "pytest",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6",
    "wx",
    "gi",
    "gtk",
    "qtpy",
    "cefpython3",
]

block_cipher = None

a_gui = Analysis(
    [str(REPO_ROOT / "desktop" / "main.py")],
    pathex=[str(REPO_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# Companion console-subsystem waiter CLI (shares _internal/ via single COLLECT)
a_wait = Analysis(
    [str(REPO_ROOT / "desktop" / "wait_cli.py")],
    pathex=[str(REPO_ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=["backend.waiter"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    cipher=block_cipher,
    noarchive=False,
)

# Companion console-subsystem UTF-8 MCP stdio bridge (shares _internal/ via single COLLECT)
a_mcp = Analysis(
    [str(REPO_ROOT / "desktop" / "mcp_cli.py")],
    pathex=[str(REPO_ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=["backend.mcp_server", "backend.paths", "backend.memory_ledger", "backend.workspace_tools"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    cipher=block_cipher,
    noarchive=False,
)

# Note: PyInstaller 6 COLLECT automatically deduplicates shared binaries/datas
# into `_internal/`, so HearParse.exe, hearparse-wait.exe, and hearparse-mcp.exe
# share one runtime cleanly without MERGE() TOC prefix quirks.

pyz_gui = PYZ(a_gui.pure, a_gui.zipped_data, cipher=block_cipher)
pyz_wait = PYZ(a_wait.pure, a_wait.zipped_data, cipher=block_cipher)
pyz_mcp = PYZ(a_mcp.pure, a_mcp.zipped_data, cipher=block_cipher)

ver_kw = {"version": str(version_file)} if version_file.is_file() else {}
ico_kw = {"icon": str(icon_ico)} if icon_ico.is_file() else {}

exe_gui = EXE(
    pyz_gui,
    a_gui.scripts,
    [],
    exclude_binaries=True,
    name="HearParse",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    **ico_kw,
    **ver_kw,
)

exe_wait = EXE(
    pyz_wait,
    a_wait.scripts,
    [],
    exclude_binaries=True,
    name="hearparse-wait",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    **ico_kw,
)

exe_mcp = EXE(
    pyz_mcp,
    a_mcp.scripts,
    [],
    exclude_binaries=True,
    name="hearparse-mcp",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    **ico_kw,
)

out_name = "HearParse-lite" if IS_LITE else "HearParse"

coll = COLLECT(
    exe_gui,
    a_gui.binaries,
    a_gui.datas,
    exe_wait,
    a_wait.binaries,
    a_wait.datas,
    exe_mcp,
    a_mcp.binaries,
    a_mcp.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name=out_name,
)
