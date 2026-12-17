"""Auto-discovery and one-click MCP client configurator for 听析 (HearParse).

Scans locally installed desktop/CLI AI clients and safely writes, updates,
or removes the read-only `hearparse` MCP server entry:

1. Antigravity      : `~/.gemini/config/mcp_config.json` (JSON, HTTP uses `serverUrl`)
2. DeepSeek Harness : `~/.dsh/cordis.patch.yml` (or existing profile patch YAML,
                      marker-delimited `- insert:` block preserving comments & `!!js`)
3. Cursor           : `~/.cursor/mcp.json` (JSON, HTTP uses `url`)
4. Windsurf         : `%APPDATA%\\devin\\mcp_config.json` (legacy fallback
                      `~/.codeium/windsurf/mcp_config.json`; JSON, HTTP uses `serverUrl`)
5. Claude Desktop   : `%APPDATA%\\Claude\\claude_desktop_config.json` (JSON, Stdio only)
6. Claude Code      : `claude` CLI (`claude mcp add/remove -s user`) + `~/.claude.json`

Safety guarantees:
- Automatic `.hearparse.bak` backup before modifying any existing config file.
- Atomic replace via sibling `.hearparse.tmp` + `os.replace`.
- Refuses to overwrite corrupted/unparseable JSON files; returns an actionable error.
- Marker-delimited YAML splicing preserves user comments, formatting, and other plugins.
- In frozen builds (when `hearparse-mcp.exe` exists), defaults to Stdio so dynamic
  ports (`runtime.json`) and Bearer Tokens stay automatically synchronized.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from backend.mcp_server import get_mcp_stdio_command_info

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0

MCP_SERVER_KEY = "hearparse"
DSH_PLUGIN_ID = "mcp-hearparse"
DSH_PLUGIN_NAME = "@deepseek-ai/dsh-mcp-client"
DSH_BLOCK_BEGIN = "# >>> hearparse-mcp-begin >>>"
DSH_BLOCK_END = "# <<< hearparse-mcp-end <<<"

CLIENT_ORDER: Tuple[str, ...] = (
    "antigravity",
    "deepseek_harness",
    "cursor",
    "windsurf",
    "claude_desktop",
    "claude_code",
)


@dataclass
class McpInstallerEnv:
    """Injectable filesystem/process environment for deterministic testing."""

    home_dir: Path
    appdata_dir: Optional[Path] = None
    localappdata_dir: Optional[Path] = None
    platform_name: str = sys.platform
    which_fn: Callable[[str], Optional[str]] = shutil.which
    run_cli_fn: Optional[Callable[..., Any]] = None
    reveal_fn: Optional[Callable[[Path], None]] = None


def default_installer_env() -> McpInstallerEnv:
    home = Path.home()
    appdata_raw = os.environ.get("APPDATA", "").strip()
    local_raw = os.environ.get("LOCALAPPDATA", "").strip()
    appdata = Path(appdata_raw) if appdata_raw else (home / "AppData" / "Roaming")
    localappdata = Path(local_raw) if local_raw else (home / "AppData" / "Local")
    return McpInstallerEnv(
        home_dir=home,
        appdata_dir=appdata,
        localappdata_dir=localappdata,
        platform_name=sys.platform,
        which_fn=shutil.which,
    )


def _get_appdata_dir(env: McpInstallerEnv) -> Path:
    if env.appdata_dir is not None:
        return env.appdata_dir
    return env.home_dir / "AppData" / "Roaming"


def _get_localappdata_dir(env: McpInstallerEnv) -> Path:
    if env.localappdata_dir is not None:
        return env.localappdata_dir
    return env.home_dir / "AppData" / "Local"


def _is_stdio_bundle_ready(stdio_info: Dict[str, Any]) -> bool:
    return bool(stdio_info.get("frozen") and stdio_info.get("exe_exists") and stdio_info.get("command"))


def resolve_default_transport(client_id: str, stdio_info: Dict[str, Any]) -> str:
    if client_id == "claude_desktop":
        return "stdio"
    if _is_stdio_bundle_ready(stdio_info):
        return "stdio"
    return "http"


def _yaml_single_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def _backup_existing_file(path: Path) -> Optional[Path]:
    if not path.is_file():
        return None
    bak_path = Path(f"{path}.hearparse.bak")
    shutil.copy2(path, bak_path)
    return bak_path


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = Path(f"{path}.hearparse.tmp")
    tmp_path.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp_path, path)


# ── Client Resolution & Detection ───────────────────────────────────────────

def _find_claude_cli(env: McpInstallerEnv) -> Optional[str]:
    hit = env.which_fn("claude")
    if hit:
        return str(hit)
    if env.platform_name == "win32":
        cands = [
            _get_localappdata_dir(env) / "Programs" / "claude" / "claude.exe",
            _get_appdata_dir(env) / "npm" / "claude.cmd",
            env.home_dir / ".local" / "bin" / "claude.exe",
        ]
        for c in cands:
            if c.is_file():
                return str(c)
    else:
        for c in (env.home_dir / ".local" / "bin" / "claude", Path("/usr/local/bin/claude")):
            if c.is_file():
                return str(c)
    return None


def _resolve_dsh_config_path(env: McpInstallerEnv) -> Tuple[bool, Path]:
    dsh_dir = env.home_dir / ".dsh"
    installed = dsh_dir.is_dir()
    root_patch = dsh_dir / "cordis.patch.yml"
    if root_patch.is_file():
        return installed, root_patch

    # Prefer active desktop/web profile patch if root cordis.patch.yml doesn't exist yet
    for prof_name in ("desktop", "web"):
        cand = dsh_dir / "profiles" / prof_name / "cordis.patch.yml"
        if cand.is_file():
            return installed, cand

    profiles_dir = dsh_dir / "profiles"
    if profiles_dir.is_dir():
        for child in sorted(profiles_dir.iterdir()):
            cand = child / "cordis.patch.yml"
            if cand.is_file():
                return installed, cand

    return installed, root_patch


def _resolve_windsurf_config_path(env: McpInstallerEnv) -> Tuple[bool, Path]:
    appdata = _get_appdata_dir(env)
    devin_dir = appdata / "devin"
    legacy_dir = env.home_dir / ".codeium" / "windsurf"

    if devin_dir.is_dir() or (devin_dir / "mcp_config.json").is_file():
        return True, devin_dir / "mcp_config.json"
    if legacy_dir.is_dir() or (legacy_dir / "mcp_config.json").is_file():
        return True, legacy_dir / "mcp_config.json"

    if env.platform_name == "win32" or env.appdata_dir is not None:
        return False, devin_dir / "mcp_config.json"
    return False, legacy_dir / "mcp_config.json"


def _resolve_client_descriptor(client_id: str, env: McpInstallerEnv) -> Dict[str, Any]:
    cid = str(client_id or "").strip().lower()
    if cid == "antigravity":
        cfg_dir = env.home_dir / ".gemini" / "config"
        ag_dir = env.home_dir / ".gemini" / "antigravity"
        cfg_path = cfg_dir / "mcp_config.json"
        installed = cfg_dir.is_dir() or ag_dir.is_dir() or cfg_path.is_file()
        return {
            "id": "antigravity",
            "name": "Antigravity",
            "category": "desktop",
            "format": "json",
            "http_url_field": "serverUrl",
            "installed": installed,
            "config_path": cfg_path,
            "supported_transports": ["stdio", "http"],
            "restart_hint": "已写入 Antigravity 配置，请重启 Antigravity（或在 MCP 面板点击刷新）使 hearparse 生效。",
            "cli_path": "",
        }
    if cid == "deepseek_harness":
        installed, cfg_path = _resolve_dsh_config_path(env)
        return {
            "id": "deepseek_harness",
            "name": "DeepSeek Harness",
            "category": "desktop",
            "format": "yaml",
            "http_url_field": "url",
            "installed": installed,
            "config_path": cfg_path,
            "supported_transports": ["stdio", "http"],
            "restart_hint": "已写入 DeepSeek Harness 配置，请重启 DeepSeek Harness 使 hearparse MCP 工具生效。",
            "cli_path": "",
        }
    if cid == "cursor":
        cur_dir = env.home_dir / ".cursor"
        cfg_path = cur_dir / "mcp.json"
        installed = cur_dir.is_dir() or cfg_path.is_file()
        return {
            "id": "cursor",
            "name": "Cursor",
            "category": "desktop",
            "format": "json",
            "http_url_field": "url",
            "installed": installed,
            "config_path": cfg_path,
            "supported_transports": ["stdio", "http"],
            "restart_hint": "已写入 Cursor 配置，请重启 Cursor 或在 Settings → MCP 中刷新 hearparse。",
            "cli_path": "",
        }
    if cid == "windsurf":
        installed, cfg_path = _resolve_windsurf_config_path(env)
        return {
            "id": "windsurf",
            "name": "Windsurf",
            "category": "desktop",
            "format": "json",
            "http_url_field": "serverUrl",
            "installed": installed,
            "config_path": cfg_path,
            "supported_transports": ["stdio", "http"],
            "restart_hint": "已写入 Windsurf 配置，请重启 Windsurf 或在 MCP 面板刷新 hearparse。",
            "cli_path": "",
        }
    if cid == "claude_desktop":
        appdata = _get_appdata_dir(env)
        if env.platform_name == "darwin" and env.appdata_dir is None:
            cl_dir = env.home_dir / "Library" / "Application Support" / "Claude"
        else:
            cl_dir = appdata / "Claude"
        cfg_path = cl_dir / "claude_desktop_config.json"
        installed = cl_dir.is_dir() or cfg_path.is_file()
        return {
            "id": "claude_desktop",
            "name": "Claude Desktop",
            "category": "desktop",
            "format": "json",
            "http_url_field": "",
            "installed": installed,
            "config_path": cfg_path,
            "supported_transports": ["stdio"],
            "restart_hint": "已写入 Claude Desktop 配置，请完全退出并重启 Claude Desktop 生效。",
            "cli_path": "",
        }
    if cid == "claude_code":
        cli_path = _find_claude_cli(env) or ""
        cfg_path = env.home_dir / ".claude.json"
        return {
            "id": "claude_code",
            "name": "Claude Code",
            "category": "cli",
            "format": "cli",
            "http_url_field": "url",
            "installed": bool(cli_path),
            "config_path": cfg_path,
            "supported_transports": ["stdio", "http"],
            "restart_hint": "已通过 Claude Code CLI 注册 user 级 MCP，新开终端会话后即可直接调用 hearparse。",
            "cli_path": cli_path,
        }
    raise KeyError(f"不支持的 MCP 客户端标识：{client_id}")


# ── JSON Config Helpers ─────────────────────────────────────────────────────

def _load_json_config_strict(path: Path) -> Tuple[Dict[str, Any], bool]:
    """Reads a JSON MCP config strictly; raises ValueError if corrupted so we never clobber it."""
    if not path.is_file():
        return {"mcpServers": {}}, False
    raw = path.read_text(encoding="utf-8-sig")
    if not raw.strip():
        return {"mcpServers": {}}, True
    try:
        data = json.loads(raw)
    except Exception as exc:
        raise ValueError(f"配置文件 JSON 格式已损坏，已拒绝覆盖（{path}）：{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"配置文件根节点不是 JSON 对象，已拒绝覆盖（{path}）")
    servers = data.get("mcpServers")
    if servers is not None and not isinstance(servers, dict):
        raise ValueError(f"配置文件中的 mcpServers 不是 JSON 对象，已拒绝覆盖（{path}）")
    if "mcpServers" not in data:
        data["mcpServers"] = {}
    return data, True


def _inspect_json_client_state(path: Path) -> Tuple[bool, str, str]:
    """Returns `(configured, configured_transport, config_error)` for a JSON MCP config file."""
    if not path.is_file():
        return False, "", ""
    try:
        data, _ = _load_json_config_strict(path)
    except ValueError as exc:
        return False, "", str(exc)
    entry = (data.get("mcpServers") or {}).get(MCP_SERVER_KEY)
    if not isinstance(entry, dict):
        return False, "", ""
    if entry.get("command"):
        return True, "stdio", ""
    if entry.get("serverUrl") or entry.get("url"):
        return True, "http", ""
    return True, "unknown", ""


def _build_json_server_entry(
    *,
    transport: str,
    http_url_field: str,
    endpoint_url: str,
    token: str,
    stdio_info: Dict[str, Any],
) -> Dict[str, Any]:
    if transport == "stdio":
        entry: Dict[str, Any] = {
            "command": str(stdio_info.get("command") or "hearparse-mcp.exe"),
            "args": list(stdio_info.get("args") or []),
        }
        if token:
            entry["env"] = {"HEARPARSE_MCP_TOKEN": token}
        return entry
    field = http_url_field or "url"
    entry = {field: endpoint_url}
    if token:
        entry["headers"] = {"Authorization": f"Bearer {token}"}
    return entry


def _install_json_client(
    desc: Dict[str, Any],
    *,
    transport: str,
    endpoint_url: str,
    token: str,
    stdio_info: Dict[str, Any],
) -> Optional[Path]:
    path: Path = desc["config_path"]
    data, existed = _load_json_config_strict(path)
    entry = _build_json_server_entry(
        transport=transport,
        http_url_field=desc["http_url_field"],
        endpoint_url=endpoint_url,
        token=token,
        stdio_info=stdio_info,
    )
    data.setdefault("mcpServers", {})[MCP_SERVER_KEY] = entry
    bak = _backup_existing_file(path) if existed else None
    rendered = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(path, rendered)
    return bak


def _uninstall_json_client(desc: Dict[str, Any]) -> Tuple[bool, Optional[Path]]:
    path: Path = desc["config_path"]
    if not path.is_file():
        return False, None
    data, _ = _load_json_config_strict(path)
    servers = data.get("mcpServers") or {}
    if MCP_SERVER_KEY not in servers:
        return False, None
    del servers[MCP_SERVER_KEY]
    bak = _backup_existing_file(path)
    rendered = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    _atomic_write_text(path, rendered)
    return True, bak


# ── DeepSeek Harness YAML (`cordis.patch.yml`) Helpers ──────────────────────

def build_deepseek_harness_yaml_block(
    *,
    transport: str,
    endpoint_url: str,
    token: str,
    stdio_info: Dict[str, Any],
    include_markers: bool = True,
) -> str:
    lines: List[str] = []
    if include_markers:
        lines.append(DSH_BLOCK_BEGIN)
    lines.extend([
        "- insert:",
        f"    - id: {DSH_PLUGIN_ID}",
        f"      name: {_yaml_single_quote(DSH_PLUGIN_NAME)}",
        "      config:",
        f"        serverName: {MCP_SERVER_KEY}",
    ])
    if transport == "stdio":
        cmd = str(stdio_info.get("command") or "hearparse-mcp.exe")
        args = [str(a) for a in (stdio_info.get("args") or [])]
        lines.append("        transport: stdio")
        lines.append(f"        command: {_yaml_single_quote(cmd)}")
        if args:
            lines.append("        args:")
            for a in args:
                lines.append(f"          - {_yaml_single_quote(a)}")
        else:
            lines.append("        args: []")
        if token:
            lines.append("        env:")
            lines.append(f"          HEARPARSE_MCP_TOKEN: {_yaml_single_quote(token)}")
    else:
        lines.append("        transport: streamable-http")
        lines.append(f"        url: {_yaml_single_quote(endpoint_url)}")
        if token:
            lines.append("        headers:")
            lines.append(f"          Authorization: {_yaml_single_quote(f'Bearer {token}')}")
    if include_markers:
        lines.append(DSH_BLOCK_END)
    return "\n".join(lines)


_DSH_MARKER_RE = re.compile(
    rf"(?m)^[ \t]*{re.escape(DSH_BLOCK_BEGIN)}[ \t]*\r?\n.*?^[ \t]*{re.escape(DSH_BLOCK_END)}[ \t]*\r?\n?",
    re.DOTALL,
)


def _inspect_dsh_yaml_state(path: Path) -> Tuple[bool, str, str]:
    if not path.is_file():
        return False, "", ""
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except Exception as exc:
        return False, "", f"读取配置文件失败：{exc}"

    m = _DSH_MARKER_RE.search(raw)
    if m:
        blk = m.group(0)
        if re.search(r"(?m)^\s*transport\s*:\s*stdio\b", blk):
            return True, "stdio", ""
        if re.search(r"(?m)^\s*transport\s*:\s*streamable-http\b", blk):
            return True, "http", ""
        return True, "unknown", ""

    # Also detect manual un-marked `id: mcp-hearparse` or `serverName: hearparse`
    if re.search(rf"(?m)^\s*-?\s*id\s*:\s*['\"]?{re.escape(DSH_PLUGIN_ID)}['\"]?\s*$", raw) or re.search(
        rf"(?m)^\s*serverName\s*:\s*['\"]?{re.escape(MCP_SERVER_KEY)}['\"]?\s*$", raw
    ):
        if re.search(r"(?m)^\s*transport\s*:\s*stdio\b", raw):
            return True, "stdio", ""
        if re.search(r"(?m)^\s*transport\s*:\s*streamable-http\b", raw):
            return True, "http", ""
        return True, "unknown", ""

    return False, "", ""


def _is_empty_or_empty_list_yaml(text: str) -> Tuple[bool, List[str]]:
    """Checks if YAML has only comments/whitespace or a standalone `[]`, returning preserved comment lines."""
    comment_lines: List[str] = []
    meaningful: List[str] = []
    for ln in text.splitlines():
        st = ln.strip()
        if not st:
            continue
        if st.startswith("#"):
            comment_lines.append(ln.rstrip())
            continue
        meaningful.append(st)
    if not meaningful or meaningful == ["[]"]:
        return True, comment_lines
    return False, comment_lines


def _install_dsh_yaml_client(
    desc: Dict[str, Any],
    *,
    transport: str,
    endpoint_url: str,
    token: str,
    stdio_info: Dict[str, Any],
) -> Optional[Path]:
    path: Path = desc["config_path"]
    block = build_deepseek_harness_yaml_block(
        transport=transport,
        endpoint_url=endpoint_url,
        token=token,
        stdio_info=stdio_info,
        include_markers=True,
    )
    existed = path.is_file()
    raw = path.read_text(encoding="utf-8-sig") if existed else ""
    raw_norm = raw.replace("\r\n", "\n")

    if _DSH_MARKER_RE.search(raw_norm):
        new_text = _DSH_MARKER_RE.sub(lambda _m: block + "\n", raw_norm, count=1)
        if not new_text.endswith("\n"):
            new_text += "\n"
    else:
        is_empty_list, comment_lines = _is_empty_or_empty_list_yaml(raw_norm)
        if is_empty_list:
            if comment_lines:
                new_text = "\n".join(comment_lines) + "\n" + block + "\n"
            else:
                new_text = block + "\n"
        else:
            trimmed = raw_norm.rstrip("\n")
            new_text = f"{trimmed}\n\n{block}\n"

    bak = _backup_existing_file(path) if existed else None
    _atomic_write_text(path, new_text)
    return bak


def _uninstall_dsh_yaml_client(desc: Dict[str, Any]) -> Tuple[bool, Optional[Path]]:
    path: Path = desc["config_path"]
    if not path.is_file():
        return False, None
    raw_norm = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    if not _DSH_MARKER_RE.search(raw_norm):
        configured, _, _ = _inspect_dsh_yaml_state(path)
        if configured:
            raise ValueError(
                "检测到您手动编写的 hearparse YAML 配置（不含自动标记块），"
                "为防止误删其他插件配置，请点击「打开配置目录」手动移除。"
            )
        return False, None

    stripped = _DSH_MARKER_RE.sub("", raw_norm)
    # Collapse excessive trailing blank lines left behind by block removal
    stripped = re.sub(r"\n{3,}", "\n\n", stripped).rstrip("\n")
    is_empty, comment_lines = _is_empty_or_empty_list_yaml(stripped)
    if is_empty:
        if comment_lines:
            new_text = "\n".join(comment_lines) + "\n[]\n"
        else:
            new_text = "[]\n"
    else:
        new_text = stripped + "\n"

    bak = _backup_existing_file(path)
    _atomic_write_text(path, new_text)
    return True, bak


# ── Claude Code CLI Helpers ─────────────────────────────────────────────────

def _run_cli_cmd(argv: Sequence[str], env: McpInstallerEnv, timeout_sec: float = 15.0) -> Any:
    if env.run_cli_fn is not None:
        return env.run_cli_fn(list(argv), timeout=timeout_sec)
    return subprocess.run(
        list(argv),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_sec,
        creationflags=CREATE_NO_WINDOW,
        shell=False,
    )


def _install_claude_code_client(
    desc: Dict[str, Any],
    *,
    transport: str,
    endpoint_url: str,
    token: str,
    stdio_info: Dict[str, Any],
    env: McpInstallerEnv,
) -> Optional[Path]:
    cli_path = str(desc.get("cli_path") or "").strip()
    if not cli_path:
        raise ValueError("未检测到 Claude Code（claude）命令行工具，请先安装 Claude Code CLI。")

    cfg_path: Path = desc["config_path"]
    bak = _backup_existing_file(cfg_path) if cfg_path.is_file() else None

    # Best-effort remove existing user-scoped entry first so re-install / transport switch stays idempotent
    try:
        _run_cli_cmd([cli_path, "mcp", "remove", "-s", "user", MCP_SERVER_KEY], env)
    except Exception:
        pass

    if transport == "stdio":
        cmd = str(stdio_info.get("command") or "hearparse-mcp.exe")
        args = [str(a) for a in (stdio_info.get("args") or [])]
        argv = [cli_path, "mcp", "add", "-s", "user", "--transport", "stdio"]
        if token:
            argv.extend(["-e", f"HEARPARSE_MCP_TOKEN={token}"])
        argv.extend([MCP_SERVER_KEY, "--", cmd, *args])
    else:
        argv = [cli_path, "mcp", "add", "-s", "user", "--transport", "http"]
        if token:
            argv.extend(["--header", f"Authorization: Bearer {token}"])
        argv.extend([MCP_SERVER_KEY, endpoint_url])

    proc = _run_cli_cmd(argv, env)
    rc = int(getattr(proc, "returncode", 1))
    if rc != 0:
        err = (getattr(proc, "stderr", "") or getattr(proc, "stdout", "") or "").strip()
        raise ValueError(f"Claude Code CLI 注册 MCP 失败（退出码 {rc}）：{err or '未知错误'}")
    return bak


def _uninstall_claude_code_client(desc: Dict[str, Any], env: McpInstallerEnv) -> Tuple[bool, Optional[Path]]:
    cli_path = str(desc.get("cli_path") or "").strip()
    if not cli_path:
        raise ValueError("未检测到 Claude Code（claude）命令行工具，无法执行 CLI 移除。")

    cfg_path: Path = desc["config_path"]
    bak = _backup_existing_file(cfg_path) if cfg_path.is_file() else None

    proc = _run_cli_cmd([cli_path, "mcp", "remove", "-s", "user", MCP_SERVER_KEY], env)
    rc = int(getattr(proc, "returncode", 1))
    if rc != 0:
        # Fallback for local/default scope
        proc2 = _run_cli_cmd([cli_path, "mcp", "remove", MCP_SERVER_KEY], env)
        rc2 = int(getattr(proc2, "returncode", 1))
        if rc2 != 0:
            err = (getattr(proc2, "stderr", "") or getattr(proc, "stderr", "") or "").strip()
            if "not found" in err.lower() or "no mcp server" in err.lower():
                return False, bak
            raise ValueError(f"Claude Code CLI 移除 MCP 失败：{err or f'退出码 {rc2}'}")
    return True, bak


# ── Public API ──────────────────────────────────────────────────────────────

def scan_mcp_clients(
    *,
    stdio_info: Optional[Dict[str, Any]] = None,
    env: Optional[McpInstallerEnv] = None,
) -> Dict[str, Any]:
    """Scans all supported local AI clients and returns their installation & hearparse MCP status."""
    use_env = env or default_installer_env()
    s_info = stdio_info if stdio_info is not None else get_mcp_stdio_command_info()
    stdio_ready = _is_stdio_bundle_ready(s_info)

    clients: List[Dict[str, Any]] = []
    for cid in CLIENT_ORDER:
        desc = _resolve_client_descriptor(cid, use_env)
        cfg_path: Path = desc["config_path"]
        fmt = desc["format"]
        if fmt == "yaml":
            configured, cfg_transport, cfg_err = _inspect_dsh_yaml_state(cfg_path)
        else:
            configured, cfg_transport, cfg_err = _inspect_json_client_state(cfg_path)

        clients.append({
            "id": desc["id"],
            "name": desc["name"],
            "category": desc["category"],
            "format": fmt,
            "http_url_field": desc["http_url_field"],
            "installed": bool(desc["installed"]),
            "configured": bool(configured),
            "configured_transport": cfg_transport,
            "config_path": str(cfg_path),
            "config_exists": cfg_path.is_file(),
            "config_error": cfg_err,
            "supported_transports": list(desc["supported_transports"]),
            "recommended_transport": resolve_default_transport(cid, s_info),
            "restart_hint": desc["restart_hint"],
            "cli_path": desc["cli_path"],
        })

    return {
        "default_transport": "stdio" if stdio_ready else "http",
        "stdio_ready": stdio_ready,
        "clients": clients,
    }


def install_mcp_client(
    client_id: str,
    *,
    endpoint_url: str,
    token: str = "",
    transport: Optional[str] = None,
    stdio_info: Optional[Dict[str, Any]] = None,
    env: Optional[McpInstallerEnv] = None,
) -> Dict[str, Any]:
    """Writes or updates `hearparse` MCP config for one client with `.hearparse.bak` backup."""
    use_env = env or default_installer_env()
    s_info = stdio_info if stdio_info is not None else get_mcp_stdio_command_info()
    desc = _resolve_client_descriptor(client_id, use_env)

    chosen = str(transport or "").strip().lower()
    if not chosen:
        chosen = resolve_default_transport(desc["id"], s_info)
    if chosen not in ("stdio", "http"):
        raise ValueError(f"不支持的传输模式：{transport}（仅支持 stdio 或 http）")
    if chosen not in desc["supported_transports"]:
        raise ValueError(f"{desc['name']} 仅支持 {' / '.join(desc['supported_transports'])} 模式，不支持 {chosen}")

    fmt = desc["format"]
    if fmt == "json":
        bak = _install_json_client(
            desc,
            transport=chosen,
            endpoint_url=endpoint_url,
            token=token,
            stdio_info=s_info,
        )
    elif fmt == "yaml":
        bak = _install_dsh_yaml_client(
            desc,
            transport=chosen,
            endpoint_url=endpoint_url,
            token=token,
            stdio_info=s_info,
        )
    elif fmt == "cli":
        bak = _install_claude_code_client(
            desc,
            transport=chosen,
            endpoint_url=endpoint_url,
            token=token,
            stdio_info=s_info,
            env=use_env,
        )
    else:
        raise ValueError(f"未知客户端配置格式：{fmt}")

    scan = scan_mcp_clients(stdio_info=s_info, env=use_env)
    client_row = next((c for c in scan["clients"] if c["id"] == desc["id"]), None)
    return {
        "ok": True,
        "client_id": desc["id"],
        "client_name": desc["name"],
        "transport": chosen,
        "config_path": str(desc["config_path"]),
        "backup_path": str(bak) if bak else "",
        "restart_hint": desc["restart_hint"],
        "client": client_row,
        "clients": scan["clients"],
    }


def uninstall_mcp_client(
    client_id: str,
    *,
    stdio_info: Optional[Dict[str, Any]] = None,
    env: Optional[McpInstallerEnv] = None,
) -> Dict[str, Any]:
    """Removes `hearparse` MCP config from one client cleanly while preserving all other entries."""
    use_env = env or default_installer_env()
    s_info = stdio_info if stdio_info is not None else get_mcp_stdio_command_info()
    desc = _resolve_client_descriptor(client_id, use_env)

    fmt = desc["format"]
    if fmt == "json":
        removed, bak = _uninstall_json_client(desc)
    elif fmt == "yaml":
        removed, bak = _uninstall_dsh_yaml_client(desc)
    elif fmt == "cli":
        removed, bak = _uninstall_claude_code_client(desc, env=use_env)
    else:
        raise ValueError(f"未知客户端配置格式：{fmt}")

    scan = scan_mcp_clients(stdio_info=s_info, env=use_env)
    client_row = next((c for c in scan["clients"] if c["id"] == desc["id"]), None)
    msg = (
        f"已从 {desc['name']} 移除 hearparse 接入，请重启 {desc['name']} 使变更生效。"
        if removed
        else f"{desc['name']} 当前未配置 hearparse，无需移除。"
    )
    return {
        "ok": True,
        "client_id": desc["id"],
        "client_name": desc["name"],
        "removed": bool(removed),
        "config_path": str(desc["config_path"]),
        "backup_path": str(bak) if bak else "",
        "message": msg,
        "client": client_row,
        "clients": scan["clients"],
    }


def reveal_mcp_client_config(
    client_id: str,
    *,
    env: Optional[McpInstallerEnv] = None,
) -> Dict[str, Any]:
    """Opens OS file explorer selecting the client's MCP config file (or its parent directory)."""
    use_env = env or default_installer_env()
    desc = _resolve_client_descriptor(client_id, use_env)
    cfg_path: Path = desc["config_path"]

    target: Optional[Path] = None
    is_file = False
    if cfg_path.is_file():
        target = cfg_path
        is_file = True
    elif cfg_path.parent.is_dir():
        target = cfg_path.parent
    elif desc["id"] == "antigravity" and (use_env.home_dir / ".gemini" / "antigravity").is_dir():
        target = use_env.home_dir / ".gemini" / "antigravity"
    elif desc["id"] == "claude_code" and (use_env.home_dir / ".claude").is_dir():
        target = use_env.home_dir / ".claude"

    if target is None:
        raise FileNotFoundError(
            f"未找到 {desc['name']} 的配置文件或目录（预期路径：{cfg_path}）。"
        )

    if use_env.reveal_fn is not None:
        use_env.reveal_fn(target)
    elif use_env.platform_name == "win32":
        if is_file:
            subprocess.Popen(["explorer", f"/select,{str(target)}"], shell=False)
        else:
            os.startfile(str(target))  # type: ignore[attr-defined]
    elif use_env.platform_name == "darwin":
        if is_file:
            subprocess.Popen(["open", "-R", str(target)], shell=False)
        else:
            subprocess.Popen(["open", str(target)], shell=False)
    else:
        open_dir = target.parent if is_file else target
        subprocess.Popen(["xdg-open", str(open_dir)], shell=False)

    return {
        "ok": True,
        "client_id": desc["id"],
        "client_name": desc["name"],
        "revealed_path": str(target),
        "is_file": is_file,
    }
