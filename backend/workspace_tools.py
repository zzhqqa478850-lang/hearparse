"""Read-only workspace inspection tools & shared analysis/PRD persistence.

Used by both managed AI engines in 听析 (HearParse):
- Engine A (Managed Local CLI: agy / claude / codex / gemini / custom)
- Engine B (Direct OpenAI-compatible API / BYOK / local Ollama)

Security invariant:
- Tools exposed to LLMs (`list_dir`, `search_code`, `read_file`) are strictly
  read-only and confined to the resolved `workspace_root` (no symlink/path
  traversal escapes, binary files & build/VCS folders skipped, bounded bytes).
- Writes are strictly performed by HearParse itself inside
  `<workspace>/.meeting-copilot/{analysis.json, PRD_draft.md}` via atomic replace.
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

IGNORE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".idea",
    ".vscode",
    ".meeting-copilot",
    ".backup",
    ".finesse",
    ".next",
    ".nuxt",
    ".cache",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    "target",
    "out",
    "release",
    "public-dist",
    "bundled_models",
    "coverage",
    "Pods",
}

BINARY_EXTENSIONS = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".svgz",
    ".mp3", ".wav", ".flac", ".ogg", ".m4a", ".mp4", ".mov", ".avi", ".mkv",
    ".zip", ".tar", ".gz", ".7z", ".rar", ".bz2", ".xz",
    ".exe", ".dll", ".so", ".dylib", ".bin", ".dat", ".onnx", ".pt", ".pth",
    ".safetensors", ".gguf", ".whl", ".pyc", ".pyo", ".class", ".jar", ".o", ".obj",
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx",
    ".ttf", ".otf", ".woff", ".woff2", ".eot",
    ".db", ".sqlite", ".sqlite3", ".lock",
}

MAX_SEARCH_FILE_BYTES = 512 * 1024
MAX_READ_FILE_BYTES = 16 * 1024
MAX_PREVIEW_FILE_BYTES = 32 * 1024
MAX_PREVIEW_SOURCE_BYTES = 2 * 1024 * 1024
MAX_READ_LINES = 250

_SENSITIVE_FILE_NAMES = {
    ".env", ".npmrc", ".pypirc", ".netrc", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
}
_SENSITIVE_EXTENSIONS = {".pem", ".key", ".p12", ".pfx", ".jks", ".keystore"}
_FILE_REF_RE = re.compile(
    r"^(.*?)(?:#L(\d+)(?:-L?(\d+))?|:(\d+)(?:-(\d+))?(?::\d+)?)$",
    re.IGNORECASE,
)


def _is_sensitive_file(path: Path) -> bool:
    lname = path.name.lower()
    if lname in _SENSITIVE_FILE_NAMES:
        return True
    if lname.startswith(".env.") and not lname.endswith((".example", ".sample", ".template")):
        return True
    if path.suffix.lower() in _SENSITIVE_EXTENSIONS:
        return True
    return False


def parse_file_reference(raw_path: str) -> Tuple[str, Optional[int], Optional[int]]:
    """Splits optional trailing line hints like `a/b.py:42`, `a/b.py:42-60`, or `a/b.py#L42-L60`."""
    cleaned = (raw_path or "").strip().strip("`\"'")
    if not cleaned:
        return "", None, None
    m = _FILE_REF_RE.match(cleaned)
    if not m or not m.group(1).strip():
        return cleaned, None, None
    base = m.group(1).strip()
    s_raw = m.group(2) or m.group(4)
    e_raw = m.group(3) or m.group(5)
    s_line = int(s_raw) if s_raw and int(s_raw) > 0 else None
    e_line = int(e_raw) if e_raw and int(e_raw) > 0 else s_line
    if s_line is not None and e_line is not None and e_line < s_line:
        e_line = s_line
    return base, s_line, e_line

ANALYSIS_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "summary",
        "open_questions",
        "code_conflicts",
        "confirmed_requirements",
        "rejected_decisions",
    ],
    "properties": {
        "summary": {
            "type": "string",
            "description": "2-3 句话概括当前会议讨论的核心需求与确认进度",
        },
        "last_processed_entry_id": {
            "type": "integer",
            "description": "已处理的最新语音转写条目 ID",
        },
        "open_questions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "priority", "question", "reason", "related_files", "resolved"],
                "properties": {
                    "id": {"type": "string"},
                    "priority": {"type": "string", "enum": ["high", "medium", "low"]},
                    "question": {"type": "string"},
                    "reason": {"type": "string"},
                    "related_files": {"type": "array", "items": {"type": "string"}},
                    "resolved": {"type": "boolean"},
                    "confidence_stage": {"type": "string", "enum": ["fast", "verified"]},
                    "line_start": {"type": ["integer", "null"]},
                    "line_end": {"type": ["integer", "null"]},
                    "edited_by_user": {"type": "boolean"},
                },
            },
        },
        "code_conflicts": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "severity", "title", "detail", "file"],
                "properties": {
                    "id": {"type": "string"},
                    "severity": {"type": "string", "enum": ["error", "warning", "info"]},
                    "title": {"type": "string"},
                    "detail": {"type": "string"},
                    "file": {"type": "string"},
                    "confidence_stage": {"type": "string", "enum": ["fast", "verified"]},
                    "line_start": {"type": ["integer", "null"]},
                    "line_end": {"type": ["integer", "null"]},
                    "edited_by_user": {"type": "boolean"},
                },
            },
        },
        "confirmed_requirements": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": [
                    "id",
                    "module",
                    "owner_type",
                    "owner",
                    "owner_reason",
                    "content",
                    "related_files",
                    "source_entry_ids",
                ],
                "properties": {
                    "id": {"type": "string"},
                    "module": {"type": "string"},
                    "owner_type": {"type": "string", "enum": ["me", "other", "unassigned"]},
                    "owner": {"type": "string"},
                    "owner_reason": {"type": "string"},
                    "content": {"type": "string"},
                    "related_files": {"type": "array", "items": {"type": "string"}},
                    "source_entry_ids": {"type": "array", "items": {"type": "integer"}},
                    "confidence_stage": {"type": "string", "enum": ["fast", "verified"]},
                    "line_start": {"type": ["integer", "null"]},
                    "line_end": {"type": ["integer", "null"]},
                    "edited_by_user": {"type": "boolean"},
                },
            },
        },
        "rejected_decisions": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "proposal", "reason", "source_entry_ids"],
                "properties": {
                    "id": {"type": "string"},
                    "proposal": {"type": "string"},
                    "reason": {"type": "string"},
                    "source_entry_ids": {"type": "array", "items": {"type": "integer"}},
                    "confidence_stage": {"type": "string", "enum": ["fast", "verified"]},
                    "edited_by_user": {"type": "boolean"},
                },
            },
        },
    },
}

OPENAI_READONLY_TOOLS: List[Dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "list_dir",
            "description": "列出工作区指定子目录的文件和文件夹（只读，自动跳过构建产物与依赖目录）。",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "相对于工作区根目录的路径，默认 '.'",
                    },
                    "depth": {
                        "type": "integer",
                        "description": "递归深度（1-4，默认 2）",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "最多返回条目数（默认 100，最大 200）",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_code",
            "description": "在工作区文本源码中按关键词或正则表达式搜索匹配行（只读，大小写不敏感）。",
            "parameters": {
                "type": "object",
                "required": ["query"],
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "搜索关键词或正则表达式（如接口名、字段名、表名、组件名）",
                    },
                    "glob": {
                        "type": "string",
                        "description": "可选文件名通配符过滤，如 '*.py'、'*.ts'、'*.sql'",
                    },
                    "max_results": {
                        "type": "integer",
                        "description": "最多返回命中行数（默认 25，最大 60）",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "读取工作区内指定文本文件的行范围（只读，单次最多 250 行）。",
            "parameters": {
                "type": "object",
                "required": ["path"],
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "相对于工作区根目录的文件路径",
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "起始行号（从 1 开始，默认 1）",
                    },
                    "end_line": {
                        "type": "integer",
                        "description": "结束行号（含，默认 start_line + 150）",
                    },
                },
            },
        },
    },
]


def _safe_resolve(workspace: Path, rel_path: str) -> Path:
    root = workspace.resolve()
    cleaned = (rel_path or ".").strip().replace("\\", "/")
    if not cleaned or cleaned in (".", "./"):
        return root
    # Reject absolute escapes outside root
    candidate = Path(cleaned)
    if candidate.is_absolute():
        resolved = candidate.resolve()
    else:
        resolved = (root / candidate).resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"路径越界，禁止访问工作区外目录: {rel_path}") from exc
    return resolved


def _is_ignored_name(name: str) -> bool:
    if name in IGNORE_DIRS:
        return True
    if name.startswith(".") and name not in (".env.example", ".gitignore", ".github"):
        return True
    return False


def _is_likely_binary(path: Path) -> bool:
    return path.suffix.lower() in BINARY_EXTENSIONS


def list_dir(
    workspace: Path,
    path: str = ".",
    depth: int = 2,
    limit: int = 100,
) -> str:
    """Returns a compact tree/listing of relative paths inside `workspace`."""
    try:
        root = workspace.resolve()
        target = _safe_resolve(root, path)
    except ValueError as exc:
        return f"ERROR: {exc}"

    if not target.exists():
        return f"ERROR: 目录不存在: {path}"
    if not target.is_dir():
        return f"ERROR: 目标不是目录: {path}"

    max_depth = max(1, min(4, int(depth or 2)))
    max_items = max(10, min(200, int(limit or 100)))
    lines: List[str] = []
    truncated = False

    def _walk(cur: Path, cur_depth: int) -> None:
        nonlocal truncated
        if len(lines) >= max_items:
            truncated = True
            return
        try:
            entries = sorted(cur.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for entry in entries:
            if len(lines) >= max_items:
                truncated = True
                return
            name = entry.name
            if entry.is_dir():
                if _is_ignored_name(name):
                    continue
                rel = entry.relative_to(root).as_posix() + "/"
                lines.append(rel)
                if cur_depth < max_depth and not entry.is_symlink():
                    _walk(entry, cur_depth + 1)
            else:
                if name in (".DS_Store", "Thumbs.db"):
                    continue
                rel = entry.relative_to(root).as_posix()
                lines.append(rel)

    _walk(target, 1)
    if not lines:
        return "(空目录)"
    if truncated:
        lines.append(f"... (已截断，仅展示前 {max_items} 项)")
    return "\n".join(lines)


def search_code(
    workspace: Path,
    query: str,
    glob: str = "",
    max_results: int = 25,
) -> str:
    """Case-insensitive regex/literal grep confined to `workspace`."""
    q = (query or "").strip()
    if not q:
        return "ERROR: query 不能为空"
    if len(q) > 200:
        return "ERROR: query 过长"

    root = workspace.resolve()
    cap = max(5, min(60, int(max_results or 25)))
    glob_pat = (glob or "").strip()

    try:
        pattern = re.compile(q, re.IGNORECASE)
    except re.error:
        pattern = re.compile(re.escape(q), re.IGNORECASE)

    hits: List[str] = []
    scanned_files = 0
    max_scan_files = 1500

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not _is_ignored_name(d))
        for fname in sorted(filenames):
            if glob_pat and not fnmatch.fnmatch(fname.lower(), glob_pat.lower()):
                continue
            fpath = Path(dirpath) / fname
            if _is_likely_binary(fpath) or fpath.is_symlink():
                continue
            try:
                st = fpath.stat()
            except OSError:
                continue
            if st.st_size <= 0 or st.st_size > MAX_SEARCH_FILE_BYTES:
                continue
            scanned_files += 1
            if scanned_files > max_scan_files:
                hits.append(f"... (已扫描上限 {max_scan_files} 个文件)")
                return "\n".join(hits)
            try:
                raw = fpath.read_bytes()
                if b"\x00" in raw[:2048]:
                    continue
                text = raw.decode("utf-8", errors="ignore")
            except OSError:
                continue
            rel = fpath.relative_to(root).as_posix()
            for lineno, line in enumerate(text.splitlines(), 1):
                if pattern.search(line):
                    snippet = line.strip()
                    if len(snippet) > 180:
                        snippet = snippet[:180] + "…"
                    hits.append(f"{rel}:{lineno}: {snippet}")
                    if len(hits) >= cap:
                        hits.append(f"... (已达命中上限 {cap} 条)")
                        return "\n".join(hits)

    return "\n".join(hits) if hits else f"(未找到与 `{q}` 匹配的内容)"


def read_file(
    workspace: Path,
    path: str,
    start_line: int = 1,
    end_line: Optional[int] = None,
) -> str:
    """Reads a bounded slice of lines from a UTF-8 file inside `workspace`."""
    try:
        root = workspace.resolve()
        target = _safe_resolve(root, path)
    except ValueError as exc:
        return f"ERROR: {exc}"

    if not target.exists():
        return f"ERROR: 文件不存在: {path}"
    if not target.is_file():
        return f"ERROR: 目标不是文件: {path}"
    if _is_likely_binary(target):
        return f"ERROR: 跳过二进制文件: {path}"

    # Block reading secret env / private key files directly
    if _is_sensitive_file(target):
        return f"ERROR: 出于安全保护跳过敏感文件: {path}"

    try:
        raw = target.read_bytes()
    except OSError as exc:
        return f"ERROR: 读取失败: {exc}"
    if b"\x00" in raw[:2048]:
        return f"ERROR: 跳过二进制文件: {path}"

    lines = raw.decode("utf-8", errors="replace").splitlines()
    total = len(lines)
    s = max(1, int(start_line or 1))
    e = int(end_line) if end_line else (s + 150)
    e = max(s, min(total, s + MAX_READ_LINES - 1, e))

    if s > total:
        return f"(文件共 {total} 行，start_line={s} 超出范围)"

    rel = target.relative_to(root).as_posix()
    out: List[str] = [f"FILE: {rel} (lines {s}-{e} of {total})"]
    byte_budget = MAX_READ_FILE_BYTES
    for idx in range(s, e + 1):
        row = f"{idx:>4}: {lines[idx - 1]}"
        if len(row.encode("utf-8")) > byte_budget:
            out.append("... (达到单次读取字节上限，请缩小行范围)")
            break
        byte_budget -= len(row.encode("utf-8"))
        out.append(row)
    return "\n".join(out)


def read_file_structured(
    workspace: Path,
    path: str,
    start_line: Optional[int] = None,
    end_line: Optional[int] = None,
    *,
    context_before: int = 18,
    default_window: int = 140,
) -> Dict[str, Any]:
    """Reads a bounded, read-only slice of a UTF-8 workspace file for in-app code preview."""
    base_path, hl_start, hl_end = parse_file_reference(path)
    if not base_path:
        raise ValueError("文件路径不能为空")

    root = workspace.resolve()
    try:
        target = _safe_resolve(root, base_path)
    except ValueError as exc:
        raise PermissionError(str(exc)) from exc

    if not target.exists():
        raise FileNotFoundError(f"文件不存在: {base_path}")
    if not target.is_file():
        raise ValueError(f"目标不是文件: {base_path}")
    if _is_sensitive_file(target):
        raise PermissionError(f"出于安全保护禁止预览敏感文件: {base_path}")
    if _is_likely_binary(target):
        raise ValueError(f"不支持预览二进制文件: {base_path}")

    try:
        st = target.stat()
    except OSError as exc:
        raise ValueError(f"无法读取文件信息: {exc}") from exc
    if st.st_size > MAX_PREVIEW_SOURCE_BYTES:
        raise ValueError("文件超过 2 MB 预览上限，请在 IDE 中查看")

    try:
        raw = target.read_bytes()
    except OSError as exc:
        raise ValueError(f"读取失败: {exc}") from exc
    if b"\x00" in raw[:2048]:
        raise ValueError(f"不支持预览二进制文件: {base_path}")

    all_lines = raw.decode("utf-8", errors="replace").splitlines()
    total = len(all_lines)
    rel = target.relative_to(root).as_posix()
    lang = target.suffix.lower().lstrip(".")

    if total == 0:
        return {
            "ok": True,
            "path": rel,
            "language": lang,
            "start_line": 0,
            "end_line": 0,
            "total_lines": 0,
            "highlight_start": None,
            "highlight_end": None,
            "truncated": False,
            "has_prev": False,
            "has_next": False,
            "lines": [],
        }

    if start_line is not None:
        s = max(1, min(total, int(start_line)))
    elif hl_start is not None:
        s = max(1, min(total, hl_start - context_before))
    else:
        s = 1

    if end_line is not None:
        e = int(end_line)
    else:
        e = s + default_window - 1
        if hl_end is not None and hl_end > e:
            e = min(s + MAX_READ_LINES - 1, hl_end + 10)
    e = max(s, min(total, s + MAX_READ_LINES - 1, e))

    rows: List[Dict[str, Any]] = []
    byte_budget = MAX_PREVIEW_FILE_BYTES
    truncated = False
    for idx in range(s, e + 1):
        line_txt = all_lines[idx - 1]
        if len(line_txt) > 2000:
            line_txt = line_txt[:2000] + "…"
        cost = len(line_txt.encode("utf-8")) + 1
        if rows and cost > byte_budget:
            truncated = True
            break
        byte_budget = max(0, byte_budget - cost)
        rows.append({"no": idx, "text": line_txt})

    actual_end = rows[-1]["no"] if rows else s
    if hl_start is not None and hl_start > total:
        hl_start = None
        hl_end = None
    elif hl_end is not None:
        hl_end = min(total, hl_end)

    return {
        "ok": True,
        "path": rel,
        "language": lang,
        "start_line": s,
        "end_line": actual_end,
        "total_lines": total,
        "highlight_start": hl_start,
        "highlight_end": hl_end,
        "truncated": truncated,
        "has_prev": s > 1,
        "has_next": actual_end < total,
        "lines": rows,
    }


def execute_readonly_tool(workspace: Path, name: str, arguments: Dict[str, Any]) -> str:
    if name == "list_dir":
        return list_dir(
            workspace,
            path=str(arguments.get("path", ".")),
            depth=int(arguments.get("depth", 2) or 2),
            limit=int(arguments.get("limit", 100) or 100),
        )
    if name == "search_code":
        return search_code(
            workspace,
            query=str(arguments.get("query", "")),
            glob=str(arguments.get("glob", "")),
            max_results=int(arguments.get("max_results", 25) or 25),
        )
    if name == "read_file":
        return read_file(
            workspace,
            path=str(arguments.get("path", "")),
            start_line=int(arguments.get("start_line", 1) or 1),
            end_line=arguments.get("end_line"),
        )
    return f"ERROR: 未知或不允许的只读工具: {name}"


def gather_keyword_context(workspace: Path, transcript_text: str, max_hits: int = 18) -> str:
    """Lightweight keyword search fallback for API models that do not support tool calling."""
    # Extract identifiers / ASCII technical tokens & common API-like paths
    tokens = re.findall(r"[A-Za-z_][A-Za-z0-9_/-]{2,28}", transcript_text or "")
    stop = {
        "the", "and", "for", "with", "this", "that", "from", "have", "will", "api", "json",
        "http", "https", "true", "false", "null", "none", "auto", "manual", "asr",
    }
    picked: List[str] = []
    seen = set()
    for t in tokens:
        tl = t.lower()
        if tl in stop or tl in seen:
            continue
        seen.add(tl)
        picked.append(t)
        if len(picked) >= 5:
            break
    if not picked:
        return ""
    blocks: List[str] = []
    per_kw = max(3, max_hits // len(picked))
    for kw in picked:
        res = search_code(workspace, kw, max_results=per_kw)
        if res and not res.startswith("(未找到") and not res.startswith("ERROR:"):
            blocks.append(f"### 关键词 `{kw}` 命中\n{res}")
    return "\n\n".join(blocks)


_REPO_CONFIG_NAMES = {
    "package.json",
    "tsconfig.json",
    "jsconfig.json",
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "pipfile",
    "go.mod",
    "cargo.toml",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "settings.gradle",
    "settings.gradle.kts",
    "cmakelists.txt",
    "makefile",
    "dockerfile",
    "wrangler.toml",
    "wrangler.json",
    "firebase.json",
    "vercel.json",
    "netlify.toml",
    ".env.example",
    "readme.md",
    "version",
}

_REPO_CONFIG_PATTERNS = (
    "requirements*.txt",
    "vite.config.*",
    "vitest.config.*",
    "next.config.*",
    "nuxt.config.*",
    "webpack.config.*",
    "tailwind.config.*",
    "docker-compose*.yml",
    "docker-compose*.yaml",
    "openapi*.yml",
    "openapi*.yaml",
    "openapi*.json",
    "swagger*.json",
)

_REPO_ENTRY_STEMS = {
    "main",
    "app",
    "index",
    "server",
    "manage",
    "wsgi",
    "asgi",
    "cli",
    "program",
    "bootstrap",
    "startup",
}

_REPO_ROUTE_HINTS = (
    "route",
    "router",
    "controller",
    "handler",
    "endpoint",
    "api",
    "view",
    "graphql",
    "grpc",
    "rpc",
)

_REPO_MODEL_HINTS = (
    "model",
    "schema",
    "entity",
    "entities",
    "migration",
    "prisma",
    "dto",
    "dao",
    "repository",
    "store",
    "types",
    "interface",
    "database",
    "db",
)

_GENERIC_TOP_DIRS = {
    "src", "source", "lib", "libs", "app", "apps", "pkg", "packages", "internal",
    "cmd", "docs", "doc", "test", "tests", "__tests__", "spec", "specs", "scripts",
    "script", "tools", "tool", "assets", "asset", "static", "public", "resources",
    "resource", "config", "configs", "conf", "data", "utils", "util", "helper",
    "helpers", "common", "shared", "core", "base", "types", "components", "pages",
    "views", "styles", "style", "css", "js", "ts", "images", "image", "img", "icons",
    "fonts", "tmp", "temp", "logs", "log", "bin", "examples", "example", "demo",
    "demos", "vendor", "third_party", "installer", "website", "backend", "frontend",
    "desktop", "server", "client", "mobile", "web", "api",
}

_GENERIC_HEADING_TERMS = {
    "readme", "todo", "tbd", "wip", "http", "https", "json", "yaml", "yml", "toml",
    "xml", "html", "css", "sql", "csv", "txt", "md", "pdf", "png", "jpg", "svg",
    "api", "url", "uri", "cli", "gui", "sdk", "ide", "os", "cpu", "gpu", "ram",
    "mit", "gpl", "agpl", "apache", "license", "licensing", "install", "installation",
    "setup", "usage", "quickstart", "quick start", "getting started", "overview",
    "introduction", "intro", "features", "feature", "architecture", "roadmap",
    "changelog", "contributing", "contribution", "security", "faq", "support",
    "acknowledgments", "acknowledgements", "references", "configuration", "config",
    "deployment", "deploy", "development", "testing", "tests", "build", "building",
    "简介", "项目简介", "概述", "介绍", "背景", "目录", "导航", "特性", "核心特性",
    "功能", "核心功能", "功能介绍", "快速开始", "快速上手", "安装", "安装说明",
    "环境要求", "使用", "使用方法", "使用说明", "配置", "配置说明", "架构", "目录结构",
    "项目结构", "开发", "本地开发", "开发指南", "构建", "构建与打包", "打包", "部署",
    "测试", "路线图", "迭代计划", "更新日志", "常见问题", "贡献", "贡献指南",
    "安全", "安全说明", "许可证", "开源协议", "协议", "致谢", "联系方式", "支持",
}

_CODE_EXTS = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".go", ".rs", ".java",
    ".kt", ".cs", ".cpp", ".cc", ".c", ".h", ".hpp", ".rb", ".php", ".swift",
    ".dart", ".vue", ".svelte", ".sql", ".prisma", ".proto", ".graphql", ".gql",
}

_MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_HEADING_PREFIX_RE = re.compile(
    r"^(?:第[一二三四五六七八九十\d]+[章节部分步]\s*|[一二三四五六七八九十]+[、.．]\s*|\d+(?:\.\d+)*[、.．)\s]+)"
)
_HEADING_TOKEN_RE = re.compile(r"`([^`]{2,40})`|\b([A-Za-z][A-Za-z0-9_.-]{1,31})\b")


def _classify_key_file(rel_posix: str, depth: int) -> Optional[str]:
    parts = [p.lower() for p in rel_posix.split("/")]
    fname = parts[-1]
    stem, ext = os.path.splitext(fname)
    if depth <= 2:
        if fname in _REPO_CONFIG_NAMES or any(fnmatch.fnmatch(fname, pat) for pat in _REPO_CONFIG_PATTERNS):
            return "config"
    if ext not in _CODE_EXTS:
        return None
    dir_tokens = set(re.split(r"[^a-z0-9]+", "/".join(parts[:-1])))
    if ext in (".sql", ".prisma") or (dir_tokens & set(_REPO_MODEL_HINTS)) or any(h in stem for h in _REPO_MODEL_HINTS):
        if stem not in ("index", "__init__"):
            return "models"
    if ext in (".proto", ".graphql", ".gql") or (dir_tokens & set(_REPO_ROUTE_HINTS)) or any(h in stem for h in _REPO_ROUTE_HINTS):
        if stem not in ("index", "__init__"):
            return "routes"
    if depth <= 3 and stem in _REPO_ENTRY_STEMS:
        return "entry"
    return None


def build_repo_map(
    workspace: Path,
    max_tree_items: int = 120,
    max_per_dir: int = 20,
    max_depth: int = 3,
    max_key_files: int = 44,
    max_chars: int = 3600,
) -> Dict[str, Any]:
    """Builds a compact, bounded repository structure summary cached in memory for prompt injection."""
    t0 = time.monotonic()
    try:
        root = workspace.resolve()
    except OSError:
        return {
            "workspace": str(workspace),
            "ready": False,
            "text": "",
            "tree_count": 0,
            "key_file_count": 0,
            "truncated": False,
            "chars": 0,
            "generated_at": "",
            "elapsed_ms": 0,
        }
    if not root.is_dir():
        return {
            "workspace": str(root),
            "ready": False,
            "text": "",
            "tree_count": 0,
            "key_file_count": 0,
            "truncated": False,
            "chars": 0,
            "generated_at": "",
            "elapsed_ms": 0,
        }

    tree_entries: List[str] = []
    buckets: Dict[str, List[str]] = {
        "config": [],
        "entry": [],
        "routes": [],
        "models": [],
    }
    bucket_caps = {"config": 12, "entry": 10, "routes": 12, "models": 12}
    truncated = False
    visited_nodes = 0
    max_visited = 1800

    # Breadth-first scan keeps top-level balance so one huge folder cannot starve siblings
    q: "deque[Tuple[Path, int]]" = deque([(root, 1)])
    while q and visited_nodes < max_visited:
        cur, depth = q.popleft()
        try:
            children = sorted(cur.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            continue
        shown_here = 0
        omitted_here = 0
        for entry in children:
            visited_nodes += 1
            if visited_nodes > max_visited:
                truncated = True
                break
            name = entry.name
            try:
                is_link = entry.is_symlink()
                is_dir = entry.is_dir() and not is_link
            except OSError:
                continue
            if is_dir:
                if _is_ignored_name(name):
                    continue
                rel = entry.relative_to(root).as_posix() + "/"
                if shown_here < max_per_dir and len(tree_entries) < max_tree_items:
                    tree_entries.append(rel)
                    shown_here += 1
                else:
                    omitted_here += 1
                    truncated = True
                if depth < max_depth:
                    q.append((entry, depth + 1))
            else:
                if is_link or name in (".DS_Store", "Thumbs.db"):
                    continue
                rel = entry.relative_to(root).as_posix()
                if shown_here < max_per_dir and len(tree_entries) < max_tree_items:
                    tree_entries.append(rel)
                    shown_here += 1
                else:
                    omitted_here += 1
                    truncated = True
                cat = _classify_key_file(rel, depth)
                if cat and len(buckets[cat]) < bucket_caps[cat]:
                    buckets[cat].append(rel)
        if omitted_here > 0 and len(tree_entries) < max_tree_items:
            rel_dir = "." if cur == root else cur.relative_to(root).as_posix()
            tree_entries.append(f"{rel_dir}/... (+{omitted_here} 项)")

    # Sort tree paths lexicographically so directories group cleanly next to their children
    tree_entries.sort(key=lambda s: (s.count("/") > 1, s.lower()))

    sections: List[str] = []
    key_labels = (
        ("config", "关键配置"),
        ("entry", "入口文件"),
        ("routes", "路由/接口"),
        ("models", "模型/Schema"),
    )
    key_lines: List[str] = []
    total_keys = 0
    for cat, label in key_labels:
        items = buckets[cat]
        if not items or total_keys >= max_key_files:
            continue
        room = max_key_files - total_keys
        picked = items[:room]
        total_keys += len(picked)
        key_lines.append(f"- {label}: " + ", ".join(f"`{p}`" for p in picked))
    if key_lines:
        sections.append("关键文件索引：\n" + "\n".join(key_lines))

    if tree_entries:
        tree_block = "\n".join(tree_entries)
        if truncated:
            tree_block += "\n... (目录摘要已按上限裁剪，必要时可用 list_dir/search_code 下钻)"
        sections.append(f"目录树摘要（depth≤{max_depth}）：\n```\n{tree_block}\n```")
    else:
        sections.append("目录树摘要：(空目录)")

    text = "\n\n".join(sections)
    if len(text) > max_chars:
        truncated = True
        head = text[: max(200, max_chars - 36)].rstrip()
        if head.count("```") % 2 == 1:
            head += "\n```"
        text = head + "\n... (Repo Map 已截断)"

    elapsed_ms = int(round((time.monotonic() - t0) * 1000))
    return {
        "workspace": str(root),
        "ready": True,
        "text": text,
        "tree_count": len(tree_entries),
        "key_file_count": total_keys,
        "truncated": truncated,
        "chars": len(text),
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_ms": elapsed_ms,
    }


def scan_workspace_hotword_candidates(workspace: Path, limit: int = 24) -> List[str]:
    """Extracts default domain glossary candidates from top-level folder names and README headings."""
    try:
        root = workspace.resolve()
    except OSError:
        return []
    if not root.is_dir():
        return []

    candidates: List[str] = []
    seen_lower: set[str] = set()

    def _add(raw_term: str) -> None:
        if len(candidates) >= limit:
            return
        term = raw_term.strip().strip("`\"'“”‘’()（）[]【】:：,，。！？!?.·—-")
        term = re.sub(r"\s+", " ", term)
        if len(term) < 2 or len(term) > 36:
            return
        low = term.lower()
        if low in seen_lower or low in _GENERIC_HEADING_TERMS or low in _GENERIC_TOP_DIRS:
            return
        if re.fullmatch(r"[\d.vV_-]+", term):
            return
        seen_lower.add(low)
        candidates.append(term)

    # 1. Workspace directory name & non-generic top-level directories
    _add(root.name)
    try:
        for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if len(candidates) >= limit:
                break
            try:
                if not entry.is_dir() or entry.is_symlink():
                    continue
            except OSError:
                continue
            if _is_ignored_name(entry.name):
                continue
            _add(entry.name)
    except OSError:
        pass

    # 2. Markdown headings (H1-H3) & backticked technical terms from README
    readme_file: Optional[Path] = None
    for fname in ("README.md", "readme.md", "README.zh-CN.md", "README_CN.md", "README.zh.md"):
        cand = root / fname
        try:
            if cand.is_file() and not cand.is_symlink():
                readme_file = cand
                break
        except OSError:
            continue

    if readme_file is not None and len(candidates) < limit:
        try:
            with readme_file.open("rb") as fh:
                raw = fh.read(16 * 1024)
            text = raw.decode("utf-8", errors="ignore")
        except OSError:
            text = ""
        in_fence = False
        for line in text.splitlines():
            ls = line.strip()
            if ls.startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence or not ls.startswith("#"):
                continue
            m = re.match(r"^#{1,3}\s+(.+?)\s*#*$", ls)
            if not m:
                continue
            heading = _MD_LINK_RE.sub(r"\1", m.group(1)).strip()
            # Pull inline backticked identifiers or ASCII tech tokens first
            for code_tok, ascii_tok in _HEADING_TOKEN_RE.findall(heading):
                tok = code_tok or ascii_tok
                if tok:
                    _add(tok)
            plain = heading.replace("`", "")
            plain = _HEADING_PREFIX_RE.sub("", plain).strip()
            plain = re.sub(r"^[^\w\u4e00-\u9fff]+", "", plain).strip()
            for part in re.split(r"[|｜/·：:—–]+", plain):
                part = part.strip()
                if 2 <= len(part) <= 18:
                    _add(part)
            if len(candidates) >= limit:
                break

    return candidates[:limit]


def _normalize_related_files(raw: Any, limit: int = 8) -> List[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        items = [raw] if raw.strip() else []
    elif isinstance(raw, list):
        items = raw
    else:
        return []
    out: List[str] = []
    seen: set[str] = set()
    for f in items:
        s = str(f or "").strip().strip("`")
        if s and s not in seen:
            seen.add(s)
            out.append(s)
            if len(out) >= limit:
                break
    return out


def _normalize_entry_ids(raw: Any, limit: int = 12) -> List[int]:
    if raw is None or raw == "":
        return []
    tokens: List[Any]
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        tokens = [int(raw)]
    elif isinstance(raw, str):
        tokens = re.findall(r"\d+", raw)
    elif isinstance(raw, list):
        tokens = []
        for item in raw:
            if isinstance(item, (int, float)) and not isinstance(item, bool):
                tokens.append(int(item))
            elif isinstance(item, str):
                tokens.extend(re.findall(r"\d+", item))
    else:
        return []
    out: List[int] = []
    seen: set[int] = set()
    for t in tokens:
        try:
            val = int(t)
        except (TypeError, ValueError):
            continue
        if val > 0 and val not in seen:
            seen.add(val)
            out.append(val)
            if len(out) >= limit:
                break
    return out


def _looks_like_analysis(obj: Any) -> bool:
    if not isinstance(obj, dict):
        return False
    keys = set(obj.keys())
    return bool(keys & {"summary", "open_questions", "code_conflicts", "confirmed_requirements", "rejected_decisions"})


def _extract_balanced_json_objects(text: str) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    n = len(text)
    i = 0
    while i < n:
        if text[i] != "{":
            i += 1
            continue
        depth = 0
        in_str = False
        esc = False
        for j in range(i, n):
            ch = text[j]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        chunk = text[i : j + 1]
                        try:
                            parsed = json.loads(chunk)
                            if isinstance(parsed, dict):
                                results.append(parsed)
                        except Exception:
                            pass
                        i = j
                        break
        i += 1
    return results


def parse_analysis_payload(raw_text: str) -> Tuple[Optional[Dict[str, Any]], str]:
    """Extracts `(analysis_dict, session_id)` from raw LLM text, CLI JSON, or NDJSON."""
    text = (raw_text or "").strip()
    if not text:
        return None, ""

    session_id = ""

    def _pick_session_id(obj: Any) -> str:
        if not isinstance(obj, dict):
            return ""
        for k in ("session_id", "sessionId", "conversation_id", "conversationId", "thread_id", "threadId"):
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
        for sub_k in ("conversation", "metadata", "session"):
            sub = obj.get(sub_k)
            if isinstance(sub, dict):
                v = sub.get("id") or sub.get("session_id") or sub.get("conversation_id")
                if isinstance(v, str) and v.strip():
                    return v.strip()
        return ""

    def _unwrap_envelope(obj: Any) -> Optional[Dict[str, Any]]:
        nonlocal session_id
        if not isinstance(obj, dict):
            return None
        sid = _pick_session_id(obj)
        if sid and not session_id:
            session_id = sid
        # Claude Code `--json-schema` puts validated JSON under `structured_output`
        so = obj.get("structured_output")
        if _looks_like_analysis(so):
            return so
        if _looks_like_analysis(obj):
            return obj
        # Unwrap nested response/result text or dict
        for k in ("result", "response", "output", "text", "content", "message", "final_output", "data"):
            val = obj.get(k)
            if isinstance(val, dict):
                found = _unwrap_envelope(val)
                if found:
                    return found
            elif isinstance(val, str) and val.strip():
                inner, inner_sid = parse_analysis_payload(val)
                if inner_sid and not session_id:
                    session_id = inner_sid
                if inner:
                    return inner
            elif isinstance(val, list):
                for item in reversed(val):
                    if isinstance(item, dict):
                        found = _unwrap_envelope(item)
                        if found:
                            return found
        return None

    # 1. Direct JSON object
    try:
        direct = json.loads(text)
        if isinstance(direct, dict):
            found = _unwrap_envelope(direct)
            if found:
                return found, session_id
    except Exception:
        pass

    # 2. NDJSON stream (e.g. `codex exec --json` or `stream-json`)
    ndjson_objs: List[Dict[str, Any]] = []
    for line in text.splitlines():
        ls = line.strip()
        if not ls or not ls.startswith("{"):
            continue
        try:
            obj = json.loads(ls)
            if isinstance(obj, dict):
                sid = _pick_session_id(obj)
                if sid:
                    session_id = sid
                ndjson_objs.append(obj)
        except Exception:
            continue
    for obj in reversed(ndjson_objs):
        # Codex `item.completed` -> `item: {type: "agent_message", text: "..."}`
        if isinstance(obj.get("item"), dict):
            found = _unwrap_envelope(obj["item"])
            if found:
                return found, session_id
        found = _unwrap_envelope(obj)
        if found:
            return found, session_id

    # 3. Fenced ```json ... ``` blocks (prefer last block)
    fenced = re.findall(r"```(?:json)?\s*\n?(.*?)```", text, re.DOTALL | re.IGNORECASE)
    for block in reversed(fenced):
        try:
            obj = json.loads(block.strip())
            if isinstance(obj, dict):
                found = _unwrap_envelope(obj)
                if found:
                    return found, session_id
        except Exception:
            continue

    # 4. Balanced `{...}` scan (prefer last analysis-like dict)
    for obj in reversed(_extract_balanced_json_objects(text)):
        found = _unwrap_envelope(obj)
        if found:
            return found, session_id

    return None, session_id


_FP_STRIP_RE = re.compile(r"[\s，。！？、,.!?;；:：~～…·—\-_（）()\[\]【】\"'“”‘’「」『』《》<>`]+")


def _normalize_match_text(text: str) -> str:
    return _FP_STRIP_RE.sub("", str(text or "").strip()).lower()


def item_fingerprint(category: str, item: Dict[str, Any]) -> str:
    """Stable normalized fingerprint used to prevent deleted/converted items from resurrecting."""
    cat = str(category or "").strip().lower()
    if cat in ("question", "open_questions"):
        key_txt = str(item.get("question") or "")
        cat = "question"
    elif cat in ("conflict", "code_conflicts"):
        key_txt = str(item.get("title") or item.get("detail") or "")
        cat = "conflict"
    elif cat in ("requirement", "confirmed_requirements"):
        key_txt = str(item.get("content") or "")
        cat = "requirement"
    elif cat in ("rejected", "rejected_decisions"):
        key_txt = str(item.get("proposal") or item.get("reason") or "")
        cat = "rejected"
    else:
        key_txt = str(item.get("title") or item.get("content") or item.get("question") or "")
    norm = _normalize_match_text(key_txt)
    return f"{cat}:{norm}" if norm else ""


def _text_similarity(a: str, b: str) -> float:
    """Character-bigram Dice coefficient (works well for both Chinese and English fallback matching)."""
    na = _normalize_match_text(a)
    nb = _normalize_match_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    if len(na) >= 4 and len(nb) >= 4 and (na in nb or nb in na):
        return 0.85
    if len(na) < 2 or len(nb) < 2:
        return 0.0
    ba = {na[i : i + 2] for i in range(len(na) - 1)}
    bb = {nb[i : i + 2] for i in range(len(nb) - 1)}
    inter = len(ba & bb)
    return (2.0 * inter) / float(len(ba) + len(bb))


def _coerce_positive_int(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    try:
        n = int(val)
        return n if n > 0 else None
    except (TypeError, ValueError):
        return None


def _extract_line_bounds(
    item: Dict[str, Any],
    primary_file: str = "",
) -> Tuple[Optional[int], Optional[int]]:
    ls = _coerce_positive_int(item.get("line_start"))
    le = _coerce_positive_int(item.get("line_end"))
    if ls is None and primary_file:
        _, ref_s, ref_e = parse_file_reference(primary_file)
        ls = ref_s
        if le is None:
            le = ref_e
    if ls is not None and (le is None or le < ls):
        le = ls
    return ls, le


def _attach_line_hint(file_str: str, line_start: Optional[int], line_end: Optional[int]) -> str:
    cleaned = str(file_str or "").strip().strip("`")
    if not cleaned or line_start is None:
        return cleaned
    base, existing_s, _ = parse_file_reference(cleaned)
    if existing_s is not None:
        return cleaned
    if line_end is not None and line_end > line_start:
        return f"{base}:{line_start}-{line_end}"
    return f"{base}:{line_start}"


def _find_prev_match(
    item_id: str,
    primary_text: str,
    prev_list: List[Dict[str, Any]],
    text_getter: Any,
    used_prev_indices: set[int],
) -> Tuple[Optional[int], Optional[Dict[str, Any]]]:
    """Matches candidate item against existing items: exact ID first, then text similarity fallback."""
    if item_id:
        for idx, prev_it in enumerate(prev_list):
            if idx in used_prev_indices:
                continue
            if str(prev_it.get("id") or "").strip() == item_id:
                return idx, prev_it
    best_idx: Optional[int] = None
    best_score = 0.0
    for idx, prev_it in enumerate(prev_list):
        if idx in used_prev_indices:
            continue
        score = _text_similarity(primary_text, str(text_getter(prev_it) or ""))
        if score >= 0.58 and score > best_score:
            best_score = score
            best_idx = idx
    if best_idx is not None:
        return best_idx, prev_list[best_idx]
    return None, None


def settle_analysis_fast_cards(existing: Optional[Dict[str, Any]]) -> Tuple[Dict[str, Any], bool]:
    """Finalizes any lingering `confidence_stage == 'fast'` cards so UI never sticks in fast-check state."""
    if not isinstance(existing, dict):
        return {}, False
    updated = json.loads(json.dumps(existing, ensure_ascii=False))
    changed = False
    for key in ("open_questions", "code_conflicts", "confirmed_requirements", "rejected_decisions"):
        items = updated.get(key)
        if not isinstance(items, list):
            continue
        for it in items:
            if isinstance(it, dict) and it.get("confidence_stage") == "fast":
                it["confidence_stage"] = "verified"
                it.pop("fast_turn_id", None)
                changed = True
    if updated.get("analysis_stage") == "fast":
        updated["analysis_stage"] = "verified"
        changed = True
    if changed:
        updated["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    return updated, changed


def normalize_and_merge_analysis(
    candidate: Dict[str, Any],
    existing: Optional[Dict[str, Any]],
    latest_entry_id: int,
    my_profile: Optional[Dict[str, Any]] = None,
    *,
    stage: str = "verified",
    turn_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Normalizes schema fields, merges Fast/Slow stages safely, and protects user edits & deletions.

    Invariants:
    - Items with `edited_by_user == True` are never overwritten or deleted by AI turns.
    - Items matching `deleted_fingerprints` are dropped (prevents resurrection after review deletion).
    - `open_questions` with `resolved == True` preserve their resolved status (and `converted_to`).
    - When `stage == "fast"`, existing `"verified"` items are preserved and never downgraded to `"fast"`.
    - When `stage == "verified"`, matches existing `"fast"` items by ID first (similarity fallback) and
      upgrades them cleanly with exact `line_start` / `line_end`.
    """
    is_fast = str(stage or "verified").strip().lower() == "fast"
    stage_label = "fast" if is_fast else "verified"
    prev = existing if isinstance(existing, dict) else {}

    deleted_fps_list: List[str] = [
        str(fp).strip()
        for fp in (prev.get("deleted_fingerprints") or [])
        if str(fp).strip()
    ][-200:]
    deleted_fps = set(deleted_fps_list)

    def _is_deleted(cat: str, item: Dict[str, Any]) -> bool:
        fp = item_fingerprint(cat, item)
        return bool(fp and fp in deleted_fps)

    # ── 1. Open Questions ───────────────────────────────────────────────────
    prev_qs = [q for q in (prev.get("open_questions") or []) if isinstance(q, dict)]
    resolved_ids = {str(q["id"]).strip() for q in prev_qs if q.get("resolved") and q.get("id")}
    resolved_texts = {str(q["question"]).strip() for q in prev_qs if q.get("resolved") and q.get("question")}

    raw_qs = candidate.get("open_questions")
    norm_qs: List[Dict[str, Any]] = []
    used_prev_q: set[int] = set()
    if isinstance(raw_qs, list):
        for idx, q in enumerate(raw_qs, 1):
            if not isinstance(q, dict):
                continue
            q_text = str(q.get("question") or "").strip()
            if not q_text:
                continue
            qid = str(q.get("id") or f"q{idx}").strip() or f"q{idx}"
            if _is_deleted("question", {"question": q_text}):
                continue
            p_idx, p_match = _find_prev_match(qid, q_text, prev_qs, lambda x: x.get("question"), used_prev_q)
            if p_idx is not None:
                used_prev_q.add(p_idx)
            # Never overwrite user-edited items
            if p_match is not None and p_match.get("edited_by_user"):
                kept = dict(p_match)
                kept.setdefault("confidence_stage", "verified")
                kept.setdefault("edited_by_user", True)
                norm_qs.append(kept)
                continue
            # Fast pass must never downgrade an already verified question
            if is_fast and p_match is not None and p_match.get("confidence_stage", "verified") == "verified":
                kept = dict(p_match)
                kept.setdefault("confidence_stage", "verified")
                norm_qs.append(kept)
                continue

            prio = str(q.get("priority") or "medium").strip().lower()
            if prio not in ("high", "medium", "low"):
                prio = "medium"
            related = _normalize_related_files(q.get("related_files"))
            ls, le = _extract_line_bounds(q, related[0] if related else "")
            if related and ls is not None:
                related[0] = _attach_line_hint(related[0], ls, le)
            is_resolved = (
                bool(q.get("resolved", False))
                or (qid in resolved_ids)
                or (q_text in resolved_texts)
                or bool(p_match and p_match.get("resolved"))
            )
            entry_q: Dict[str, Any] = {
                "id": qid,
                "priority": prio,
                "question": q_text,
                "reason": str(q.get("reason") or "").strip(),
                "related_files": related,
                "resolved": is_resolved,
                "confidence_stage": stage_label,
                "line_start": ls,
                "line_end": le,
                "edited_by_user": False,
            }
            if is_fast and turn_id is not None:
                entry_q["fast_turn_id"] = int(turn_id)
            if p_match and p_match.get("converted_to"):
                entry_q["converted_to"] = p_match["converted_to"]
            norm_qs.append(entry_q)
    elif prev_qs:
        norm_qs = [dict(q) for q in prev_qs]
        used_prev_q = set(range(len(prev_qs)))

    # Preserve unmerged user-edited items (and existing verified items during fast pass)
    for idx, pq in enumerate(prev_qs):
        if idx in used_prev_q:
            continue
        if pq.get("edited_by_user") or (is_fast and pq.get("confidence_stage", "verified") == "verified"):
            kept = dict(pq)
            kept.setdefault("confidence_stage", "verified")
            norm_qs.append(kept)

    # ── 2. Code Conflicts ───────────────────────────────────────────────────
    prev_cs = [c for c in (prev.get("code_conflicts") or []) if isinstance(c, dict)]
    raw_cs = candidate.get("code_conflicts")
    norm_cs: List[Dict[str, Any]] = []
    used_prev_c: set[int] = set()
    if isinstance(raw_cs, list):
        for idx, c in enumerate(raw_cs, 1):
            if not isinstance(c, dict):
                continue
            title = str(c.get("title") or "").strip()
            detail = str(c.get("detail") or "").strip()
            if not (title or detail):
                continue
            cid = str(c.get("id") or f"c{idx}").strip() or f"c{idx}"
            if _is_deleted("conflict", {"title": title or detail[:40], "detail": detail}):
                continue
            p_idx, p_match = _find_prev_match(cid, title or detail, prev_cs, lambda x: x.get("title") or x.get("detail"), used_prev_c)
            if p_idx is not None:
                used_prev_c.add(p_idx)
            if p_match is not None and p_match.get("edited_by_user"):
                kept = dict(p_match)
                kept.setdefault("confidence_stage", "verified")
                kept.setdefault("edited_by_user", True)
                norm_cs.append(kept)
                continue
            if is_fast and p_match is not None and p_match.get("confidence_stage", "verified") == "verified":
                kept = dict(p_match)
                kept.setdefault("confidence_stage", "verified")
                norm_cs.append(kept)
                continue

            sev = str(c.get("severity") or "warning").strip().lower()
            if sev not in ("error", "warning", "info"):
                sev = "warning"
            file_raw = str(c.get("file") or "").strip().strip("`")
            ls, le = _extract_line_bounds(c, file_raw)
            file_val = _attach_line_hint(file_raw, ls, le) if file_raw else ""
            entry_c: Dict[str, Any] = {
                "id": cid,
                "severity": sev,
                "title": title or detail[:40],
                "detail": detail,
                "file": file_val,
                "confidence_stage": stage_label,
                "line_start": ls,
                "line_end": le,
                "edited_by_user": False,
            }
            if is_fast and turn_id is not None:
                entry_c["fast_turn_id"] = int(turn_id)
            norm_cs.append(entry_c)
    elif prev_cs:
        norm_cs = [dict(c) for c in prev_cs]
        used_prev_c = set(range(len(prev_cs)))

    for idx, pc in enumerate(prev_cs):
        if idx in used_prev_c:
            continue
        if pc.get("edited_by_user") or (is_fast and pc.get("confidence_stage", "verified") == "verified"):
            kept = dict(pc)
            kept.setdefault("confidence_stage", "verified")
            norm_cs.append(kept)

    # ── 3. Confirmed Requirements ───────────────────────────────────────────
    my_label = str((my_profile or {}).get("display_label") or "我").strip() or "我"
    prev_rs = [r for r in (prev.get("confirmed_requirements") or []) if isinstance(r, dict)]
    raw_rs = candidate.get("confirmed_requirements")
    norm_rs: List[Dict[str, Any]] = []
    used_prev_r: set[int] = set()
    if isinstance(raw_rs, list):
        for idx, r in enumerate(raw_rs, 1):
            if not isinstance(r, dict):
                continue
            content = str(r.get("content") or "").strip()
            if not content:
                continue
            rid = str(r.get("id") or f"r{idx}").strip() or f"r{idx}"
            if _is_deleted("requirement", {"content": content}):
                continue
            p_idx, p_match = _find_prev_match(rid, content, prev_rs, lambda x: x.get("content"), used_prev_r)
            if p_idx is not None:
                used_prev_r.add(p_idx)
            if p_match is not None and p_match.get("edited_by_user"):
                kept = dict(p_match)
                kept.setdefault("confidence_stage", "verified")
                kept.setdefault("edited_by_user", True)
                norm_rs.append(kept)
                continue
            if is_fast and p_match is not None and p_match.get("confidence_stage", "verified") == "verified":
                kept = dict(p_match)
                kept.setdefault("confidence_stage", "verified")
                norm_rs.append(kept)
                continue

            otype = str(r.get("owner_type") or "unassigned").strip().lower()
            if otype not in ("me", "other", "unassigned"):
                otype = "unassigned"
            owner = str(r.get("owner") or "").strip()
            if otype == "me" and not owner:
                owner = my_label
            elif otype == "unassigned":
                owner = owner or "待认领"
            related = _normalize_related_files(r.get("related_files"))
            ls, le = _extract_line_bounds(r, related[0] if related else "")
            if related and ls is not None:
                related[0] = _attach_line_hint(related[0], ls, le)
            entry_r: Dict[str, Any] = {
                "id": rid,
                "module": str(r.get("module") or "通用").strip() or "通用",
                "owner_type": otype,
                "owner": owner,
                "owner_reason": str(r.get("owner_reason") or "").strip(),
                "content": content,
                "related_files": related,
                "source_entry_ids": _normalize_entry_ids(r.get("source_entry_ids")),
                "confidence_stage": stage_label,
                "line_start": ls,
                "line_end": le,
                "edited_by_user": False,
            }
            if is_fast and turn_id is not None:
                entry_r["fast_turn_id"] = int(turn_id)
            norm_rs.append(entry_r)
    elif prev_rs:
        for r in prev_rs:
            item = dict(r)
            item["related_files"] = _normalize_related_files(item.get("related_files"))
            item["source_entry_ids"] = _normalize_entry_ids(item.get("source_entry_ids"))
            item.setdefault("confidence_stage", "verified")
            norm_rs.append(item)
        used_prev_r = set(range(len(prev_rs)))

    for idx, pr in enumerate(prev_rs):
        if idx in used_prev_r:
            continue
        if pr.get("edited_by_user") or (is_fast and pr.get("confidence_stage", "verified") == "verified"):
            kept = dict(pr)
            kept.setdefault("confidence_stage", "verified")
            norm_rs.append(kept)

    # ── 4. Rejected Decisions ───────────────────────────────────────────────
    prev_rj = [d for d in (prev.get("rejected_decisions") or []) if isinstance(d, dict)]
    raw_rj = candidate.get("rejected_decisions")
    norm_rj: List[Dict[str, Any]] = []
    used_prev_rj: set[int] = set()
    if isinstance(raw_rj, list):
        for idx, d in enumerate(raw_rj, 1):
            if not isinstance(d, dict):
                continue
            proposal = str(d.get("proposal") or d.get("title") or d.get("content") or "").strip()
            reason = str(d.get("reason") or d.get("detail") or "").strip()
            if not (proposal or reason):
                continue
            did = str(d.get("id") or f"d{idx}").strip() or f"d{idx}"
            if _is_deleted("rejected", {"proposal": proposal or reason[:60], "reason": reason}):
                continue
            p_idx, p_match = _find_prev_match(did, proposal or reason, prev_rj, lambda x: x.get("proposal") or x.get("reason"), used_prev_rj)
            if p_idx is not None:
                used_prev_rj.add(p_idx)
            if p_match is not None and p_match.get("edited_by_user"):
                kept = dict(p_match)
                kept.setdefault("confidence_stage", "verified")
                kept.setdefault("edited_by_user", True)
                norm_rj.append(kept)
                continue
            if is_fast and p_match is not None and p_match.get("confidence_stage", "verified") == "verified":
                kept = dict(p_match)
                kept.setdefault("confidence_stage", "verified")
                norm_rj.append(kept)
                continue
            entry_d: Dict[str, Any] = {
                "id": did,
                "proposal": proposal or reason[:60],
                "reason": reason,
                "source_entry_ids": _normalize_entry_ids(d.get("source_entry_ids")),
                "confidence_stage": stage_label,
                "edited_by_user": False,
            }
            if is_fast and turn_id is not None:
                entry_d["fast_turn_id"] = int(turn_id)
            norm_rj.append(entry_d)
    elif prev_rj:
        for idx, d in enumerate(prev_rj, 1):
            proposal = str(d.get("proposal") or d.get("title") or d.get("content") or "").strip()
            reason = str(d.get("reason") or d.get("detail") or "").strip()
            if not (proposal or reason):
                continue
            norm_rj.append(
                {
                    "id": str(d.get("id") or f"d{idx}").strip() or f"d{idx}",
                    "proposal": proposal or reason[:60],
                    "reason": reason,
                    "source_entry_ids": _normalize_entry_ids(d.get("source_entry_ids")),
                    "confidence_stage": str(d.get("confidence_stage") or "verified"),
                    "edited_by_user": bool(d.get("edited_by_user", False)),
                }
            )
        used_prev_rj = set(range(len(prev_rj)))

    for idx, pd in enumerate(prev_rj):
        if idx in used_prev_rj:
            continue
        if pd.get("edited_by_user") or (is_fast and pd.get("confidence_stage", "verified") == "verified"):
            kept = dict(pd)
            kept.setdefault("confidence_stage", "verified")
            norm_rj.append(kept)

    summary = str(candidate.get("summary") or "").strip() or str(prev.get("summary") or "").strip()
    cand_eid = 0
    try:
        cand_eid = int(candidate.get("last_processed_entry_id") or 0)
    except (TypeError, ValueError):
        cand_eid = 0
    prev_eid = 0
    try:
        prev_eid = int(prev.get("last_processed_entry_id") or 0)
    except (TypeError, ValueError):
        prev_eid = 0

    return {
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "last_processed_entry_id": max(int(latest_entry_id or 0), cand_eid, prev_eid),
        "analysis_stage": stage_label,
        "summary": summary or "已完成本轮会议转写分析。",
        "open_questions": norm_qs,
        "code_conflicts": norm_cs,
        "confirmed_requirements": norm_rs,
        "rejected_decisions": norm_rj,
        "deleted_fingerprints": deleted_fps_list,
    }


def _format_entry_refs(entry_ids: Any) -> str:
    ids = _normalize_entry_ids(entry_ids)
    if not ids:
        return ""
    return "原话 " + "、".join(f"#{i}" for i in ids)


def _format_req_suffix(r: Dict[str, Any], include_owner_reason: bool = True) -> str:
    parts: List[str] = []
    if include_owner_reason and r.get("owner_reason"):
        parts.append(str(r["owner_reason"]).strip())
    files = _normalize_related_files(r.get("related_files"))
    refs = _format_entry_refs(r.get("source_entry_ids"))
    if refs:
        parts.append(refs)
    meta = f" _（{' · '.join(parts)}）_" if parts else ""
    file_tags = " " + " ".join(f"`{f}`" for f in files) if files else ""
    return f"{meta}{file_tags}"


def render_prd_markdown(
    workspace_name: str,
    workspace_path: str,
    analysis: Dict[str, Any],
    my_profile: Optional[Dict[str, Any]] = None,
    agent_name: str = "AI 助手",
    transcript_entries: Optional[List[Dict[str, Any]]] = None,
) -> str:
    """Renders a clean structured PRD draft from normalized `analysis.json`."""
    now_str = analysis.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    my_label = str((my_profile or {}).get("display_label") or "我").strip() or "我"
    reqs = analysis.get("confirmed_requirements") or []
    qs = analysis.get("open_questions") or []
    cs = analysis.get("code_conflicts") or []
    rejected = analysis.get("rejected_decisions") or []

    me_reqs = [r for r in reqs if r.get("owner_type") == "me"]
    other_reqs = [r for r in reqs if r.get("owner_type") == "other"]
    open_reqs = [r for r in reqs if r.get("owner_type") not in ("me", "other")]

    lines: List[str] = [
        f"# {workspace_name} · 会议需求规格草稿（PRD）",
        "",
        f"> 工作区：`{workspace_path}`  ",
        f"> 最近同步：{now_str} · 分析引擎：{agent_name} · 已处理至 #{int(analysis.get('last_processed_entry_id', 0))}",
        "",
        "## 1. 背景与当前进展",
        "",
        analysis.get("summary") or "暂无摘要。",
        "",
        "## 2. 最终拍板需求",
        "",
        f"### 2.1 我的待办清单（{my_label}）",
        "",
    ]
    if me_reqs:
        for i, r in enumerate(me_reqs, 1):
            lines.append(f"{i}. **[{r.get('module', '通用')}]** {r.get('content', '')}{_format_req_suffix(r)}")
    else:
        lines.append("- 暂未识别到明确指派给我的需求。")

    lines.extend(["", "### 2.2 其他成员分工", ""])
    if other_reqs:
        for i, r in enumerate(other_reqs, 1):
            who = r.get("owner") or "其他同事"
            lines.append(f"{i}. **{who}** · **[{r.get('module', '通用')}]** {r.get('content', '')}{_format_req_suffix(r)}")
    else:
        lines.append("- 暂无。")

    lines.extend(["", "### 2.3 待认领事项", ""])
    if open_reqs:
        for i, r in enumerate(open_reqs, 1):
            lines.append(f"{i}. **[{r.get('module', '通用')}]** {r.get('content', '')}{_format_req_suffix(r, include_owner_reason=False)}")
    else:
        lines.append("- 暂无。")

    lines.extend(["", "## 3. 待确认追问（Open Questions）", ""])
    visible_qs = [q for q in qs if not q.get("converted_to")]
    if visible_qs:
        prio_label = {"high": "高", "medium": "中", "low": "低"}
        for q in visible_qs:
            mark = "x" if q.get("resolved") else " "
            pl = prio_label.get(str(q.get("priority", "medium")).lower(), "中")
            files = _normalize_related_files(q.get("related_files"))
            file_tag = " " + " ".join(f"`{f}`" for f in files) if files else ""
            reason = f" — {q['reason']}" if q.get("reason") else ""
            lines.append(f"- [{mark}] **[{pl}]** {q.get('question', '')}{reason}{file_tag}")
    else:
        lines.append("- 暂无待确认追问。")

    lines.extend(["", "## 4. 已否决方案及原因", ""])
    if rejected:
        for i, d in enumerate(rejected, 1):
            proposal = str(d.get("proposal") or "").strip()
            reason = str(d.get("reason") or "").strip()
            refs = _format_entry_refs(d.get("source_entry_ids"))
            reason_txt = f" — {reason}" if reason else ""
            ref_txt = f" _（{refs}）_" if refs else ""
            lines.append(f"{i}. **{proposal}**{reason_txt}{ref_txt}")
    else:
        lines.append("- 暂未记录已否决方案。")

    lines.extend(["", "## 5. 已知代码冲突风险", ""])
    if cs:
        sev_label = {"error": "阻塞", "warning": "风险", "info": "提示"}
        for c in cs:
            sl = sev_label.get(str(c.get("severity", "warning")).lower(), "风险")
            ftag = f" (`{c['file']}`)" if c.get("file") else ""
            lines.append(f"- **[{sl}] {c.get('title', '')}**{ftag}：{c.get('detail', '')}")
    else:
        lines.append("- 暂未发现明显代码冲突。")

    if transcript_entries:
        lines.extend(["", "## 6. 原始语音转写记录", ""])
        for e in transcript_entries:
            lines.append(f"- **[{e.get('ts', '')}] [{e.get('speaker', '')}]** {e.get('text', '')}")

    lines.append("")
    return "\n".join(lines)


def write_analysis_and_prd(
    workspace: Path,
    analysis: Dict[str, Any],
    my_profile: Optional[Dict[str, Any]] = None,
    agent_name: str = "AI 助手",
) -> Tuple[Path, Path]:
    """Atomically writes `.meeting-copilot/analysis.json` and `PRD_draft.md`."""
    cdir = workspace / ".meeting-copilot"
    cdir.mkdir(parents=True, exist_ok=True)

    af = cdir / "analysis.json"
    tmp_a = af.with_suffix(".json.tmp")
    tmp_a.write_text(json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_a, af)

    pf = cdir / "PRD_draft.md"
    md = render_prd_markdown(workspace.name, str(workspace), analysis, my_profile=my_profile, agent_name=agent_name)
    tmp_p = pf.with_suffix(".md.tmp")
    tmp_p.write_text(md, encoding="utf-8")
    os.replace(tmp_p, pf)
    return af, pf
