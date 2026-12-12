from __future__ import annotations

import os
from pathlib import Path
from typing import List, Tuple

import pytest
from fastapi.testclient import TestClient

from backend import ide_launcher, server
from backend.workspace_sync import WorkspaceSyncManager


def test_open_file_in_ide_chinese_and_spaces_path_direct_exe_and_protocol(tmp_path: Path) -> None:
    ws = tmp_path / "中文 项目 工作区"
    sub = ws / "核心 模块"
    sub.mkdir(parents=True)
    target = sub / "退款 服务.py"
    target.write_text("# line 1\n" * 50, encoding="utf-8")

    # 1. Direct .exe launch: MUST NOT wrap in cmd.exe /c, preserving spaces + Chinese in a single argv token
    spawned: List[Tuple[List[str], Path]] = []

    def fake_spawn(argv: List[str], cwd: Path) -> None:
        spawned.append((argv, cwd))

    fake_exe = r"C:\Users\Dev\AppData\Local\Programs\Microsoft VS Code\Code.exe"
    res = ide_launcher.open_file_in_ide(
        ws,
        "核心 模块/退款 服务.py:42",
        preferred_ide="vscode",
        spawn_fn=fake_spawn,
        resolver_fn=lambda ide: fake_exe if ide == "vscode" else "",
    )
    assert res["ok"] is True
    assert res["method"] == "cli"
    assert res["ide"] == "vscode"
    assert res["line"] == 42
    assert res["path"] == "核心 模块/退款 服务.py"
    assert len(spawned) == 1
    argv, cwd = spawned[0]
    assert cwd == ws.resolve()
    assert argv[0] == fake_exe
    assert not any("cmd.exe" in a.lower() for a in argv)
    assert argv[1:] == ["-g", f"{target.resolve()}:42:1"]

    # 2. Protocol URI fallback when CLI binary is missing: percent-encodes Chinese & spaces cleanly
    opened_uris: List[str] = []
    res_proto = ide_launcher.open_file_in_ide(
        ws,
        "核心 模块/退款 服务.py",
        line=17,
        column=5,
        preferred_ide="cursor",
        open_uri_fn=opened_uris.append,
        resolver_fn=lambda _ide: "",
    )
    assert res_proto["ok"] is True
    assert res_proto["method"] == "protocol"
    assert len(opened_uris) == 1
    uri = opened_uris[0]
    assert uri.startswith("cursor://file/")
    assert uri.endswith(":17:5")
    assert " " not in uri
    assert "%20" in uri


def test_custom_command_template_strips_outer_quotes_with_chinese_and_spaces(tmp_path: Path) -> None:
    ws = tmp_path / "项目 空间"
    (ws / "子 目录").mkdir(parents=True)
    target = ws / "子 目录" / "接口 处理.ts"
    target.write_text("export const x = 1;\n", encoding="utf-8")

    spawned: List[List[str]] = []
    custom_tpl = '"C:\\Program Files\\Sublime Text\\subl.exe" --project "{workspace}" "{file}:{line}:{col}"'
    res = ide_launcher.open_file_in_ide(
        ws,
        "子 目录/接口 处理.ts",
        line=18,
        column=3,
        preferred_ide="custom",
        custom_ide_cmd=custom_tpl,
        spawn_fn=lambda argv, _cwd: spawned.append(argv),
    )
    assert res["ok"] is True
    assert res["ide"] == "custom"
    assert len(spawned) == 1
    argv = spawned[0]
    assert argv[0] == r"C:\Program Files\Sublime Text\subl.exe"
    assert argv[1] == "--project"
    assert argv[2] == str(ws.resolve())
    assert argv[3] == f"{target.resolve()}:18:3"
    # Verify no stray wrapping double quotes remain on any token
    for tok in argv:
        assert not (tok.startswith('"') and tok.endswith('"')), f"Stray outer quotes in token: {tok}"


def test_unwrap_electron_exe_from_cmd_wrapper(tmp_path: Path) -> None:
    app_dir = tmp_path / "Microsoft VS Code"
    bin_dir = app_dir / "bin"
    bin_dir.mkdir(parents=True)
    exe_file = app_dir / "Code.exe"
    cmd_file = bin_dir / "code.cmd"
    exe_file.write_bytes(b"MZ")
    cmd_file.write_text("@echo off\n", encoding="utf-8")

    unwrapped = ide_launcher._unwrap_electron_exe_from_cli("vscode", cmd_file)
    assert unwrapped is not None
    assert unwrapped.resolve() == exe_file.resolve()


def test_open_in_ide_blocks_traversal_and_escape_http_403(
    monkeypatch,
    tmp_path: Path,
    tmp_data_dir: Path,
    sample_workspace: Path,
) -> None:
    outside_secret = tmp_path / "outside_secret.py"
    outside_secret.write_text("TOKEN = 'secret'\n", encoding="utf-8")

    mgr = WorkspaceSyncManager(data_dir=tmp_data_dir)
    mgr.select_workspace(str(sample_workspace))
    monkeypatch.setattr(server, "workspace_mgr", mgr)

    launched: List[List[str]] = []
    monkeypatch.setattr(ide_launcher, "_default_spawn", lambda argv, _cwd: launched.append(argv))
    monkeypatch.setattr(ide_launcher, "resolve_ide_binary", lambda ide: r"C:\Fake\Code.exe" if ide == "vscode" else "")

    client = TestClient(server.app)

    # 1. Parent directory traversal -> 403
    r_dotdot = client.post("/api/workspace/open-in-ide", json={"path": "../outside_secret.py", "line": 1})
    assert r_dotdot.status_code == 403
    assert launched == []

    # 2. Absolute path outside workspace -> 403
    r_abs = client.post("/api/workspace/open-in-ide", json={"path": str(outside_secret.resolve()), "line": 1})
    assert r_abs.status_code == 403
    assert launched == []

    # 3. Symlink escape inside workspace pointing outside -> 403 (if platform allows symlink creation)
    escape_link = sample_workspace / "escape_link.py"
    symlink_created = False
    try:
        os.symlink(outside_secret, escape_link)
        symlink_created = True
    except OSError:
        symlink_created = False
    if symlink_created:
        r_sym = client.post("/api/workspace/open-in-ide", json={"path": "escape_link.py", "line": 1})
        assert r_sym.status_code == 403
        assert launched == []

    # 4. Non-existent in-workspace file -> 404
    r_missing = client.post("/api/workspace/open-in-ide", json={"path": "backend/does_not_exist.py", "line": 1})
    assert r_missing.status_code == 404
    assert launched == []

    # 5. Valid in-workspace file with line suffix -> 200
    r_ok = client.post("/api/workspace/open-in-ide", json={"path": "backend/server.py:5"})
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["ok"] is True
    assert body["path"] == "backend/server.py"
    assert body["line"] == 5
    assert len(launched) == 1
    assert launched[0][0] == r"C:\Fake\Code.exe"
    assert launched[0][2].endswith("server.py:5:1")


def test_open_in_ide_rejects_empty_custom_template(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    f = ws / "app.py"
    f.write_text("print(1)\n", encoding="utf-8")

    with pytest.raises(ValueError):
        ide_launcher.open_file_in_ide(ws, "app.py", preferred_ide="custom", custom_ide_cmd="   ")
