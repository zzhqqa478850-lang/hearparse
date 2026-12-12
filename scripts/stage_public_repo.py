"""Stage a clean Open-Core public repository snapshot under `public-dist/`.

Two-repo Open-Core publishing pattern:
  - Private upstream (`zzhqqa478850-lang/hearparse-src`): full source plus
    private infrastructure (`telemetry-worker/`) and future commercial `ee/`.
  - Public AGPL-3.0 repo (`zzhqqa478850-lang/hearparse`): staged from
    `public-dist/` via an explicit allowlist, with hard guards blocking `ee/`,
    `telemetry-worker/`, local runtime `data/`, legacy frontend backups,
    secrets, and >10 MB binary blobs from ever entering public git history.

Usage:
    python scripts/stage_public_repo.py [--out public-dist]
"""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

FORBIDDEN_PARTS = {
    "ee",
    "telemetry-worker",
    "data",
    "bundled_models",
    "release",
    "dist",
    "build",
    ".backup",
    "mcp-ui",
    "node_modules",
    ".finesse",
    ".wrangler",
    "__pycache__",
    ".venv",
    "venv",
    ".pytest_cache",
    "logo-directions",
}
FORBIDDEN_NAMES = {"runtime.json", "version_info.txt", ".env", "Thumbs.db", ".DS_Store", "desktop.ini"}
FORBIDDEN_EXTS = {".pyc", ".pyo", ".pyd", ".log"}
LEGACY_FRONTEND_RX = re.compile(r"^frontend/index\..+\.html$", re.I)

FILE_MAP = [
    ("docs/PUBLIC_README.md", "README.md"),
    ("docs/PUBLIC_README.md", "docs/PUBLIC_README.md"),
    ("docs/V1_1_REGRESSION_CHECKLIST.md", "docs/V1_1_REGRESSION_CHECKLIST.md"),
    ("LICENSE", "LICENSE"),
    ("LICENSING.md", "LICENSING.md"),
    ("CLA.md", "CLA.md"),
    ("CONTRIBUTING.md", "CONTRIBUTING.md"),
    ("CODE_OF_CONDUCT.md", "CODE_OF_CONDUCT.md"),
    ("SECURITY.md", "SECURITY.md"),
    ("NOTICE", "NOTICE"),
    ("THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.md"),
    ("CHANGELOG.md", "CHANGELOG.md"),
    ("VERSION", "VERSION"),
    ("pyproject.toml", "pyproject.toml"),
    ("requirements.txt", "requirements.txt"),
    ("requirements-dev.txt", "requirements-dev.txt"),
    ("requirements-desktop.txt", "requirements-desktop.txt"),
    ("frontend/index.html", "frontend/index.html"),
    ("启动听析.bat", "启动听析.bat"),
]

DIR_ALLOWLIST = [
    ".github",
    "assets/icons",
    "backend",
    "desktop",
    "frontend/css",
    "frontend/js",
    "installer",
    "scripts",
    "tests",
    "website",
]

PUBLIC_GITIGNORE = """# Personal runtime config, logs, and local workspaces
data/
*.log
runtime.json
.meeting-copilot/
.env
.env.*

# Optional commercial extensions & private telemetry backend (not part of public repo)
ee/
telemetry-worker/

# Build outputs, installers, staging folder, and large offline model weights
build/
dist/
release/
public-dist/
bundled_models/
installer/version_info.txt

# Local backups & Python caches
.backup/
__pycache__/
*.py[cod]
*$py.class
*.egg-info/
.venv/
venv/
.pytest_cache/
node_modules/

# OS & editor files
.DS_Store
Thumbs.db
desktop.ini
.vscode/
.idea/
"""


def _ignore_copy(_directory: str, names: list[str]) -> set[str]:
    skip: set[str] = set()
    for n in names:
        if n in FORBIDDEN_PARTS or n in FORBIDDEN_NAMES or n.startswith(".env."):
            skip.add(n)
        elif Path(n).suffix.lower() in FORBIDDEN_EXTS:
            skip.add(n)
    return skip


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="Stage clean Open-Core public repository snapshot")
    parser.add_argument("--out", default=str(REPO_ROOT / "public-dist"))
    args = parser.parse_args()

    out = Path(args.out).resolve()
    if out == REPO_ROOT:
        raise ValueError("Output directory must not be the repository root")

    # Preserve existing `.git/` inside `out` so public repo history stays intact
    if out.exists():
        for child in list(out.iterdir()):
            if child.name == ".git":
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    else:
        out.mkdir(parents=True, exist_ok=True)

    for src_rel, dst_rel in FILE_MAP:
        src = REPO_ROOT / src_rel
        if not src.is_file():
            raise FileNotFoundError(f"Missing required public file: {src}")
        dst = out / dst_rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)

    for dir_rel in DIR_ALLOWLIST:
        src_dir = REPO_ROOT / dir_rel
        if not src_dir.is_dir():
            raise FileNotFoundError(f"Missing required public directory: {src_dir}")
        shutil.copytree(src_dir, out / dir_rel, ignore=_ignore_copy, dirs_exist_ok=True)

    (out / ".gitignore").write_text(PUBLIC_GITIGNORE, encoding="utf-8", newline="\n")

    # Hard guard: verify zero private directories, secrets, legacy snapshots, or >10 MB files leaked
    staged = [p for p in out.rglob("*") if p.is_file() and ".git" not in p.relative_to(out).parts]
    for p in staged:
        rel = p.relative_to(out)
        rel_posix = rel.as_posix()
        if any(part in FORBIDDEN_PARTS for part in rel.parts):
            raise RuntimeError(f"BLOCKED private/cache path in public-dist: {rel_posix}")
        if p.name in FORBIDDEN_NAMES or p.name.startswith(".env."):
            raise RuntimeError(f"BLOCKED sensitive/generated file in public-dist: {rel_posix}")
        if p.suffix.lower() in FORBIDDEN_EXTS:
            raise RuntimeError(f"BLOCKED artifact extension in public-dist: {rel_posix}")
        if LEGACY_FRONTEND_RX.match(rel_posix):
            raise RuntimeError(f"BLOCKED legacy frontend snapshot in public-dist: {rel_posix}")
        if p.stat().st_size > 10 * 1024 * 1024:
            raise RuntimeError(f"BLOCKED large binary (>10 MB) in public-dist: {rel_posix}")

    total_kb = sum(p.stat().st_size for p in staged) / 1024
    print(f"OK: staged {len(staged)} Open-Core public files into {out} ({total_kb:.1f} KB)")
    for p in sorted(staged):
        print(f"  {p.relative_to(out).as_posix():50s} {p.stat().st_size/1024:7.1f} KB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
