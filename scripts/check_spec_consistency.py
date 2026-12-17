"""Verify PyInstaller spec (`installer/hearparse.spec`) matches backend & frontend assets.

Catches packaging regressions early in CI before Windows builds run:
1. Every Python module in `backend/*.py` is included in `hiddenimports`.
2. Core frontend & metadata `datas` entries exist on disk and are declared in `hearparse.spec`.
3. Every `Analysis([script])` entrypoint in `hearparse.spec` exists on disk.
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEC_PATH = REPO_ROOT / "installer" / "hearparse.spec"
BACKEND_DIR = REPO_ROOT / "backend"


def _extract_string_list_assignment(tree: ast.AST, var_name: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == var_name:
                    if isinstance(node.value, ast.List):
                        for elt in node.value.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                found.append(elt.value)
    return found


def _extract_datas_targets(tree: ast.AST) -> list[str]:
    targets: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "datas" and isinstance(node.value, ast.List):
                    for elt in node.value.elts:
                        if isinstance(elt, ast.Tuple) and len(elt.elts) == 2:
                            dst = elt.elts[1]
                            if isinstance(dst, ast.Constant) and isinstance(dst.value, str):
                                targets.append(dst.value)
    return targets


def _extract_repo_root_paths_from_expr(expr: ast.AST) -> str | None:
    """Reconstructs `REPO_ROOT / 'a' / 'b'` expressions into POSIX relative paths."""
    if isinstance(expr, ast.Call) and isinstance(expr.func, ast.Name) and expr.func.id == "str" and len(expr.args) == 1:
        return _extract_repo_root_paths_from_expr(expr.args[0])
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, ast.Div):
        left = _extract_repo_root_paths_from_expr(expr.left)
        if left is not None and isinstance(expr.right, ast.Constant) and isinstance(expr.right.value, str):
            return f"{left}/{expr.right.value}" if left else expr.right.value
    if isinstance(expr, ast.Name) and expr.id == "REPO_ROOT":
        return ""
    return None


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    if not SPEC_PATH.is_file():
        print(f"ERROR: Missing spec file: {SPEC_PATH}")
        return 1

    src = SPEC_PATH.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(SPEC_PATH))
    errors: list[str] = []

    hiddenimports = set(_extract_string_list_assignment(tree, "hiddenimports"))
    if not hiddenimports:
        errors.append("Failed to parse `hiddenimports` from installer/hearparse.spec")

    # 1. Every top-level backend/*.py module must be listed in hiddenimports
    backend_modules: list[str] = []
    for py_file in sorted(BACKEND_DIR.glob("*.py")):
        if py_file.name == "__init__.py":
            continue
        mod_name = f"backend.{py_file.stem}"
        backend_modules.append(mod_name)
        if mod_name not in hiddenimports:
            errors.append(f"Missing `{mod_name}` in installer/hearparse.spec `hiddenimports`")

    # 2. Check datas declarations & source files on disk
    datas_src_rels: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id == "datas" and isinstance(node.value, ast.List):
                    for elt in node.value.elts:
                        if isinstance(elt, ast.Tuple) and len(elt.elts) == 2:
                            rel = _extract_repo_root_paths_from_expr(elt.elts[0])
                            if rel:
                                datas_src_rels.append(rel)

    required_datas = [
        "VERSION",
        "LICENSE",
        "NOTICE",
        "THIRD_PARTY_NOTICES.md",
        "frontend/index.html",
        "frontend/css",
        "frontend/js",
        "assets/icons",
    ]
    for req in required_datas:
        if req not in datas_src_rels:
            errors.append(f"Missing required datas entry `{req}` in installer/hearparse.spec")
    for rel in datas_src_rels:
        if not (REPO_ROOT / rel).exists():
            errors.append(f"Spec datas source does not exist on disk: `{rel}`")

    # 3. Check Analysis([...]) entry scripts exist on disk
    entry_scripts: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "Analysis":
            if node.args and isinstance(node.args[0], ast.List):
                for elt in node.args[0].elts:
                    rel = _extract_repo_root_paths_from_expr(elt)
                    if rel:
                        entry_scripts.append(rel)
                        if not (REPO_ROOT / rel).is_file():
                            errors.append(f"Spec Analysis entrypoint missing on disk: `{rel}`")

    if not entry_scripts:
        errors.append("No Analysis([...]) entry scripts found in installer/hearparse.spec")

    # 4. Validate datas target dirs include frontend/js and frontend/css
    datas_targets = set(_extract_datas_targets(tree))
    for req_t in ("frontend", "frontend/css", "frontend/js"):
        if req_t not in datas_targets:
            errors.append(f"Missing expected datas target `{req_t}` in installer/hearparse.spec")

    # 5. Validate companion console executables (hearparse-wait & hearparse-mcp) and Inno Setup / VERSION sync
    if "desktop/mcp_cli.py" not in entry_scripts:
        errors.append("Missing `desktop/mcp_cli.py` Analysis entrypoint in installer/hearparse.spec")
    if 'name="hearparse-mcp"' not in src and "name='hearparse-mcp'" not in src:
        errors.append("Missing `hearparse-mcp` EXE target in installer/hearparse.spec")

    iss_path = REPO_ROOT / "installer" / "hearparse.iss"
    if not iss_path.is_file():
        errors.append("Missing installer/hearparse.iss")
    else:
        iss_text = iss_path.read_text(encoding="utf-8")
        if "hearparse-mcp.exe" not in iss_text:
            errors.append("Missing explicit `hearparse-mcp.exe` reference in installer/hearparse.iss")
        ver_file = REPO_ROOT / "VERSION"
        if ver_file.is_file():
            cur_ver = ver_file.read_text(encoding="utf-8").strip()
            if f'#define AppVersion "{cur_ver}"' not in iss_text:
                errors.append(f"installer/hearparse.iss default AppVersion out of sync with VERSION ({cur_ver})")
            paths_text = (REPO_ROOT / "backend" / "paths.py").read_text(encoding="utf-8")
            if f'DEFAULT_VERSION = "{cur_ver}"' not in paths_text:
                errors.append(f"backend/paths.py DEFAULT_VERSION out of sync with VERSION ({cur_ver})")

    if errors:
        print(f"FAILED: {len(errors)} spec consistency error(s):")
        for e in errors:
            print(f"  - {e}")
        return 1

    print(
        f"OK: installer/hearparse.spec consistent "
        f"({len(backend_modules)} backend modules in hiddenimports, "
        f"{len(datas_src_rels)} datas entries, {len(entry_scripts)} entrypoints, "
        f"hearparse-mcp.exe & VERSION sync verified)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
