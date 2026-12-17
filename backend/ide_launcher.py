"""Safe local IDE discovery and jump-to-line launcher for 听析 (HearParse).

Security & Windows robustness guarantees:
- Strictly confines target paths inside `workspace_root` via `_safe_resolve`
  (rejects `../`, outside absolute paths, and symlink/junction escapes).
- Prefers invoking native editor `.exe` binaries directly with `subprocess.Popen(argv, shell=False)`
  to completely bypass `cmd.exe /c` quoting bugs on Windows paths containing spaces or Chinese characters.
- Strips outer quotes after `shlex.split(..., posix=False)` for custom command templates before
  substituting `{file}`, `{line}`, `{col}`, `{workspace}` placeholders per argument.
"""
from __future__ import annotations

import glob
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote

from backend.workspace_tools import (
    _safe_resolve,
    _safe_resolve_repo,
    format_repo_file_ref,
    parse_file_reference,
)

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

IDE_META: List[Dict[str, str]] = [
    {"id": "vscode", "name": "VS Code", "scheme": "vscode"},
    {"id": "cursor", "name": "Cursor", "scheme": "cursor"},
    {"id": "windsurf", "name": "Windsurf", "scheme": "windsurf"},
    {"id": "pycharm", "name": "PyCharm", "scheme": ""},
    {"id": "idea", "name": "IntelliJ IDEA", "scheme": ""},
    {"id": "auto", "name": "自动检测", "scheme": ""},
    {"id": "custom", "name": "自定义命令模板", "scheme": ""},
]
_IDE_NAME_MAP = {m["id"]: m["name"] for m in IDE_META}
_IDE_SCHEME_MAP = {m["id"]: m["scheme"] for m in IDE_META}


def _strip_outer_quotes(token: str) -> str:
    s = token
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    return s


def _build_file_uri(scheme: str, abs_path: Path, line: int, col: int) -> str:
    posix_path = abs_path.resolve().as_posix()
    if not posix_path.startswith("/"):
        posix_path = "/" + posix_path
    encoded = quote(posix_path, safe="/:")
    return f"{scheme}://file{encoded}:{line}:{col}"


def _windows_candidate_exes(ide_id: str) -> List[Path]:
    home = Path.home()
    local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
    prog_files = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
    prog_x86 = Path(os.environ.get("ProgramFiles(x86)") or r"C:\Program Files (x86)")

    cands: List[Path] = []
    if ide_id == "vscode":
        cands.extend([
            local_app / "Programs" / "Microsoft VS Code" / "Code.exe",
            prog_files / "Microsoft VS Code" / "Code.exe",
            prog_x86 / "Microsoft VS Code" / "Code.exe",
        ])
    elif ide_id == "cursor":
        cands.extend([
            local_app / "Programs" / "cursor" / "Cursor.exe",
            local_app / "Programs" / "Cursor" / "Cursor.exe",
            prog_files / "cursor" / "Cursor.exe",
            prog_files / "Cursor" / "Cursor.exe",
        ])
    elif ide_id == "windsurf":
        cands.extend([
            local_app / "Programs" / "Windsurf" / "Windsurf.exe",
            prog_files / "Windsurf" / "Windsurf.exe",
        ])
    elif ide_id == "pycharm":
        for pat in (
            str(local_app / "Programs" / "PyCharm*" / "bin" / "pycharm64.exe"),
            str(prog_files / "JetBrains" / "PyCharm*" / "bin" / "pycharm64.exe"),
            str(local_app / "JetBrains" / "Toolbox" / "apps" / "PyCharm*" / "**" / "bin" / "pycharm64.exe"),
        ):
            for hit in sorted(glob.glob(pat, recursive=True), reverse=True):
                cands.append(Path(hit))
    elif ide_id == "idea":
        for pat in (
            str(local_app / "Programs" / "IntelliJ IDEA*" / "bin" / "idea64.exe"),
            str(prog_files / "JetBrains" / "IntelliJ IDEA*" / "bin" / "idea64.exe"),
            str(local_app / "JetBrains" / "Toolbox" / "apps" / "IDEA*" / "**" / "bin" / "idea64.exe"),
        ):
            for hit in sorted(glob.glob(pat, recursive=True), reverse=True):
                cands.append(Path(hit))
    return cands


def _unwrap_electron_exe_from_cli(ide_id: str, cli_path: Path) -> Optional[Path]:
    """Resolves native `Code.exe`/`Cursor.exe`/`Windsurf.exe` next to `bin/*.cmd` to avoid `cmd.exe /c`."""
    exe_names = {
        "vscode": "Code.exe",
        "cursor": "Cursor.exe",
        "windsurf": "Windsurf.exe",
    }
    exe_name = exe_names.get(ide_id)
    if not exe_name:
        return None
    cur = cli_path.resolve().parent
    for _ in range(5):
        cand = cur / exe_name
        if cand.is_file():
            return cand
        if cur.parent == cur:
            break
        cur = cur.parent
    return None


def resolve_ide_binary(ide_id: str) -> str:
    """Resolves the best executable for `ide_id`, strongly preferring direct `.exe` on Windows."""
    ide = (ide_id or "").strip().lower()
    if ide not in ("vscode", "cursor", "windsurf", "pycharm", "idea"):
        return ""

    if sys.platform == "win32":
        # 1. Known native .exe install paths first (zero cmd.exe involvement)
        for cand in _windows_candidate_exes(ide):
            try:
                if cand.is_file():
                    return str(cand.resolve())
            except OSError:
                continue

        # 2. PATH search: prefer .exe, or unwrap native .exe from .cmd wrapper
        cli_names = {
            "vscode": ("code.exe", "code.cmd", "code"),
            "cursor": ("cursor.exe", "cursor.cmd", "cursor"),
            "windsurf": ("windsurf.exe", "windsurf.cmd", "windsurf"),
            "pycharm": ("pycharm64.exe", "pycharm.exe", "pycharm.cmd", "pycharm.bat", "pycharm"),
            "idea": ("idea64.exe", "idea.exe", "idea.cmd", "idea.bat", "idea"),
        }[ide]
        cmd_fallback = ""
        for cname in cli_names:
            found = shutil.which(cname)
            if not found:
                continue
            p = Path(found).resolve()
            if not p.is_file():
                continue
            if p.suffix.lower() == ".exe":
                return str(p)
            unwrapped = _unwrap_electron_exe_from_cli(ide, p)
            if unwrapped is not None:
                return str(unwrapped.resolve())
            if not cmd_fallback:
                cmd_fallback = str(p)
        return cmd_fallback

    # macOS / Linux
    posix_bins = {
        "vscode": ("code",),
        "cursor": ("cursor",),
        "windsurf": ("windsurf",),
        "pycharm": ("pycharm", "charm"),
        "idea": ("idea",),
    }[ide]
    for b in posix_bins:
        found = shutil.which(b)
        if found and Path(found).is_file():
            return str(Path(found).resolve())
    return ""


def detect_installed_ides() -> List[Dict[str, Any]]:
    """Returns installation availability for supported local code editors."""
    out: List[Dict[str, Any]] = []
    for meta in IDE_META:
        iid = meta["id"]
        if iid in ("auto", "custom"):
            continue
        binary = resolve_ide_binary(iid)
        out.append({
            "id": iid,
            "name": meta["name"],
            "available": bool(binary),
            "binary": binary,
        })
    return out


def build_ide_argv(
    ide_id: str,
    binary_path: str,
    abs_file: Path,
    line: int,
    col: int,
    workspace: Path,
    *,
    custom_cmd: str = "",
) -> List[str]:
    """Constructs a shell-free `argv` list for launching `ide_id` at `abs_file:line:col`."""
    ide = (ide_id or "").strip().lower()
    if ide == "custom":
        tpl = (custom_cmd or "").strip()
        if not tpl:
            raise ValueError("自定义编辑器命令模板为空，请在「设置 → 项目工作区」中配置")
        tokens = shlex.split(tpl, posix=(sys.platform != "win32"))
        if not tokens:
            raise ValueError("无法解析自定义编辑器命令模板")
        cleaned = [_strip_outer_quotes(tok) for tok in tokens]
        file_str = str(abs_file)
        ws_str = str(workspace)
        line_str = str(line)
        col_str = str(col)
        has_file_placeholder = any("{file}" in t for t in cleaned)
        argv: List[str] = []
        for tok in cleaned:
            rendered = (
                tok.replace("{file}", file_str)
                .replace("{line}", line_str)
                .replace("{col}", col_str)
                .replace("{workspace}", ws_str)
            )
            argv.append(rendered)
        if not has_file_placeholder:
            argv.append(file_str)
        return argv

    if not binary_path:
        raise FileNotFoundError(f"未检测到 {_IDE_NAME_MAP.get(ide, ide)} 可执行程序")

    if ide in ("vscode", "cursor", "windsurf"):
        args = ["-g", f"{abs_file}:{line}:{col}"]
    elif ide in ("pycharm", "idea"):
        args = ["--line", str(line), str(abs_file)]
    else:
        args = [str(abs_file)]

    # Direct .exe execution avoids cmd.exe quoting issues with spaces & Chinese characters
    if sys.platform == "win32" and binary_path.lower().endswith((".cmd", ".bat")):
        return ["cmd.exe", "/d", "/s", "/c", binary_path, *args]
    return [binary_path, *args]


def _default_spawn(argv: List[str], cwd: Path) -> None:
    kwargs: Dict[str, Any] = {
        "cwd": str(cwd),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "shell": False,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = CREATE_NO_WINDOW
    subprocess.Popen(argv, **kwargs)


def _default_open_uri_or_file(target: str) -> None:
    if sys.platform == "win32":
        os.startfile(target)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])


def open_file_in_ide(
    workspace: Path,
    raw_path: str,
    *,
    line: Optional[int] = None,
    column: Optional[int] = None,
    preferred_ide: str = "vscode",
    custom_ide_cmd: str = "",
    linked_repos: Any = None,
    repo: Optional[str] = None,
    spawn_fn: Optional[Callable[[List[str], Path], None]] = None,
    open_uri_fn: Optional[Callable[[str], None]] = None,
    resolver_fn: Optional[Callable[[str], str]] = None,
) -> Dict[str, Any]:
    """Validates workspace (or linked-repo) confinement and opens `raw_path` at `line` in the local IDE."""
    base_path, ref_line, _ = parse_file_reference(raw_path)
    if not base_path:
        raise ValueError("文件路径不能为空")

    resolved_alias, root, target = _safe_resolve_repo(
        Path(workspace).expanduser().resolve(),
        linked_repos,
        base_path,
        repo=repo,
    )

    if not target.exists():
        raise FileNotFoundError(f"工作区内未找到文件: {base_path}")
    if not target.is_file():
        raise ValueError(f"目标不是有效文件: {base_path}")

    resolved_line = max(1, int(line if (line is not None and int(line) > 0) else (ref_line or 1)))
    resolved_col = max(1, int(column if (column is not None and int(column) > 0) else 1))
    rel_posix = target.relative_to(root).as_posix()
    display_path = format_repo_file_ref(resolved_alias, rel_posix)

    spawner = spawn_fn or _default_spawn
    uri_opener = open_uri_fn or _default_open_uri_or_file
    resolver = resolver_fn or resolve_ide_binary

    ide = (preferred_ide or "vscode").strip().lower()
    if ide == "custom":
        argv = build_ide_argv(
            "custom",
            "",
            target,
            resolved_line,
            resolved_col,
            root,
            custom_cmd=custom_ide_cmd,
        )
        spawner(argv, root)
        return {
            "ok": True,
            "ide": "custom",
            "ide_name": "自定义编辑器",
            "method": "cli",
            "path": display_path,
            "rel_path": rel_posix,
            "repo_alias": resolved_alias or "",
            "workspace": str(root),
            "line": resolved_line,
            "argv": argv,
            "message": f"已通过自定义命令打开 {display_path}:{resolved_line}",
        }

    chosen_ide = ide
    binary = ""
    if ide == "auto":
        for cand_ide in ("cursor", "vscode", "windsurf", "pycharm", "idea"):
            b = resolver(cand_ide)
            if b:
                chosen_ide = cand_ide
                binary = b
                break
    else:
        binary = resolver(ide)

    if binary:
        argv = build_ide_argv(chosen_ide, binary, target, resolved_line, resolved_col, root)
        spawner(argv, root)
        name = _IDE_NAME_MAP.get(chosen_ide, chosen_ide)
        return {
            "ok": True,
            "ide": chosen_ide,
            "ide_name": name,
            "method": "cli",
            "path": display_path,
            "rel_path": rel_posix,
            "repo_alias": resolved_alias or "",
            "workspace": str(root),
            "line": resolved_line,
            "argv": argv,
            "message": f"已在 {name} 中打开 {display_path}:{resolved_line}",
        }

    # Protocol fallback for Electron editors (VS Code / Cursor / Windsurf)
    scheme = _IDE_SCHEME_MAP.get(chosen_ide, "")
    if scheme:
        uri = _build_file_uri(scheme, target, resolved_line, resolved_col)
        uri_opener(uri)
        name = _IDE_NAME_MAP.get(chosen_ide, chosen_ide)
        return {
            "ok": True,
            "ide": chosen_ide,
            "ide_name": name,
            "method": "protocol",
            "path": display_path,
            "rel_path": rel_posix,
            "repo_alias": resolved_alias or "",
            "workspace": str(root),
            "line": resolved_line,
            "uri": uri,
            "message": f"未检测到 {name} 命令行，已通过系统协议打开 {display_path}:{resolved_line}",
        }

    # Final fallback: OS file association
    uri_opener(str(target))
    return {
        "ok": True,
        "ide": chosen_ide,
        "ide_name": _IDE_NAME_MAP.get(chosen_ide, "系统默认应用"),
        "method": "os_default",
        "path": display_path,
        "rel_path": rel_posix,
        "repo_alias": resolved_alias or "",
        "workspace": str(root),
        "line": resolved_line,
        "message": f"未检测到已配置的 IDE，已用系统默认程序打开 {display_path}（可在设置中指定编辑器或自定义命令）",
    }
