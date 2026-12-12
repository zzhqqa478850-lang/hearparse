"""Persistent incremental code indexer & deep hotword extractor for 听析 (HearParse).

Stores a lightweight symbol/route/schema index atomically in
`<workspace>/.meeting-copilot/repo_index.json` (never touching business source files).

Design highlights:
- Strictly normalizes all file keys and summary paths to POSIX forward slashes (`/`).
- Uses `os.scandir` + `(mtime_ns, size)` comparison so secondary incremental refreshes
  on 500+ file repositories complete well under 1 second with zero reads for unchanged files.
- Honors workspace `.gitignore` rules alongside built-in ignored directories, binary
  extensions, symlink guards, and sensitive file exclusions.
- Extracts lightweight symbols, API routes, and DB tables/models across Python,
  TypeScript/JavaScript, Go, Java/Kotlin, and SQL/Prisma/Proto/GraphQL.
- Produces a bounded Index Summary (~2k-4k tokens) for Fast Pass prompts and
  weighted domain hotword candidates for ASR/LLM homophone disambiguation.
"""
from __future__ import annotations

import json
import os
import re
import time
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from backend.workspace_tools import (
    IGNORE_DIRS,
    _CODE_EXTS,
    _GENERIC_HEADING_TERMS,
    _GENERIC_TOP_DIRS,
    _classify_key_file,
    _is_ignored_name,
    _is_likely_binary,
    _is_sensitive_file,
    scan_workspace_hotword_candidates,
)

INDEX_SCHEMA_VERSION = 1
INDEX_FILENAME = "repo_index.json"
MAX_INDEX_FILES = 6000
MAX_INDEX_PARSE_BYTES = 256 * 1024
MAX_SYMBOLS_PER_FILE = 40
MAX_ROUTES_PER_FILE = 30
MAX_TABLES_PER_FILE = 20
DEFAULT_SUMMARY_MAX_CHARS = 8400
DEFAULT_HOTWORDS_LIMIT = 40

_EXT_TO_LANG: Dict[str, str] = {
    ".py": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".go": "go",
    ".java": "java",
    ".kt": "kotlin",
    ".sql": "sql",
    ".prisma": "prisma",
    ".proto": "proto",
    ".graphql": "graphql",
    ".gql": "graphql",
}

_EXTRA_CONFIG_NAMES = {
    "package.json",
    "pyproject.toml",
    "requirements.txt",
    "go.mod",
    "cargo.toml",
    "pom.xml",
    "build.gradle",
    "build.gradle.kts",
    "dockerfile",
    "docker-compose.yml",
    "docker-compose.yaml",
    "tsconfig.json",
    "vite.config.ts",
    "vite.config.js",
    "next.config.js",
    "next.config.mjs",
    "next.config.ts",
}

# Generic programming / architectural terms filtered out of auto-extracted hotwords
_HOTWORD_STOPWORDS = (
    set(_GENERIC_TOP_DIRS)
    | set(_GENERIC_HEADING_TERMS)
    | {
        "get", "set", "put", "post", "patch", "delete", "head", "options", "use", "run",
        "init", "main", "start", "stop", "open", "close", "read", "write", "load", "save",
        "create", "update", "remove", "clear", "reset", "check", "parse", "format", "render",
        "build", "handle", "process", "fetch", "send", "emit", "on", "off", "all", "new",
        "id", "ids", "key", "keys", "val", "value", "values", "name", "names", "title", "text",
        "msg", "message", "err", "error", "errors", "ok", "true", "false", "null", "none",
        "self", "this", "cls", "ctx", "req", "res", "resp", "reqbody", "body", "query", "param",
        "params", "args", "kwargs", "opts", "options", "cfg", "conf", "meta", "info", "status",
        "state", "store", "cache", "lock", "task", "job", "worker", "loop", "event", "events",
        "v1", "v2", "v3", "api", "apis", "rest", "rpc", "ws", "http", "https", "ping", "health",
        "healthz", "ready", "readyz", "metrics", "version", "static", "public", "private",
        "internal", "external", "default", "defaults", "custom", "global", "local", "index",
        "item", "items", "entry", "entries", "row", "rows", "col", "cols", "node", "nodes",
        "file", "files", "path", "paths", "dir", "dirs", "root", "home", "page", "pages",
        "list", "map", "dict", "set", "array", "string", "number", "bool", "boolean", "object",
        "any", "void", "unknown", "never", "type", "types", "interface", "class", "struct",
        "enum", "func", "function", "method", "module", "package", "export", "import", "from",
        "model", "models", "schema", "schemas", "entity", "entities", "table", "tables",
        "route", "routes", "router", "handler", "handlers", "controller", "controllers",
        "service", "services", "manager", "managers", "client", "clients", "server", "servers",
        "provider", "providers", "factory", "builder", "adapter", "wrapper", "proxy", "helper",
        "helpers", "util", "utils", "common", "shared", "core", "base", "abstract", "impl",
        "dto", "vo", "bo", "po", "dao", "repo", "repository", "view", "views", "component",
        "components", "widget", "widgets", "modal", "modals", "drawer", "panel", "button",
        "input", "form", "card", "badge", "chip", "icon", "toast", "props", "hooks", "context",
        "test", "tests", "mock", "mocks", "stub", "stubs", "fixture", "fixtures", "spec",
        "result", "results", "response", "responses", "request", "requests", "payload",
        "output", "header", "headers", "footer", "sidebar", "topbar", "navbar", "layout",
        "theme", "style", "styles", "color", "colors", "size", "width", "height", "count",
        "total", "limit", "offset", "cursor", "token", "tokens", "code", "detail", "details",
        "summary", "reason", "action", "actions", "source", "target", "start", "end", "line",
        "lines", "time", "date", "timestamp", "created", "updated", "deleted", "enabled",
        "disabled", "active", "inactive", "pending", "done", "failed", "success",
    }
)

# ── Language Regex Extractors ───────────────────────────────────────────────

# Python
_PY_CLASS_RE = re.compile(r"^([ \t]*)class\s+([A-Za-z_][A-Za-z0-9_]*)\s*(?:\(([^)]*)\))?\s*:")
_PY_DEF_RE = re.compile(r"^([ \t]*)(?:async\s+)?def\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_PY_ROUTE_RE = re.compile(
    r"^\s*@[A-Za-z_][A-Za-z0-9_.]*\.(get|post|put|patch|delete|websocket|route|api_route)\s*\(\s*['\"]([^'\"]+)['\"]",
    re.IGNORECASE,
)
_PY_TABLENAME_RE = re.compile(r"""^\s*__tablename__\s*=\s*['"]([A-Za-z_][A-Za-z0-9_.-]*)['"]""")
_PY_MODEL_BASES = {"Base", "Model", "BaseModel", "SQLModel", "DeclarativeBase", "Document"}

# TypeScript / JavaScript
_TS_DECL_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?(?:declare\s+)?(?:abstract\s+)?"
    r"(?:async\s+)?(class|interface|type|enum|function)\s+([A-Za-z_$][A-Za-z0-9_$]*)"
)
_TS_EXPORT_CONST_RE = re.compile(
    r"^\s*export\s+(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\(|function|class|\{)"
)
_TS_ROUTE_RE = re.compile(
    r"""\b(?:app|router|fastify|server|api)\.(get|post|put|patch|delete|all)\s*\(\s*['"`]([^'"`]+)['"`]""",
    re.IGNORECASE,
)
_TS_DECORATOR_ROUTE_RE = re.compile(
    r"""^\s*@(Get|Post|Put|Patch|Delete|All|Controller)\s*\(\s*(?:['"`]([^'"`]*)['"`])?\s*\)""",
)
_TS_TABLE_RE = re.compile(
    r"""(?:@Entity|pgTable|mysqlTable|sqliteTable|defineModel|model)\s*\(\s*['"`]([A-Za-z_][A-Za-z0-9_.-]*)['"`]"""
)

# Go
_GO_TYPE_RE = re.compile(r"^\s*type\s+([A-Za-z_][A-Za-z0-9_]*)\s+(struct|interface)\b")
_GO_FUNC_RE = re.compile(r"^\s*func\s+(?:\([^)]+\)\s*)?([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_GO_ROUTE_RE = re.compile(
    r"""\.(GET|POST|PUT|PATCH|DELETE|HandleFunc|Handle)\s*\(\s*"([^"]+)" """.strip()
)
_GO_TABLENAME_RE = re.compile(r'TableName\s*\(\s*\)\s*string\s*\{[^}]*return\s+"([^"]+)"')

# Java / Kotlin
_JVM_TYPE_RE = re.compile(
    r"^\s*(?:public|private|protected|internal|open|sealed|abstract|final|data|\s)*"
    r"(class|interface|enum|record)\s+([A-Za-z_][A-Za-z0-9_]*)"
)
_JVM_ROUTE_RE = re.compile(
    r"""^\s*@(GetMapping|PostMapping|PutMapping|PatchMapping|DeleteMapping|RequestMapping)\s*\(([^)]*)\)"""
)
_JVM_TABLE_RE = re.compile(r'@Table\s*\([^)]*name\s*=\s*"([^"]+)"')

# SQL / Prisma / Proto / GraphQL
_SQL_CREATE_TABLE_RE = re.compile(
    r"""CREATE\s+(?:TEMP(?:ORARY)?\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:[`"\[]?[A-Za-z_][A-Za-z0-9_]*[`"\]]?\.)?[`"\[]?([A-Za-z_][A-Za-z0-9_-]*)[`"\]]?""",
    re.IGNORECASE,
)
_PRISMA_MODEL_RE = re.compile(r"^\s*(model|enum|type)\s+([A-Za-z_][A-Za-z0-9_]*)\s*\{")
_PROTO_DECL_RE = re.compile(r"^\s*(message|service|enum)\s+([A-Za-z_][A-Za-z0-9_]*)\b")
_GQL_DECL_RE = re.compile(r"^\s*(type|input|interface|enum|union)\s+([A-Za-z_][A-Za-z0-9_]*)\b")


# ── Lightweight Pure-Python `.gitignore` Matcher ────────────────────────────

def _glob_to_regex(pattern: str) -> str:
    """Translates a gitignore glob pattern into a regex body."""
    out: List[str] = []
    i = 0
    n = len(pattern)
    while i < n:
        c = pattern[i]
        if c == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                # Collapse `**/` to match zero or more directories
                if i + 2 < n and pattern[i + 2] == "/":
                    out.append("(?:.*/)?")
                    i += 3
                else:
                    out.append(".*")
                    i += 2
            else:
                out.append("[^/]*")
                i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        elif c == "[":
            j = i + 1
            if j < n and pattern[j] in ("!", "^"):
                j += 1
            if j < n and pattern[j] == "]":
                j += 1
            while j < n and pattern[j] != "]":
                j += 1
            if j < n:
                cls = pattern[i + 1 : j].replace("\\", "\\\\")
                if cls.startswith("!"):
                    cls = "^" + cls[1:]
                out.append(f"[{cls}]")
                i = j + 1
            else:
                out.append(r"\[")
                i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return "".join(out)


class _GitIgnoreRule:
    __slots__ = ("negated", "dir_only", "basename_only", "regex")

    def __init__(self, raw: str) -> None:
        pat = raw.strip()
        self.negated = False
        if pat.startswith("!"):
            self.negated = True
            pat = pat[1:]
        self.dir_only = pat.endswith("/")
        if self.dir_only:
            pat = pat.rstrip("/")
        anchored = pat.startswith("/")
        if anchored:
            pat = pat.lstrip("/")
        # In gitignore semantics, a slash inside the pattern anchors it to the rule root
        self.basename_only = (not anchored) and ("/" not in pat)
        body = _glob_to_regex(pat)
        if self.basename_only:
            self.regex = re.compile(rf"^{body}$")
        else:
            self.regex = re.compile(rf"^{body}(?:/.*)?$")

    def matches(self, rel_posix: str, name: str, is_dir: bool) -> bool:
        if self.dir_only and not is_dir:
            return False
        if self.basename_only:
            return bool(self.regex.match(name))
        return bool(self.regex.match(rel_posix))


class _GitIgnoreMatcher:
    def __init__(self, rules: Sequence[_GitIgnoreRule]) -> None:
        self._rules = list(rules)

    @classmethod
    def from_workspace(cls, root: Path) -> "_GitIgnoreMatcher":
        gi = root / ".gitignore"
        rules: List[_GitIgnoreRule] = []
        if gi.is_file() and not gi.is_symlink():
            try:
                text = gi.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                text = ""
            for raw_line in text.splitlines():
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith("\\#") or line.startswith("\\!"):
                    line = line[1:]
                try:
                    rules.append(_GitIgnoreRule(line))
                except re.error:
                    continue
        return cls(rules)

    def is_ignored(self, rel_posix: str, name: str, is_dir: bool) -> bool:
        ignored = False
        for rule in self._rules:
            if rule.matches(rel_posix, name, is_dir):
                ignored = not rule.negated
        return ignored


# ── Multi-Language Symbol Extraction ────────────────────────────────────────

def _estimate_python_end_line(lines: List[str], start_idx: int, base_indent: int) -> int:
    end_idx = start_idx
    limit = min(len(lines), start_idx + 220)
    for idx in range(start_idx + 1, limit):
        raw = lines[idx]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip(" \t"))
        if indent <= base_indent:
            break
        end_idx = idx
    return end_idx + 1


def _estimate_brace_end_line(lines: List[str], start_idx: int) -> int:
    depth = 0
    seen_open = False
    limit = min(len(lines), start_idx + 220)
    for idx in range(start_idx, limit):
        ln = lines[idx]
        opens = ln.count("{")
        closes = ln.count("}")
        if opens > 0:
            seen_open = True
        depth += opens - closes
        if seen_open and depth <= 0:
            return idx + 1
    return start_idx + 1


def _extract_symbols_python(lines: List[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    symbols: List[Dict[str, Any]] = []
    routes: List[Dict[str, Any]] = []
    tables: List[str] = []
    pending_routes: List[Tuple[str, str, int]] = []
    current_class: Optional[str] = None
    current_class_indent = -1

    for i, line in enumerate(lines):
        lineno = i + 1
        m_rt = _PY_ROUTE_RE.match(line)
        if m_rt:
            method = m_rt.group(1).upper()
            if method == "ROUTE" or method == "API_ROUTE":
                method = "ANY"
            pending_routes.append((method, m_rt.group(2), lineno))
            continue

        m_tbl = _PY_TABLENAME_RE.match(line)
        if m_tbl and len(tables) < MAX_TABLES_PER_FILE:
            tname = m_tbl.group(1).strip()
            if tname and tname not in tables:
                tables.append(tname)
            continue

        m_cls = _PY_CLASS_RE.match(line)
        if m_cls:
            indent = len(m_cls.group(1))
            cname = m_cls.group(2)
            bases = m_cls.group(3) or ""
            base_tokens = {b.strip().split(".")[-1] for b in bases.split(",") if b.strip()}
            kind = "model" if (base_tokens & _PY_MODEL_BASES) else "class"
            current_class = cname
            current_class_indent = indent
            if len(symbols) < MAX_SYMBOLS_PER_FILE:
                symbols.append({
                    "name": cname,
                    "kind": kind,
                    "line_start": lineno,
                    "line_end": _estimate_python_end_line(lines, i, indent),
                })
            pending_routes.clear()
            continue

        m_def = _PY_DEF_RE.match(line)
        if m_def:
            indent = len(m_def.group(1))
            fname = m_def.group(2)
            if indent <= current_class_indent:
                current_class = None
                current_class_indent = -1
            if pending_routes:
                for method, rpath, rline in pending_routes:
                    if len(routes) < MAX_ROUTES_PER_FILE:
                        routes.append({
                            "method": method,
                            "path": rpath,
                            "handler": f"{current_class}.{fname}" if current_class else fname,
                            "line": rline,
                        })
                pending_routes.clear()
            # Keep top-level & public methods (skip dunder noise except __init__ rarely useful)
            if not (fname.startswith("__") and fname.endswith("__")) and len(symbols) < MAX_SYMBOLS_PER_FILE:
                full_name = f"{current_class}.{fname}" if (current_class and indent > current_class_indent) else fname
                if indent == 0 or not fname.startswith("_"):
                    symbols.append({
                        "name": full_name,
                        "kind": "method" if (current_class and indent > current_class_indent) else "function",
                        "line_start": lineno,
                        "line_end": _estimate_python_end_line(lines, i, indent),
                    })
            continue

        stripped = line.strip()
        if stripped and not stripped.startswith("@") and not stripped.startswith("#"):
            if pending_routes:
                for method, rpath, rline in pending_routes:
                    if len(routes) < MAX_ROUTES_PER_FILE:
                        routes.append({"method": method, "path": rpath, "handler": "", "line": rline})
                pending_routes.clear()

    return symbols, routes, tables


def _extract_symbols_ts_js(lines: List[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    symbols: List[Dict[str, Any]] = []
    routes: List[Dict[str, Any]] = []
    tables: List[str] = []
    controller_prefix = ""

    for i, line in enumerate(lines):
        lineno = i + 1
        m_dec = _TS_DECORATOR_ROUTE_RE.match(line)
        if m_dec:
            dec_kind = m_dec.group(1)
            rpath = (m_dec.group(2) or "").strip()
            if dec_kind == "Controller":
                controller_prefix = "/" + rpath.strip("/") if rpath else ""
            elif len(routes) < MAX_ROUTES_PER_FILE:
                joined = (controller_prefix.rstrip("/") + "/" + rpath.lstrip("/")) if rpath else (controller_prefix or "/")
                routes.append({"method": dec_kind.upper(), "path": joined, "handler": "", "line": lineno})

        for m_rt in _TS_ROUTE_RE.finditer(line):
            if len(routes) < MAX_ROUTES_PER_FILE:
                routes.append({
                    "method": m_rt.group(1).upper(),
                    "path": m_rt.group(2),
                    "handler": "",
                    "line": lineno,
                })

        for m_tbl in _TS_TABLE_RE.finditer(line):
            tname = m_tbl.group(1).strip()
            if tname and tname not in tables and len(tables) < MAX_TABLES_PER_FILE:
                tables.append(tname)

        m_decl = _TS_DECL_RE.match(line)
        if m_decl and len(symbols) < MAX_SYMBOLS_PER_FILE:
            kind = m_decl.group(1)
            name = m_decl.group(2)
            end_ln = _estimate_brace_end_line(lines, i) if "{" in line else lineno
            symbols.append({"name": name, "kind": kind, "line_start": lineno, "line_end": end_ln})
            continue

        m_ec = _TS_EXPORT_CONST_RE.match(line)
        if m_ec and len(symbols) < MAX_SYMBOLS_PER_FILE:
            name = m_ec.group(1)
            end_ln = _estimate_brace_end_line(lines, i) if "{" in line else lineno
            symbols.append({"name": name, "kind": "export", "line_start": lineno, "line_end": end_ln})

    return symbols, routes, tables


def _extract_symbols_go(lines: List[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    symbols: List[Dict[str, Any]] = []
    routes: List[Dict[str, Any]] = []
    tables: List[str] = []
    full_text = "\n".join(lines)
    for m_tbl in _GO_TABLENAME_RE.finditer(full_text):
        tname = m_tbl.group(1).strip()
        if tname and tname not in tables and len(tables) < MAX_TABLES_PER_FILE:
            tables.append(tname)

    for i, line in enumerate(lines):
        lineno = i + 1
        m_ty = _GO_TYPE_RE.match(line)
        if m_ty and len(symbols) < MAX_SYMBOLS_PER_FILE:
            symbols.append({
                "name": m_ty.group(1),
                "kind": m_ty.group(2),
                "line_start": lineno,
                "line_end": _estimate_brace_end_line(lines, i),
            })
            continue
        m_fn = _GO_FUNC_RE.match(line)
        if m_fn and len(symbols) < MAX_SYMBOLS_PER_FILE:
            symbols.append({
                "name": m_fn.group(1),
                "kind": "function",
                "line_start": lineno,
                "line_end": _estimate_brace_end_line(lines, i),
            })
        for m_rt in _GO_ROUTE_RE.finditer(line):
            if len(routes) < MAX_ROUTES_PER_FILE:
                method = m_rt.group(1).upper()
                if method.startswith("HANDLE"):
                    method = "ANY"
                routes.append({"method": method, "path": m_rt.group(2), "handler": "", "line": lineno})

    return symbols, routes, tables


def _extract_symbols_jvm(lines: List[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    symbols: List[Dict[str, Any]] = []
    routes: List[Dict[str, Any]] = []
    tables: List[str] = []
    base_prefix = ""

    for i, line in enumerate(lines):
        lineno = i + 1
        m_tbl = _JVM_TABLE_RE.search(line)
        if m_tbl:
            tname = m_tbl.group(1).strip()
            if tname and tname not in tables and len(tables) < MAX_TABLES_PER_FILE:
                tables.append(tname)
        m_rt = _JVM_ROUTE_RE.match(line)
        if m_rt:
            ann = m_rt.group(1)
            arg_str = m_rt.group(2) or ""
            pm = re.search(r'"([^"]+)"', arg_str)
            rpath = pm.group(1) if pm else ""
            if ann == "RequestMapping" and not symbols:
                base_prefix = rpath
            elif len(routes) < MAX_ROUTES_PER_FILE:
                method = ann.replace("Mapping", "").upper()
                if method == "REQUEST":
                    method = "ANY"
                joined = (base_prefix.rstrip("/") + "/" + rpath.lstrip("/")) if (base_prefix and rpath) else (rpath or base_prefix or "/")
                routes.append({"method": method, "path": joined, "handler": "", "line": lineno})
        m_ty = _JVM_TYPE_RE.match(line)
        if m_ty and len(symbols) < MAX_SYMBOLS_PER_FILE:
            symbols.append({
                "name": m_ty.group(2),
                "kind": m_ty.group(1),
                "line_start": lineno,
                "line_end": _estimate_brace_end_line(lines, i),
            })

    return symbols, routes, tables


def _extract_symbols_schema(lang: str, lines: List[str]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    symbols: List[Dict[str, Any]] = []
    tables: List[str] = []
    if lang == "sql":
        for i, line in enumerate(lines):
            for m in _SQL_CREATE_TABLE_RE.finditer(line):
                tname = m.group(1).strip()
                if tname and tname not in tables and len(tables) < MAX_TABLES_PER_FILE:
                    tables.append(tname)
                if len(symbols) < MAX_SYMBOLS_PER_FILE:
                    symbols.append({"name": tname, "kind": "table", "line_start": i + 1, "line_end": i + 1})
    elif lang == "prisma":
        for i, line in enumerate(lines):
            m = _PRISMA_MODEL_RE.match(line)
            if m:
                kind, name = m.group(1), m.group(2)
                if kind == "model" and name not in tables and len(tables) < MAX_TABLES_PER_FILE:
                    tables.append(name)
                if len(symbols) < MAX_SYMBOLS_PER_FILE:
                    symbols.append({
                        "name": name,
                        "kind": kind,
                        "line_start": i + 1,
                        "line_end": _estimate_brace_end_line(lines, i),
                    })
    elif lang == "proto":
        for i, line in enumerate(lines):
            m = _PROTO_DECL_RE.match(line)
            if m and len(symbols) < MAX_SYMBOLS_PER_FILE:
                symbols.append({
                    "name": m.group(2),
                    "kind": m.group(1),
                    "line_start": i + 1,
                    "line_end": _estimate_brace_end_line(lines, i),
                })
    elif lang == "graphql":
        for i, line in enumerate(lines):
            m = _GQL_DECL_RE.match(line)
            if m and len(symbols) < MAX_SYMBOLS_PER_FILE:
                symbols.append({
                    "name": m.group(2),
                    "kind": m.group(1),
                    "line_start": i + 1,
                    "line_end": _estimate_brace_end_line(lines, i),
                })
    return symbols, [], tables


def extract_file_symbols(fpath: Path, lang: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
    """Reads a single text source file (bounded) and extracts symbols, routes, and DB tables."""
    if not lang:
        return [], [], []
    try:
        raw = fpath.read_bytes()
    except OSError:
        return [], [], []
    if not raw or b"\x00" in raw[:2048]:
        return [], [], []
    if len(raw) > MAX_INDEX_PARSE_BYTES:
        raw = raw[:MAX_INDEX_PARSE_BYTES]
    lines = raw.decode("utf-8", errors="ignore").splitlines()
    if lang == "python":
        return _extract_symbols_python(lines)
    if lang in ("typescript", "javascript"):
        return _extract_symbols_ts_js(lines)
    if lang == "go":
        return _extract_symbols_go(lines)
    if lang in ("java", "kotlin"):
        return _extract_symbols_jvm(lines)
    if lang in ("sql", "prisma", "proto", "graphql"):
        return _extract_symbols_schema(lang, lines)
    return [], [], []


# ── Deep Hotword Extraction & Compact Index Summary ─────────────────────────

def _clean_hotword_token(raw: str) -> str:
    term = (raw or "").strip().strip("`\"'“”‘’()（）[]【】:：,，。！？!?.·—-/")
    term = re.sub(r"\s+", " ", term)
    if len(term) < 2 or len(term) > 40:
        return ""
    if re.fullmatch(r"[\d.vV_-]+", term):
        return ""
    if term.lower() in _HOTWORD_STOPWORDS:
        return ""
    # Skip private leading-underscore helpers unless meaningful double-segment name
    if term.startswith("_"):
        return ""
    return term


def extract_deep_hotwords(
    workspace: Path,
    files_map: Dict[str, Dict[str, Any]],
    limit: int = DEFAULT_HOTWORDS_LIMIT,
) -> List[str]:
    """Extracts ranked domain-specific hotwords from indexed tables, models, routes, and README."""
    scores: Counter[str] = Counter()
    canonical_case: Dict[str, str] = {}

    def _bump(raw_term: str, weight: float) -> None:
        cleaned = _clean_hotword_token(raw_term)
        if not cleaned:
            return
        low = cleaned.lower()
        # Prefer richer casing (e.g. PascalCase / snake_case with uppercase) when seen multiple times
        prev = canonical_case.get(low)
        if prev is None or (sum(c.isupper() for c in cleaned) > sum(c.isupper() for c in prev)):
            canonical_case[low] = cleaned
        scores[low] += weight

    # 1. Existing README & top-level domain folder candidates
    for cand in scan_workspace_hotword_candidates(workspace, limit=24):
        _bump(cand, 2.4)

    # 2. Symbols, DB tables, models, and API route resource segments from indexed code
    for rel_posix, entry in files_map.items():
        # Top-level non-generic folder & file stem hints
        parts = rel_posix.split("/")
        if len(parts) >= 2:
            _bump(parts[0], 0.6)

        for tbl in entry.get("db_tables") or []:
            _bump(str(tbl), 4.5)

        for sym in entry.get("symbols") or []:
            sname = str(sym.get("name") or "")
            if "." in sname:
                sname = sname.split(".")[0]
            kind = str(sym.get("kind") or "")
            if kind in ("model", "table"):
                _bump(sname, 3.8)
            elif kind in ("class", "interface", "struct", "service", "record"):
                _bump(sname, 3.0)
            elif kind in ("enum", "type", "message"):
                _bump(sname, 2.0)
            elif kind in ("function", "export"):
                # Only boost distinctive multi-word / longer function names
                if len(sname) >= 6:
                    _bump(sname, 1.1)

        for rt in entry.get("api_routes") or []:
            rpath = str(rt.get("path") or "")
            for seg in rpath.split("/"):
                seg = seg.strip()
                if not seg or seg.startswith(("{", ":", "<", "*")):
                    continue
                _bump(seg, 2.2)

    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    out: List[str] = []
    for low, _ in ranked:
        term = canonical_case.get(low, low)
        if term:
            out.append(term)
        if len(out) >= limit:
            break
    return out


def render_index_summary(
    files_map: Dict[str, Dict[str, Any]],
    *,
    max_chars: int = DEFAULT_SUMMARY_MAX_CHARS,
) -> str:
    """Renders a compact ~2k-4k token Index Summary prioritizing tables, routes, key symbols, and tree."""
    if not files_map:
        return "工作区索引摘要：(暂无可索引源码文件)"

    sorted_paths = sorted(files_map.keys())
    table_lines: List[str] = []
    route_lines: List[str] = []
    key_sym_lines: List[str] = []
    tree_entries: List[str] = []

    seen_tables: set[str] = set()
    seen_routes: set[str] = set()
    seen_dirs: set[str] = set()

    # Priority ordering for symbol summary: models/routes/entry first
    cat_rank = {"models": 0, "routes": 1, "entry": 2, "config": 3, "": 4}
    sym_candidates: List[Tuple[int, str, Dict[str, Any]]] = []

    for rel in sorted_paths:
        entry = files_map[rel]
        cat = str(entry.get("category") or "")

        # Collect DB tables & models
        for tbl in entry.get("db_tables") or []:
            key = f"{tbl}@{rel}"
            if key not in seen_tables and len(table_lines) < 32:
                seen_tables.add(key)
                table_lines.append(f"- `{tbl}` -> `{rel}`")

        # Collect API routes
        for rt in entry.get("api_routes") or []:
            method = str(rt.get("method") or "ANY")
            rpath = str(rt.get("path") or "")
            rline = int(rt.get("line") or 1)
            rkey = f"{method} {rpath}@{rel}:{rline}"
            if rpath and rkey not in seen_routes and len(route_lines) < 42:
                seen_routes.add(rkey)
                handler = f" ({rt['handler']})" if rt.get("handler") else ""
                route_lines.append(f"- `{method} {rpath}` -> `{rel}:{rline}`{handler}")

        syms = entry.get("symbols") or []
        if syms:
            sym_candidates.append((cat_rank.get(cat, 4), rel, entry))

        # Compact depth <= 3 directory/file tree
        parts = rel.split("/")
        if len(parts) <= 3 and len(tree_entries) < 95:
            if len(parts) >= 2:
                d = "/".join(parts[:-1]) + "/"
                if d not in seen_dirs and len(tree_entries) < 95:
                    seen_dirs.add(d)
                    tree_entries.append(d)
            tree_entries.append(rel)
        elif len(parts) > 3:
            d3 = "/".join(parts[:3]) + "/"
            if d3 not in seen_dirs and len(tree_entries) < 95:
                seen_dirs.add(d3)
                tree_entries.append(d3 + "...")

    sym_candidates.sort(key=lambda t: (t[0], t[1]))
    for _, rel, entry in sym_candidates:
        if len(key_sym_lines) >= 48:
            break
        syms = entry.get("symbols") or []
        # Prefer classes/models/interfaces/top-level functions
        picked: List[str] = []
        for s in syms:
            nm = str(s.get("name") or "")
            ln = int(s.get("line_start") or 1)
            if not nm:
                continue
            picked.append(f"{nm}:{ln}")
            if len(picked) >= 6:
                break
        if picked:
            key_sym_lines.append(f"- `{rel}`: " + ", ".join(picked))

    sections: List[str] = []
    if table_lines:
        sections.append("### 数据表与核心模型\n" + "\n".join(table_lines))
    if route_lines:
        sections.append("### API 路由入口\n" + "\n".join(route_lines))
    if key_sym_lines:
        sections.append("### 关键文件与符号行号\n" + "\n".join(key_sym_lines))
    if tree_entries:
        sections.append("### 目录结构摘要（depth≤3）\n```\n" + "\n".join(tree_entries) + "\n```")

    text = "\n\n".join(sections)
    if len(text) > max_chars:
        head = text[: max(400, max_chars - 40)].rstrip()
        if head.count("```") % 2 == 1:
            head += "\n```"
        text = head + "\n... (索引摘要已按 Token 预算裁剪)"
    return text


# ── Persistent Incremental Indexer ──────────────────────────────────────────

def _atomic_write_index(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def _should_index_file(name: str, ext: str, depth: int) -> Tuple[bool, str]:
    """Returns `(should_index, lang)` for a candidate file."""
    lang = _EXT_TO_LANG.get(ext, "")
    if lang:
        return True, lang
    if ext in _CODE_EXTS:
        return True, ""
    if depth <= 2 and name.lower() in _EXTRA_CONFIG_NAMES:
        return True, ""
    return False, ""


class RepoIndexer:
    """Manages persistent incremental symbol indexing for a single workspace."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace).expanduser().resolve()
        self.index_path = self.workspace / ".meeting-copilot" / INDEX_FILENAME

    def _load_existing(self) -> Optional[Dict[str, Any]]:
        if not self.index_path.is_file():
            return None
        try:
            data = json.loads(self.index_path.read_text(encoding="utf-8"))
        except Exception:
            return None
        if not isinstance(data, dict):
            return None
        if int(data.get("schema_version") or 0) != INDEX_SCHEMA_VERSION:
            return None
        if not isinstance(data.get("files"), dict):
            return None
        return data

    def _normalize_loaded_files(self, raw_files: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
        normalized: Dict[str, Dict[str, Any]] = {}
        for k, v in raw_files.items():
            if not isinstance(v, dict):
                continue
            posix_key = str(k).replace("\\", "/").lstrip("./")
            if posix_key:
                normalized[posix_key] = v
        return normalized

    def sync(self, *, force_rebuild: bool = False) -> Dict[str, Any]:
        """Incrementally updates (or rebuilds) `.meeting-copilot/repo_index.json`."""
        t0 = time.monotonic()
        if not self.workspace.is_dir():
            return {
                "schema_version": INDEX_SCHEMA_VERSION,
                "workspace": str(self.workspace),
                "ready": False,
                "updated_at": "",
                "elapsed_ms": 0,
                "truncated": False,
                "stats": {
                    "file_count": 0,
                    "symbol_count": 0,
                    "route_count": 0,
                    "table_count": 0,
                    "added": 0,
                    "updated": 0,
                    "removed": 0,
                },
                "files": {},
                "hotwords_auto": [],
                "summary_text": "",
            }

        prev = None if force_rebuild else self._load_existing()
        prev_files: Dict[str, Dict[str, Any]] = (
            self._normalize_loaded_files(prev.get("files") or {}) if prev else {}
        )
        gitignore = _GitIgnoreMatcher.from_workspace(self.workspace)

        next_files: Dict[str, Dict[str, Any]] = {}
        added = 0
        updated = 0
        truncated = False
        file_count = 0

        # Iterative `os.scandir` walk avoids repeated Path/stat syscalls on Windows
        stack: List[Tuple[str, str, int]] = [(str(self.workspace), "", 1)]
        while stack:
            cur_abs, cur_rel, depth = stack.pop()
            try:
                it = os.scandir(cur_abs)
            except OSError:
                continue
            dirs_to_push: List[Tuple[str, str, int]] = []
            with it:
                for entry in it:
                    name = entry.name
                    rel_posix = f"{cur_rel}/{name}" if cur_rel else name
                    try:
                        if entry.is_symlink():
                            continue
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        continue

                    if is_dir:
                        if _is_ignored_name(name) or name in IGNORE_DIRS:
                            continue
                        if gitignore.is_ignored(rel_posix, name, is_dir=True):
                            continue
                        dirs_to_push.append((entry.path, rel_posix, depth + 1))
                        continue

                    if name in (".DS_Store", "Thumbs.db", "desktop.ini"):
                        continue
                    ext = os.path.splitext(name)[1].lower()
                    should_idx, lang = _should_index_file(name, ext, depth)
                    if not should_idx:
                        continue
                    fpath = Path(entry.path)
                    if _is_likely_binary(fpath) or _is_sensitive_file(fpath):
                        continue
                    if gitignore.is_ignored(rel_posix, name, is_dir=False):
                        continue

                    file_count += 1
                    if file_count > MAX_INDEX_FILES:
                        truncated = True
                        break

                    try:
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue

                    cached = prev_files.get(rel_posix)
                    if (
                        cached is not None
                        and int(cached.get("mtime_ns", -1)) == int(st.st_mtime_ns)
                        and int(cached.get("size", -1)) == int(st.st_size)
                    ):
                        next_files[rel_posix] = cached
                        continue

                    symbols, routes, tables = extract_file_symbols(fpath, lang)
                    cat = _classify_key_file(rel_posix, depth) or ""
                    next_files[rel_posix] = {
                        "mtime_ns": int(st.st_mtime_ns),
                        "size": int(st.st_size),
                        "lang": lang,
                        "category": cat,
                        "symbols": symbols,
                        "api_routes": routes,
                        "db_tables": tables,
                    }
                    if cached is None:
                        added += 1
                    else:
                        updated += 1

            if truncated:
                break
            # Reverse-sort so stack pops lexicographically
            dirs_to_push.sort(key=lambda t: t[1].lower(), reverse=True)
            stack.extend(dirs_to_push)

        removed = len(set(prev_files.keys()) - set(next_files.keys()))
        changed = force_rebuild or (prev is None) or (added > 0) or (updated > 0) or (removed > 0)

        if changed or not prev or not isinstance(prev.get("summary_text"), str):
            hotwords_auto = extract_deep_hotwords(self.workspace, next_files)
            summary_text = render_index_summary(next_files)
        else:
            hotwords_auto = list(prev.get("hotwords_auto") or [])
            summary_text = str(prev.get("summary_text") or "")

        symbol_count = sum(len(v.get("symbols") or []) for v in next_files.values())
        route_count = sum(len(v.get("api_routes") or []) for v in next_files.values())
        table_count = sum(len(v.get("db_tables") or []) for v in next_files.values())
        key_file_count = sum(1 for v in next_files.values() if v.get("category"))
        elapsed_ms = int(round((time.monotonic() - t0) * 1000))
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        payload: Dict[str, Any] = {
            "schema_version": INDEX_SCHEMA_VERSION,
            "workspace": str(self.workspace),
            "ready": True,
            "updated_at": now_str if changed else str((prev or {}).get("updated_at") or now_str),
            "last_checked_at": now_str,
            "elapsed_ms": elapsed_ms,
            "truncated": truncated,
            "stats": {
                "file_count": len(next_files),
                "key_file_count": key_file_count,
                "symbol_count": symbol_count,
                "route_count": route_count,
                "table_count": table_count,
                "added": added,
                "updated": updated,
                "removed": removed,
                "incremental_hit": not changed,
            },
            "files": next_files,
            "hotwords_auto": hotwords_auto,
            "summary_text": summary_text,
        }

        if changed or not self.index_path.is_file():
            try:
                _atomic_write_index(self.index_path, payload)
            except OSError:
                pass

        return payload

    def get_cached_status(self) -> Optional[Dict[str, Any]]:
        """Reads cached index metadata without rescanning disk."""
        data = self._load_existing()
        if not data:
            return None
        return build_index_status_view(data)


def build_index_status_view(index_data: Dict[str, Any]) -> Dict[str, Any]:
    """Produces a lightweight status dict suitable for UI display and legacy repo_map compatibility."""
    stats = index_data.get("stats") or {}
    summary_text = str(index_data.get("summary_text") or "")
    hotwords_auto = list(index_data.get("hotwords_auto") or [])
    file_count = int(stats.get("file_count") or len(index_data.get("files") or {}))
    key_file_count = int(stats.get("key_file_count") or 0)
    symbol_count = int(stats.get("symbol_count") or 0)
    route_count = int(stats.get("route_count") or 0)
    table_count = int(stats.get("table_count") or 0)
    return {
        "workspace": str(index_data.get("workspace") or ""),
        "ready": bool(index_data.get("ready", False)),
        "schema_version": int(index_data.get("schema_version") or INDEX_SCHEMA_VERSION),
        "updated_at": str(index_data.get("updated_at") or ""),
        "generated_at": str(index_data.get("updated_at") or ""),
        "last_checked_at": str(index_data.get("last_checked_at") or index_data.get("updated_at") or ""),
        "elapsed_ms": int(index_data.get("elapsed_ms") or 0),
        "truncated": bool(index_data.get("truncated", False)),
        "chars": len(summary_text),
        "file_count": file_count,
        "tree_count": file_count,
        "key_file_count": key_file_count,
        "symbol_count": symbol_count,
        "route_count": route_count,
        "table_count": table_count,
        "hotwords_auto_count": len(hotwords_auto),
        "hotwords_auto": hotwords_auto[:24],
        "stats": stats,
    }
