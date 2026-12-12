from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from backend.workspace_tools import (
    MAX_PREVIEW_SOURCE_BYTES,
    MAX_SEARCH_FILE_BYTES,
    _is_sensitive_file,
    _safe_resolve,
    parse_file_reference,
    read_file,
    read_file_structured,
    search_code,
)


def test_safe_resolve_blocks_parent_traversal_and_outside_absolute(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")

    with pytest.raises(ValueError, match="路径越界"):
        _safe_resolve(ws, "../outside.txt")

    with pytest.raises(ValueError, match="路径越界"):
        _safe_resolve(ws, "sub/../../outside.txt")

    with pytest.raises(ValueError, match="路径越界"):
        _safe_resolve(ws, str(outside))

    # Valid inside path resolves cleanly
    inside = ws / "src" / "app.py"
    inside.parent.mkdir()
    inside.write_text("print('ok')\n", encoding="utf-8")
    assert _safe_resolve(ws, "src/app.py") == inside.resolve()
    assert _safe_resolve(ws, ".") == ws.resolve()


def test_safe_resolve_blocks_symlink_or_junction_escape(tmp_path: Path) -> None:
    ws = tmp_path / "workspace"
    ws.mkdir()
    secret_dir = tmp_path / "external_secret"
    secret_dir.mkdir()
    secret_file = secret_dir / "leak.txt"
    secret_file.write_text("top-secret", encoding="utf-8")

    link_path = ws / "escaped_link"
    created = False
    try:
        link_path.symlink_to(secret_dir, target_is_directory=True)
        created = True
    except OSError:
        if sys.platform == "win32":
            # NTFS directory junctions work without Administrator privileges on Windows
            res = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link_path), str(secret_dir)],
                capture_output=True,
                text=True,
            )
            created = res.returncode == 0 and link_path.exists()

    if not created:
        pytest.skip("OS does not permit symlink or junction creation in this environment")

    try:
        with pytest.raises(ValueError, match="路径越界"):
            _safe_resolve(ws, "escaped_link/leak.txt")

        err = read_file(ws, "escaped_link/leak.txt")
        assert err.startswith("ERROR:")

        with pytest.raises(PermissionError):
            read_file_structured(ws, "escaped_link/leak.txt")
    finally:
        if link_path.exists() or link_path.is_symlink():
            if sys.platform == "win32" and link_path.is_dir() and not link_path.is_symlink():
                os.rmdir(link_path)
            else:
                link_path.unlink(missing_ok=True)


def test_sensitive_file_detection_and_blocking(sample_workspace: Path) -> None:
    assert _is_sensitive_file(sample_workspace / ".env")
    assert _is_sensitive_file(sample_workspace / ".env.production")
    assert _is_sensitive_file(sample_workspace / "server.pem")
    assert _is_sensitive_file(sample_workspace / "tls.key")
    assert _is_sensitive_file(sample_workspace / "id_rsa")

    # Example / template env files are explicitly allowed
    assert not _is_sensitive_file(sample_workspace / ".env.example")
    assert not _is_sensitive_file(sample_workspace / ".env.template")

    assert "敏感文件" in read_file(sample_workspace, ".env")
    with pytest.raises(PermissionError, match="敏感文件"):
        read_file_structured(sample_workspace, ".env")

    ok_slice = read_file_structured(sample_workspace, ".env.example")
    assert ok_slice["ok"] is True
    assert ok_slice["lines"][0]["text"] == "SECRET_KEY=change-me"


def test_binary_and_oversized_files_are_blocked(tmp_path: Path) -> None:
    ws = tmp_path / "repo"
    ws.mkdir()

    # 1. Binary by extension
    img = ws / "logo.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00")
    assert "二进制" in read_file(ws, "logo.png")
    with pytest.raises(ValueError, match="二进制"):
        read_file_structured(ws, "logo.png")

    # 2. Disguised binary containing NUL byte
    nul = ws / "disguised.txt"
    nul.write_bytes(b"hello\x00world_FINDME")
    assert "二进制" in read_file(ws, "disguised.txt")
    with pytest.raises(ValueError, match="二进制"):
        read_file_structured(ws, "disguised.txt")

    # 3. Oversized (> 512 KB) skipped by search_code
    big_search = ws / "huge_log.txt"
    big_search.write_text("FINDME_TOKEN\n" + ("a" * (MAX_SEARCH_FILE_BYTES + 1024)), encoding="utf-8")
    small_ok = ws / "normal.py"
    small_ok.write_text("# FINDME_TOKEN in small file\n", encoding="utf-8")

    search_out = search_code(ws, "FINDME_TOKEN")
    assert "normal.py:1:" in search_out
    assert "huge_log.txt" not in search_out
    assert "disguised.txt" not in search_out

    # 4. Oversized (> 2 MB) rejected by read_file_structured
    huge_preview = ws / "massive.txt"
    huge_preview.write_bytes(b"x" * (MAX_PREVIEW_SOURCE_BYTES + 2048))
    with pytest.raises(ValueError, match="2 MB"):
        read_file_structured(ws, "massive.txt")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("backend/server.py", ("backend/server.py", None, None)),
        ("backend/server.py:42", ("backend/server.py", 42, 42)),
        ("backend/server.py:42-60", ("backend/server.py", 42, 60)),
        ("backend/server.py:42:12", ("backend/server.py", 42, 42)),
        ("backend/server.py#L15-L30", ("backend/server.py", 15, 30)),
        ("`backend/server.py#L99`", ("backend/server.py", 99, 99)),
        ("backend/server.py:80-20", ("backend/server.py", 80, 80)),
        ("", ("", None, None)),
    ],
)
def test_parse_file_reference(raw: str, expected: tuple[str, int | None, int | None]) -> None:
    assert parse_file_reference(raw) == expected
