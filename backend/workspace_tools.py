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
MAX_READ_LINES = 250

ANALYSIS_JSON_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["summary", "open_questions", "code_conflicts", "confirmed_requirements"],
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
                },
            },
        },
        "confirmed_requirements": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "module", "owner_type", "owner", "owner_reason", "content"],
                "properties": {
                    "id": {"type": "string"},
                    "module": {"type": "string"},
                    "owner_type": {"type": "string", "enum": ["me", "other", "unassigned"]},
                    "owner": {"type": "string"},
                    "owner_reason": {"type": "string"},
                    "content": {"type": "string"},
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

    # Block reading secret env files directly
    lname = target.name.lower()
    if lname == ".env" or (lname.startswith(".env.") and not lname.endswith((".example", ".sample", ".template"))):
        return f"ERROR: 出于安全保护跳过敏感环境文件: {path}"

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


def _looks_like_analysis(obj: Any) -> bool:
    if not isinstance(obj, dict):
        return False
    keys = set(obj.keys())
    return bool(keys & {"summary", "open_questions", "code_conflicts", "confirmed_requirements"})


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


def normalize_and_merge_analysis(
    candidate: Dict[str, Any],
    existing: Optional[Dict[str, Any]],
    latest_entry_id: int,
    my_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Normalizes schema fields and preserves user-checked `resolved: true` flags."""
    prev = existing if isinstance(existing, dict) else {}
    resolved_ids = set()
    resolved_texts = set()
    for pq in prev.get("open_questions") or []:
        if isinstance(pq, dict) and pq.get("resolved"):
            if pq.get("id"):
                resolved_ids.add(str(pq["id"]).strip())
            if pq.get("question"):
                resolved_texts.add(str(pq["question"]).strip())

    raw_qs = candidate.get("open_questions")
    norm_qs: List[Dict[str, Any]] = []
    if isinstance(raw_qs, list):
        for idx, q in enumerate(raw_qs, 1):
            if not isinstance(q, dict):
                continue
            q_text = str(q.get("question") or "").strip()
            if not q_text:
                continue
            qid = str(q.get("id") or f"q{idx}").strip() or f"q{idx}"
            prio = str(q.get("priority") or "medium").strip().lower()
            if prio not in ("high", "medium", "low"):
                prio = "medium"
            rf = q.get("related_files") or []
            if isinstance(rf, str):
                rf = [rf] if rf.strip() else []
            related = [str(f).strip() for f in rf if str(f).strip()][:8]
            is_resolved = bool(q.get("resolved", False)) or (qid in resolved_ids) or (q_text in resolved_texts)
            norm_qs.append(
                {
                    "id": qid,
                    "priority": prio,
                    "question": q_text,
                    "reason": str(q.get("reason") or "").strip(),
                    "related_files": related,
                    "resolved": is_resolved,
                }
            )
    elif isinstance(prev.get("open_questions"), list):
        norm_qs = list(prev["open_questions"])

    raw_cs = candidate.get("code_conflicts")
    norm_cs: List[Dict[str, Any]] = []
    if isinstance(raw_cs, list):
        for idx, c in enumerate(raw_cs, 1):
            if not isinstance(c, dict):
                continue
            title = str(c.get("title") or "").strip()
            detail = str(c.get("detail") or "").strip()
            if not (title or detail):
                continue
            cid = str(c.get("id") or f"c{idx}").strip() or f"c{idx}"
            sev = str(c.get("severity") or "warning").strip().lower()
            if sev not in ("error", "warning", "info"):
                sev = "warning"
            norm_cs.append(
                {
                    "id": cid,
                    "severity": sev,
                    "title": title or detail[:40],
                    "detail": detail,
                    "file": str(c.get("file") or "").strip(),
                }
            )
    elif isinstance(prev.get("code_conflicts"), list):
        norm_cs = list(prev["code_conflicts"])

    my_label = str((my_profile or {}).get("display_label") or "我").strip() or "我"
    raw_rs = candidate.get("confirmed_requirements")
    norm_rs: List[Dict[str, Any]] = []
    if isinstance(raw_rs, list):
        for idx, r in enumerate(raw_rs, 1):
            if not isinstance(r, dict):
                continue
            content = str(r.get("content") or "").strip()
            if not content:
                continue
            rid = str(r.get("id") or f"r{idx}").strip() or f"r{idx}"
            otype = str(r.get("owner_type") or "unassigned").strip().lower()
            if otype not in ("me", "other", "unassigned"):
                otype = "unassigned"
            owner = str(r.get("owner") or "").strip()
            if otype == "me" and not owner:
                owner = my_label
            elif otype == "unassigned":
                owner = owner or "待认领"
            norm_rs.append(
                {
                    "id": rid,
                    "module": str(r.get("module") or "通用").strip() or "通用",
                    "owner_type": otype,
                    "owner": owner,
                    "owner_reason": str(r.get("owner_reason") or "").strip(),
                    "content": content,
                }
            )
    elif isinstance(prev.get("confirmed_requirements"), list):
        norm_rs = list(prev["confirmed_requirements"])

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
        "summary": summary or "已完成本轮会议转写分析。",
        "open_questions": norm_qs,
        "code_conflicts": norm_cs,
        "confirmed_requirements": norm_rs,
    }


def render_prd_markdown(
    workspace_name: str,
    workspace_path: str,
    analysis: Dict[str, Any],
    my_profile: Optional[Dict[str, Any]] = None,
    agent_name: str = "AI 助手",
) -> str:
    """Renders a clean structured PRD draft from normalized `analysis.json`."""
    now_str = analysis.get("updated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    my_label = str((my_profile or {}).get("display_label") or "我").strip() or "我"
    reqs = analysis.get("confirmed_requirements") or []
    qs = analysis.get("open_questions") or []
    cs = analysis.get("code_conflicts") or []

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
        f"## 2. 我的待办清单（{my_label}）",
        "",
    ]
    if me_reqs:
        for i, r in enumerate(me_reqs, 1):
            why = f" _（{r['owner_reason']}）_" if r.get("owner_reason") else ""
            lines.append(f"{i}. **[{r.get('module', '通用')}]** {r.get('content', '')}{why}")
    else:
        lines.append("- 暂未识别到明确指派给我的需求。")

    lines.extend(["", "## 3. 其他成员分工", ""])
    if other_reqs:
        for i, r in enumerate(other_reqs, 1):
            who = r.get("owner") or "其他同事"
            why = f" _（{r['owner_reason']}）_" if r.get("owner_reason") else ""
            lines.append(f"{i}. **{who}** · **[{r.get('module', '通用')}]** {r.get('content', '')}{why}")
    else:
        lines.append("- 暂无。")

    lines.extend(["", "## 4. 待认领事项", ""])
    if open_reqs:
        for i, r in enumerate(open_reqs, 1):
            lines.append(f"{i}. **[{r.get('module', '通用')}]** {r.get('content', '')}")
    else:
        lines.append("- 暂无。")

    lines.extend(["", "## 5. 待确认问题清单", ""])
    if qs:
        prio_label = {"high": "高", "medium": "中", "low": "低"}
        for q in qs:
            mark = "x" if q.get("resolved") else " "
            pl = prio_label.get(str(q.get("priority", "medium")).lower(), "中")
            files = q.get("related_files") or []
            file_tag = " " + " ".join(f"`{f}`" for f in files) if files else ""
            reason = f" — {q['reason']}" if q.get("reason") else ""
            lines.append(f"- [{mark}] **[{pl}]** {q.get('question', '')}{reason}{file_tag}")
    else:
        lines.append("- 暂无待确认问题。")

    lines.extend(["", "## 6. 代码冲突与技术影响评估", ""])
    if cs:
        sev_label = {"error": "阻塞", "warning": "风险", "info": "提示"}
        for c in cs:
            sl = sev_label.get(str(c.get("severity", "warning")).lower(), "风险")
            ftag = f" (`{c['file']}`)" if c.get("file") else ""
            lines.append(f"- **[{sl}] {c.get('title', '')}**{ftag}：{c.get('detail', '')}")
    else:
        lines.append("- 暂未发现明显代码冲突。")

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
