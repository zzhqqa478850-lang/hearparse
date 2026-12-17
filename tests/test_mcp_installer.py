"""Unit & API integration tests for local MCP client auto-discovery and one-click installer."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, List

import pytest
from fastapi.testclient import TestClient

from backend import mcp_installer, server
from backend.mcp_installer import (
    DSH_BLOCK_BEGIN,
    DSH_BLOCK_END,
    McpInstallerEnv,
    install_mcp_client,
    reveal_mcp_client_config,
    scan_mcp_clients,
    uninstall_mcp_client,
)
from backend.workspace_sync import WorkspaceSyncManager

FROZEN_STDIO = {
    "frozen": True,
    "command": r"D:\hearparse\hearparse-mcp.exe",
    "args": [],
    "exe_exists": True,
}
SOURCE_STDIO = {
    "frozen": False,
    "command": r"C:\Python312\python.exe",
    "args": ["-m", "backend.mcp_server", "--stdio"],
    "exe_exists": True,
}


def _make_env(tmp_path: Path, **overrides: Any) -> McpInstallerEnv:
    home = tmp_path / "home"
    appdata = tmp_path / "appdata"
    localapp = tmp_path / "localappdata"
    home.mkdir(parents=True, exist_ok=True)
    appdata.mkdir(parents=True, exist_ok=True)
    localapp.mkdir(parents=True, exist_ok=True)
    kwargs: dict[str, Any] = {
        "home_dir": home,
        "appdata_dir": appdata,
        "localappdata_dir": localapp,
        "platform_name": "win32",
        "which_fn": lambda _cmd: None,
    }
    kwargs.update(overrides)
    return McpInstallerEnv(**kwargs)


def test_detect_all_six_clients_and_windsurf_legacy_fallback(tmp_path: Path) -> None:
    env = _make_env(tmp_path, which_fn=lambda cmd: r"C:\Users\dev\.local\bin\claude.exe" if cmd == "claude" else None)

    # 1. Antigravity detected via ~/.gemini/antigravity even before ~/.gemini/config exists
    (env.home_dir / ".gemini" / "antigravity").mkdir(parents=True)
    # 2. DeepSeek Harness detected via ~/.dsh
    (env.home_dir / ".dsh").mkdir(parents=True)
    # 3. Cursor detected via ~/.cursor
    (env.home_dir / ".cursor").mkdir(parents=True)
    # 4. Windsurf legacy fallback (~/.codeium/windsurf) when %APPDATA%\devin absent
    (env.home_dir / ".codeium" / "windsurf").mkdir(parents=True)
    # 5. Claude Desktop detected via %APPDATA%\Claude
    (env.appdata_dir / "Claude").mkdir(parents=True)

    scan = scan_mcp_clients(stdio_info=FROZEN_STDIO, env=env)
    assert scan["default_transport"] == "stdio"
    assert scan["stdio_ready"] is True
    by_id = {c["id"]: c for c in scan["clients"]}
    assert set(by_id.keys()) == {
        "antigravity",
        "deepseek_harness",
        "cursor",
        "windsurf",
        "claude_desktop",
        "claude_code",
    }
    for cid, row in by_id.items():
        assert row["installed"] is True, f"{cid} should be detected"
        assert row["configured"] is False
        assert row["recommended_transport"] == "stdio"

    assert Path(by_id["antigravity"]["config_path"]) == env.home_dir / ".gemini" / "config" / "mcp_config.json"
    assert Path(by_id["windsurf"]["config_path"]) == env.home_dir / ".codeium" / "windsurf" / "mcp_config.json"
    assert by_id["claude_desktop"]["supported_transports"] == ["stdio"]

    # When %APPDATA%\devin exists, Windsurf prefers devin\mcp_config.json over legacy
    (env.appdata_dir / "devin").mkdir(parents=True)
    scan2 = scan_mcp_clients(stdio_info=SOURCE_STDIO, env=env)
    by_id2 = {c["id"]: c for c in scan2["clients"]}
    assert scan2["default_transport"] == "http"
    assert Path(by_id2["windsurf"]["config_path"]) == env.appdata_dir / "devin" / "mcp_config.json"
    assert by_id2["antigravity"]["recommended_transport"] == "http"
    assert by_id2["claude_desktop"]["recommended_transport"] == "stdio"


def test_json_clients_merge_backup_idempotent_http_keys_and_uninstall(tmp_path: Path) -> None:
    env = _make_env(tmp_path)

    # Pre-seed Antigravity with existing blender server & extra top-level keys
    ag_cfg = env.home_dir / ".gemini" / "config" / "mcp_config.json"
    ag_cfg.parent.mkdir(parents=True)
    original_ag = {
        "customMeta": {"keep": True},
        "mcpServers": {
            "blender": {"command": "uvx", "args": ["blender-mcp"]},
        },
    }
    ag_cfg.write_text(json.dumps(original_ag, indent=2), encoding="utf-8")

    # Install default (frozen -> Stdio) into Antigravity
    res_ag = install_mcp_client(
        "antigravity",
        endpoint_url="http://127.0.0.1:8765/mcp",
        token="hp_mcp_secret_1",
        stdio_info=FROZEN_STDIO,
        env=env,
    )
    assert res_ag["ok"] is True
    assert res_ag["transport"] == "stdio"
    bak_ag = Path(res_ag["backup_path"])
    assert bak_ag.is_file() and bak_ag.name == "mcp_config.json.hearparse.bak"
    assert json.loads(bak_ag.read_text(encoding="utf-8")) == original_ag

    ag_after = json.loads(ag_cfg.read_text(encoding="utf-8"))
    assert ag_after["customMeta"] == {"keep": True}
    assert ag_after["mcpServers"]["blender"] == {"command": "uvx", "args": ["blender-mcp"]}
    assert ag_after["mcpServers"]["hearparse"] == {
        "command": r"D:\hearparse\hearparse-mcp.exe",
        "args": [],
        "env": {"HEARPARSE_MCP_TOKEN": "hp_mcp_secret_1"},
    }
    assert res_ag["client"]["configured"] is True
    assert res_ag["client"]["configured_transport"] == "stdio"

    # Idempotent switch to HTTP -> Antigravity MUST use `serverUrl`
    res_ag_http = install_mcp_client(
        "antigravity",
        endpoint_url="http://127.0.0.1:8766/mcp",
        token="hp_mcp_secret_2",
        transport="http",
        stdio_info=FROZEN_STDIO,
        env=env,
    )
    assert res_ag_http["transport"] == "http"
    ag_http = json.loads(ag_cfg.read_text(encoding="utf-8"))
    assert ag_http["mcpServers"]["hearparse"] == {
        "serverUrl": "http://127.0.0.1:8766/mcp",
        "headers": {"Authorization": "Bearer hp_mcp_secret_2"},
    }
    assert "url" not in ag_http["mcpServers"]["hearparse"]
    assert ag_http["mcpServers"]["blender"]["command"] == "uvx"

    # Uninstall restores clean mcpServers without touching blender/customMeta
    un_ag = uninstall_mcp_client("antigravity", stdio_info=FROZEN_STDIO, env=env)
    assert un_ag["removed"] is True
    assert un_ag["client"]["configured"] is False
    ag_un = json.loads(ag_cfg.read_text(encoding="utf-8"))
    assert "hearparse" not in ag_un["mcpServers"]
    assert ag_un["mcpServers"]["blender"] == {"command": "uvx", "args": ["blender-mcp"]}
    assert ag_un["customMeta"] == {"keep": True}

    # Cursor HTTP MUST use `url` (not serverUrl)
    (env.home_dir / ".cursor").mkdir(parents=True)
    res_cur = install_mcp_client(
        "cursor",
        endpoint_url="http://127.0.0.1:8765/mcp",
        transport="http",
        stdio_info=FROZEN_STDIO,
        env=env,
    )
    cur_data = json.loads((env.home_dir / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert cur_data["mcpServers"]["hearparse"] == {"url": "http://127.0.0.1:8765/mcp"}
    assert res_cur["client"]["configured_transport"] == "http"

    # Windsurf HTTP MUST use `serverUrl`
    (env.appdata_dir / "devin").mkdir(parents=True)
    install_mcp_client(
        "windsurf",
        endpoint_url="http://127.0.0.1:8765/mcp",
        transport="http",
        stdio_info=FROZEN_STDIO,
        env=env,
    )
    ws_data = json.loads((env.appdata_dir / "devin" / "mcp_config.json").read_text(encoding="utf-8"))
    assert ws_data["mcpServers"]["hearparse"] == {"serverUrl": "http://127.0.0.1:8765/mcp"}

    # Claude Desktop supports Stdio only -> rejects HTTP, accepts Stdio
    (env.appdata_dir / "Claude").mkdir(parents=True)
    with pytest.raises(ValueError, match="仅支持 stdio"):
        install_mcp_client(
            "claude_desktop",
            endpoint_url="http://127.0.0.1:8765/mcp",
            transport="http",
            stdio_info=FROZEN_STDIO,
            env=env,
        )
    res_cd = install_mcp_client(
        "claude_desktop",
        endpoint_url="http://127.0.0.1:8765/mcp",
        stdio_info=FROZEN_STDIO,
        env=env,
    )
    assert res_cd["transport"] == "stdio"
    cd_data = json.loads((env.appdata_dir / "Claude" / "claude_desktop_config.json").read_text(encoding="utf-8"))
    assert cd_data["mcpServers"]["hearparse"]["command"] == r"D:\hearparse\hearparse-mcp.exe"


def test_corrupted_json_refuses_overwrite_and_reports_error(tmp_path: Path) -> None:
    env = _make_env(tmp_path)
    cur_cfg = env.home_dir / ".cursor" / "mcp.json"
    cur_cfg.parent.mkdir(parents=True)
    broken_raw = '{ "mcpServers": { "broken": '
    cur_cfg.write_text(broken_raw, encoding="utf-8")

    # Scan stays resilient and reports config_error
    scan = scan_mcp_clients(stdio_info=FROZEN_STDIO, env=env)
    cur_row = next(c for c in scan["clients"] if c["id"] == "cursor")
    assert cur_row["installed"] is True
    assert cur_row["configured"] is False
    assert "JSON" in cur_row["config_error"]

    # Install refuses to clobber corrupted JSON and leaves original file untouched with no backup
    with pytest.raises(ValueError, match="JSON 格式已损坏"):
        install_mcp_client(
            "cursor",
            endpoint_url="http://127.0.0.1:8765/mcp",
            stdio_info=FROZEN_STDIO,
            env=env,
        )
    assert cur_cfg.read_text(encoding="utf-8") == broken_raw
    assert not Path(f"{cur_cfg}.hearparse.bak").exists()


def test_deepseek_harness_yaml_empty_existing_comments_profiles_and_uninstall(tmp_path: Path) -> None:
    # Case A: Empty `[]` with leading comments in root ~/.dsh/cordis.patch.yml
    env_a = _make_env(tmp_path / "case_a")
    root_yml = env_a.home_dir / ".dsh" / "cordis.patch.yml"
    root_yml.parent.mkdir(parents=True)
    root_yml.write_text("# My custom DSH patch header\n[]\n", encoding="utf-8")

    res_a = install_mcp_client(
        "deepseek_harness",
        endpoint_url="http://127.0.0.1:8765/mcp",
        stdio_info=FROZEN_STDIO,
        env=env_a,
    )
    assert res_a["transport"] == "stdio"
    assert Path(res_a["backup_path"]).is_file()
    txt_a = root_yml.read_text(encoding="utf-8")
    assert "# My custom DSH patch header" in txt_a
    assert "\n[]\n" not in txt_a
    assert DSH_BLOCK_BEGIN in txt_a and DSH_BLOCK_END in txt_a
    assert "id: mcp-hearparse" in txt_a
    assert "name: '@deepseek-ai/dsh-mcp-client'" in txt_a
    assert "serverName: hearparse" in txt_a
    assert r"command: 'D:\hearparse\hearparse-mcp.exe'" in txt_a

    # Uninstall from previously empty `[]` restores comment + `[]` cleanly
    un_a = uninstall_mcp_client("deepseek_harness", stdio_info=FROZEN_STDIO, env=env_a)
    assert un_a["removed"] is True
    assert un_a["client"]["configured"] is False
    restored_a = root_yml.read_text(encoding="utf-8")
    assert "# My custom DSH patch header" in restored_a
    assert restored_a.strip().endswith("[]")
    assert DSH_BLOCK_BEGIN not in restored_a

    # Case B: Only profiles/web/cordis.patch.yml exists with comments, plugins & !!js expressions
    env_b = _make_env(tmp_path / "case_b")
    web_yml = env_b.home_dir / ".dsh" / "profiles" / "web" / "cordis.patch.yml"
    web_yml.parent.mkdir(parents=True)
    existing_yaml = (
        "# User top comment\n"
        "- id: agent-default-model\n"
        "  name: '@deepseek-ai/dsh-agent-default-model'\n"
        "  config:\n"
        "    apiKey: !!js process.env.DS_KEY\n"
        "# Keep trailing comment\n"
    )
    web_yml.write_text(existing_yaml, encoding="utf-8")

    scan_b = scan_mcp_clients(stdio_info=FROZEN_STDIO, env=env_b)
    dsh_b = next(c for c in scan_b["clients"] if c["id"] == "deepseek_harness")
    assert Path(dsh_b["config_path"]) == web_yml

    # Install Stdio -> then idempotently switch to HTTP with Bearer Token -> verify single block & preserved comments
    install_mcp_client("deepseek_harness", endpoint_url="http://127.0.0.1:8765/mcp", stdio_info=FROZEN_STDIO, env=env_b)
    res_b2 = install_mcp_client(
        "deepseek_harness",
        endpoint_url="http://127.0.0.1:8765/mcp",
        token="hp_mcp_tok_dsh",
        transport="http",
        stdio_info=FROZEN_STDIO,
        env=env_b,
    )
    assert res_b2["client"]["configured"] is True
    assert res_b2["client"]["configured_transport"] == "http"
    txt_b = web_yml.read_text(encoding="utf-8")
    assert txt_b.count(DSH_BLOCK_BEGIN) == 1
    assert txt_b.count(DSH_BLOCK_END) == 1
    assert "# User top comment" in txt_b
    assert "apiKey: !!js process.env.DS_KEY" in txt_b
    assert "# Keep trailing comment" in txt_b
    assert "transport: streamable-http" in txt_b
    assert "Authorization: 'Bearer hp_mcp_tok_dsh'" in txt_b

    # Uninstall removes ONLY our block and leaves existing comments & !!js untouched
    uninstall_mcp_client("deepseek_harness", stdio_info=FROZEN_STDIO, env=env_b)
    final_b = web_yml.read_text(encoding="utf-8")
    assert DSH_BLOCK_BEGIN not in final_b
    assert "# User top comment" in final_b
    assert "apiKey: !!js process.env.DS_KEY" in final_b
    assert "# Keep trailing comment" in final_b


def test_claude_code_cli_install_uninstall_and_api_endpoints(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recorded_cmds: List[List[str]] = []
    revealed_targets: List[Path] = []

    env = _make_env(
        tmp_path,
        which_fn=lambda cmd: r"C:\bin\claude.exe" if cmd == "claude" else None,
        reveal_fn=lambda p: revealed_targets.append(p),
    )
    claude_json = env.home_dir / ".claude.json"

    def fake_run_cli(argv: List[str], timeout: float = 15.0) -> Any:
        recorded_cmds.append(list(argv))
        if argv[1:3] == ["mcp", "add"]:
            data = json.loads(claude_json.read_text(encoding="utf-8")) if claude_json.is_file() else {}
            if "--transport" in argv and "stdio" in argv:
                sep = argv.index("--")
                data.setdefault("mcpServers", {})["hearparse"] = {"command": argv[sep + 1], "args": argv[sep + 2 :]}
            else:
                data.setdefault("mcpServers", {})["hearparse"] = {"type": "http", "url": argv[-1]}
            claude_json.write_text(json.dumps(data), encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="ok", stderr="")
        if argv[1:3] == ["mcp", "remove"]:
            if claude_json.is_file():
                data = json.loads(claude_json.read_text(encoding="utf-8"))
                data.get("mcpServers", {}).pop("hearparse", None)
                claude_json.write_text(json.dumps(data), encoding="utf-8")
            return SimpleNamespace(returncode=0, stdout="removed", stderr="")
        return SimpleNamespace(returncode=1, stdout="", stderr="unknown")

    env.run_cli_fn = fake_run_cli

    # Direct Claude Code CLI install (Stdio) & uninstall
    res_cc = install_mcp_client(
        "claude_code",
        endpoint_url="http://127.0.0.1:8765/mcp",
        token="hp_mcp_cc",
        transport="stdio",
        stdio_info=FROZEN_STDIO,
        env=env,
    )
    assert res_cc["ok"] is True
    assert res_cc["client"]["configured"] is True
    assert res_cc["client"]["configured_transport"] == "stdio"
    add_cmd = [c for c in recorded_cmds if c[1:3] == ["mcp", "add"]][-1]
    assert "--transport" in add_cmd and "stdio" in add_cmd
    assert "-e" in add_cmd and "HEARPARSE_MCP_TOKEN=hp_mcp_cc" in add_cmd
    assert r"D:\hearparse\hearparse-mcp.exe" in add_cmd

    un_cc = uninstall_mcp_client("claude_code", stdio_info=FROZEN_STDIO, env=env)
    assert un_cc["removed"] is True
    assert un_cc["client"]["configured"] is False

    # Reveal works cleanly via injectable reveal_fn
    (env.home_dir / ".gemini" / "config").mkdir(parents=True)
    rev = reveal_mcp_client_config("antigravity", env=env)
    assert rev["ok"] is True
    assert revealed_targets[-1] == env.home_dir / ".gemini" / "config"

    # REST API endpoints via FastAPI TestClient using isolated env & workspace manager
    mgr = WorkspaceSyncManager(data_dir=tmp_path / "hp_data")
    monkeypatch.setattr(server, "workspace_mgr", mgr)
    monkeypatch.setattr(mcp_installer, "default_installer_env", lambda: env)
    monkeypatch.setattr(server, "get_mcp_stdio_command_info", lambda: dict(FROZEN_STDIO))

    client = TestClient(server.app)
    r_list = client.get("/api/mcp/clients")
    assert r_list.status_code == 200
    body_list = r_list.json()
    assert body_list["ok"] is True
    assert body_list["default_transport"] == "stdio"
    assert len(body_list["clients"]) == 6

    r_inst = client.post("/api/mcp/clients/antigravity/install", json={"transport": "stdio"})
    assert r_inst.status_code == 200
    assert r_inst.json()["client"]["configured"] is True

    r_rev = client.post("/api/mcp/clients/antigravity/reveal")
    assert r_rev.status_code == 200
    assert r_rev.json()["is_file"] is True

    r_un = client.post("/api/mcp/clients/antigravity/uninstall")
    assert r_un.status_code == 200
    assert r_un.json()["removed"] is True

    assert client.post("/api/mcp/clients/nonexistent/install").status_code == 404
