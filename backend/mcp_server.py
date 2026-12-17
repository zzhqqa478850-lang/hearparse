"""Local strictly read-only MCP Server & stdio bridge for 听析 (HearParse).

Exposes two zero-dependency transports sharing one JSON-RPC 2.0 dispatcher:
1. Streamable HTTP endpoint `POST /mcp` mounted directly on HearParse's local
   FastAPI loopback server (`127.0.0.1:<port>/mcp`), hardened with:
   - Loopback-only client & `Host` / `Origin` DNS-rebinding guards
   - `mcp_enabled` master kill-switch (default True)
   - Optional `Authorization: Bearer <mcp_auth_token>` verification
2. Console-subsystem stdio companion (`hearparse-mcp.exe` / `python -m backend.mcp_server --stdio`)
   that enforces UTF-8 stdio pipes, emits strictly protocol-only frames on stdout,
   auto-discovers the active port from `runtime.json`, exits cleanly on stdin EOF,
   and returns friendly JSON-RPC errors if HearParse is not running.

Security invariant:
- Strictly read-only. Never writes files, mutates config, deletes archives, or runs shell commands.
"""
from __future__ import annotations

import argparse
import hmac
import io
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from backend.memory_ledger import get_ledger_summary_view, recall_relevant_decisions
from backend.paths import (
    APP_NAME,
    get_app_dir,
    get_config_file,
    get_platform_key,
    get_user_data_dir,
    get_version,
    is_frozen,
)
from backend.workspace_tools import (
    _build_entry_offset_map,
    format_offset_mmss,
    parse_repo_file_reference,
    render_prd_markdown,
)

MCP_PROTOCOL_VERSION = "2025-03-26"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2025-06-18", "2024-11-05")
MCP_SERVER_NAME = "hearparse"
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "::ffff:127.0.0.1"}
_SAFE_ARCHIVE_ID_RE = re.compile(r"^[A-Za-z0-9_.\u4e00-\u9fff-]{1,120}$")


# ── Local Security Guards (Loopback / DNS Rebinding / Token) ────────────────

def _extract_hostname_from_host_header(raw_host: str) -> str:
    val = str(raw_host or "").strip().lower()
    if not val:
        return ""
    if val.startswith("["):
        end = val.find("]")
        if end == -1:
            return ""
        return val[1:end].strip()
    if ":" in val:
        return val.rsplit(":", 1)[0].strip()
    return val


def validate_mcp_request_security(
    *,
    enabled: bool,
    expected_token: str = "",
    client_host: Optional[str] = None,
    host_header: Optional[str] = None,
    origin_header: Optional[str] = None,
    authorization_header: Optional[str] = None,
) -> Tuple[int, str]:
    """Validates loopback confinement, DNS-rebinding headers, master switch, and Bearer token.

    Returns `(200, "")` if permitted, or `(401|403, reason)` if blocked.
    """
    if not enabled:
        return 403, "本地 MCP Server 已关闭（可在「设置 → AI 与偏好 → 本地 MCP 接入」重新开启）"

    ch = str(client_host or "").strip().lower()
    is_testclient = ch == "testclient"
    if ch and (ch not in _LOOPBACK_HOSTS) and (not is_testclient):
        return 403, f"仅允许本地回环地址访问 MCP（已拒绝来源：{client_host}）"

    if host_header is not None and str(host_header).strip():
        req_host = _extract_hostname_from_host_header(str(host_header))
        allowed_hosts = set(_LOOPBACK_HOSTS)
        if is_testclient:
            allowed_hosts.add("testserver")
        if req_host not in allowed_hosts:
            return 403, f"拒绝非法 Host 请求头（防 DNS Rebinding）：{host_header}"

    if origin_header is not None and str(origin_header).strip():
        raw_origin = str(origin_header).strip()
        parsed = urlparse(raw_origin)
        orig_host = str(parsed.hostname or "").strip().lower()
        if parsed.scheme not in ("http", "https") or orig_host not in _LOOPBACK_HOSTS:
            return 403, f"拒绝非本地回环 Origin 请求头（防跨站请求）：{raw_origin}"

    token = str(expected_token or "").strip()
    if token:
        auth = str(authorization_header or "").strip()
        if not auth.lower().startswith("bearer "):
            return 401, "MCP 鉴权失败：缺少 Authorization: Bearer <token>"
        supplied = auth[7:].strip()
        if not supplied or not hmac.compare_digest(supplied, token):
            return 401, "MCP 鉴权失败：Bearer Token 无效"

    return 200, ""


def get_mcp_stdio_command_info() -> Dict[str, Any]:
    """Returns the real executable & args for stdio MCP clients in frozen or source mode."""
    if is_frozen():
        exe_name = "hearparse-mcp.exe" if get_platform_key() == "win" else "hearparse-mcp"
        exe_path = get_app_dir() / exe_name
        return {
            "frozen": True,
            "command": str(exe_path),
            "args": [],
            "exe_exists": exe_path.is_file(),
        }
    return {
        "frozen": False,
        "command": sys.executable,
        "args": ["-m", "backend.mcp_server", "--stdio"],
        "exe_exists": True,
    }


# ── Tool & Resource Definitions (Strictly Read-Only) ────────────────────────

_RO_ANNOTATIONS = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}

MCP_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "hearparse_get_context",
        "description": (
            "获取听析 (HearParse) 当前主工作区、关联只读仓库列表（含别名与路径）、"
            "当前会议会话状态、累计录制时长、最新会议摘要与历史记忆账本概况（只读）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
        "annotations": dict(_RO_ANNOTATIONS),
    },
    {
        "name": "hearparse_get_prd",
        "description": (
            "获取当前会议会话（或指定历史归档 archive_id）的完整 PRD_draft.md 全文，"
            "包含已定需求、待确认追问、已否决方案、代码/历史冲突与带时间戳的原话锚点（只读）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "archive_id": {
                    "type": "string",
                    "description": "可选历史归档 ID（省略则返回当前活跃会议的 PRD）",
                },
            },
            "additionalProperties": False,
        },
        "annotations": dict(_RO_ANNOTATIONS),
    },
    {
        "name": "hearparse_list_items",
        "description": (
            "返回当前会议（或指定历史归档）的结构化条目清单，完整保留跨仓源码路径 [alias]/path:line、"
            "精确行号、归属人、历史冲突来源 history_ref 与关联原话时间戳 offset_sec（只读）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "category": {
                    "type": "string",
                    "enum": ["requirement", "question", "conflict", "rejected", "all"],
                    "description": "条目分类过滤（默认 all）",
                },
                "owner_type": {
                    "type": "string",
                    "enum": ["me", "other", "unassigned", "all"],
                    "description": "按需求归属人过滤（默认 all，仅作用于 requirement）",
                },
                "archive_id": {
                    "type": "string",
                    "description": "可选历史归档 ID（省略则查询当前活跃会议）",
                },
            },
            "additionalProperties": False,
        },
        "annotations": dict(_RO_ANNOTATIONS),
    },
    {
        "name": "hearparse_get_transcript",
        "description": (
            "按原话编号列表或关键词提取当前会议（或指定历史归档）的原始发言上下文，"
            "返回角色、墙钟时间与相对录制偏移 offset_sec（只读）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "entry_ids": {
                    "type": "array",
                    "items": {"type": "integer"},
                    "description": "可选原话数字编号列表（如 [3, 8]）",
                },
                "keyword": {
                    "type": "string",
                    "description": "可选关键词过滤（大小写不敏感）",
                },
                "limit": {
                    "type": "integer",
                    "description": "最多返回发言条数（默认 50，最大 300）",
                },
                "archive_id": {
                    "type": "string",
                    "description": "可选历史归档 ID（省略则查询当前活跃会议）",
                },
            },
            "additionalProperties": False,
        },
        "annotations": dict(_RO_ANNOTATIONS),
    },
    {
        "name": "hearparse_search_history",
        "description": (
            "检索当前工作区的历史会议归档列表与 memory_ledger.json 中的往期拍板结论及已否决方案（只读）。"
        ),
        "inputSchema": {
            "type": "object",
            "required": ["query"],
            "properties": {
                "query": {
                    "type": "string",
                    "description": "检索关键词（模块名、表名、接口名或业务方案描述）",
                },
                "limit": {
                    "type": "integer",
                    "description": "最多返回历史结论条数（默认 15，最大 50）",
                },
            },
            "additionalProperties": False,
        },
        "annotations": dict(_RO_ANNOTATIONS),
    },
]

MCP_RESOURCES: List[Dict[str, Any]] = [
    {
        "uri": "hearparse://context",
        "name": "Current HearParse Workspace Context",
        "description": "主工作区、关联只读仓、录制状态与当前会议摘要",
        "mimeType": "application/json",
    },
    {
        "uri": "hearparse://prd/current",
        "name": "Current Meeting PRD Draft",
        "description": "当前会议实时同步的 PRD_draft.md 全文",
        "mimeType": "text/markdown",
    },
    {
        "uri": "hearparse://analysis/current",
        "name": "Current Structured Analysis",
        "description": "当前会议结构化分析（需求、追问、代码/历史冲突、已否决方案）",
        "mimeType": "application/json",
    },
    {
        "uri": "hearparse://transcript/current",
        "name": "Current Meeting Transcript",
        "description": "当前会议原始语音转写（含角色与 offset_sec）",
        "mimeType": "application/json",
    },
    {
        "uri": "hearparse://memory/ledger",
        "name": "Project Cross-Meeting Memory Ledger",
        "description": "项目级历史决策账本 memory_ledger.json",
        "mimeType": "application/json",
    },
]


# ── Read-Only Data Loaders ──────────────────────────────────────────────────

def _read_json_safe(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _read_transcript_jsonl(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    entries: List[Dict[str, Any]] = []
    try:
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    entries.append(obj)
            except Exception:
                continue
    except OSError:
        return []
    return entries


def _resolve_archive_files(workspace_mgr: Any, archive_id: str) -> Tuple[str, Dict[str, Any], List[Dict[str, Any]], str, Dict[str, Any]]:
    """Safely resolves and reads a historical archive without path traversal."""
    aid = str(archive_id or "").strip()
    if not aid or ".." in aid or "/" in aid or "\\" in aid or not _SAFE_ARCHIVE_ID_RE.fullmatch(aid):
        raise ValueError(f"无效的归档 ID：{archive_id}")

    cdir = getattr(workspace_mgr, "copilot_dir", None)
    if not cdir:
        raise ValueError("听析当前未选择项目工作区")

    archive_root = (Path(cdir) / "archive").resolve()
    slot = (archive_root / aid).resolve()
    try:
        slot.relative_to(archive_root)
    except ValueError as exc:
        raise ValueError(f"非法的归档路径：{archive_id}") from exc

    if slot.is_dir():
        analysis = _read_json_safe(slot / "analysis.json", {})
        entries = _read_transcript_jsonl(slot / "transcript.jsonl")
        prd_file = slot / "PRD_draft.md"
        prd_md = prd_file.read_text(encoding="utf-8", errors="replace") if prd_file.is_file() else ""
        meta = _read_json_safe(slot / "meta.json", {})
        return aid, (analysis if isinstance(analysis, dict) else {}), entries, prd_md, (meta if isinstance(meta, dict) else {})

    # Legacy flat archive fallback
    af = archive_root / f"{aid}_analysis.json"
    tf = archive_root / f"{aid}_transcript.jsonl"
    pf = archive_root / f"{aid}_PRD_draft.md"
    if not (af.is_file() or tf.is_file() or pf.is_file()):
        raise FileNotFoundError(f"未找到指定的历史归档：{aid}")
    analysis = _read_json_safe(af, {})
    entries = _read_transcript_jsonl(tf)
    prd_md = pf.read_text(encoding="utf-8", errors="replace") if pf.is_file() else ""
    return aid, (analysis if isinstance(analysis, dict) else {}), entries, prd_md, {"id": aid}


def _load_target_session(
    workspace_mgr: Any,
    archive_id: Optional[str] = None,
) -> Tuple[str, Dict[str, Any], List[Dict[str, Any]], str, Dict[str, Any]]:
    """Loads `(resolved_archive_id, analysis, transcript_entries, prd_markdown, session_meta)`."""
    ws = getattr(workspace_mgr, "current_workspace", None)
    if not ws:
        raise ValueError("听析当前未选择项目工作区，请先在听析中选择工作区")
    if archive_id and str(archive_id).strip():
        return _resolve_archive_files(workspace_mgr, str(archive_id).strip())

    cdir = getattr(workspace_mgr, "copilot_dir", None)
    session_meta = _read_json_safe(Path(cdir) / "session.json", {}) if cdir else {}
    analysis = workspace_mgr.get_analysis()
    entries = workspace_mgr.get_transcript(limit=5000)
    prd_md = workspace_mgr.get_prd_markdown()
    if not prd_md.strip():
        prd_md = render_prd_markdown(
            Path(ws).name,
            str(ws),
            analysis,
            my_profile=workspace_mgr.get_my_profile(),
            agent_name="HearParse",
            entry_offsets=_build_entry_offset_map(entries),
        )
    return "", analysis, entries, prd_md, (session_meta if isinstance(session_meta, dict) else {})


def _format_transcript_item(e: Dict[str, Any]) -> Dict[str, Any]:
    raw_off = e.get("offset_sec")
    offset_sec: Optional[int] = None
    if raw_off is not None and not isinstance(raw_off, bool):
        try:
            v = int(raw_off)
            if v >= 0:
                offset_sec = v
        except (TypeError, ValueError):
            offset_sec = None
    return {
        "id": int(e.get("id") or 0),
        "ts": str(e.get("ts") or ""),
        "full_ts": str(e.get("full_ts") or ""),
        "offset_sec": offset_sec,
        "offset_label": format_offset_mmss(offset_sec),
        "speaker": str(e.get("speaker") or ""),
        "speaker_role": str(e.get("speaker_role") or ""),
        "source": str(e.get("source") or ""),
        "text": str(e.get("text") or ""),
    }


def _collect_repo_aliases(paths: Sequence[str]) -> List[str]:
    out: List[str] = []
    seen: set[str] = set()
    for p in paths or ():
        alias, _, _, _ = parse_repo_file_reference(str(p or ""))
        if alias and alias not in seen:
            seen.add(alias)
            out.append(alias)
    return out


# ── Tool Execution Handlers ─────────────────────────────────────────────────

def _tool_get_context(workspace_mgr: Any, audio_mgr: Any = None) -> Dict[str, Any]:
    ws = getattr(workspace_mgr, "current_workspace", None)
    if not ws:
        return {
            "workspace": "",
            "workspace_name": "",
            "linked_repos": [],
            "session": {},
            "recording": {"running": False, "current_offset_sec": None, "current_offset_label": ""},
            "summary": "尚未选择项目工作区",
            "counts": {},
            "memory_ledger": workspace_mgr.get_memory_ledger_status(),
            "recent_archives": [],
        }

    cdir = getattr(workspace_mgr, "copilot_dir", None)
    session = _read_json_safe(Path(cdir) / "session.json", {}) if cdir else {}
    analysis = workspace_mgr.get_analysis()
    transcript = workspace_mgr.get_transcript(limit=5000)
    archives = workspace_mgr.list_archives()
    linked = workspace_mgr.get_linked_repos_with_status()
    audio_running = bool(getattr(audio_mgr, "is_running", False)) if audio_mgr is not None else False
    cur_off = workspace_mgr.get_current_recording_offset_sec()
    conflicts = analysis.get("code_conflicts") or []
    open_qs = analysis.get("open_questions") or []
    reqs = analysis.get("confirmed_requirements") or []
    rejected = analysis.get("rejected_decisions") or []

    return {
        "workspace": str(ws),
        "workspace_name": Path(ws).name,
        "linked_repos": [
            {
                "alias": r.get("alias", ""),
                "path": r.get("path", ""),
                "enabled": bool(r.get("enabled", True)),
                "exists": bool(r.get("exists", True)),
                "ready": bool(r.get("ready", False)),
                "file_count": int(r.get("file_count") or 0),
            }
            for r in linked
        ],
        "path_convention": "主工作区文件使用相对路径 path:line；关联只读仓使用 [alias]/path:line",
        "session": {
            "title": str(session.get("title") or f"{Path(ws).name} · 听析需求会议"),
            "created_at": str(session.get("created_at") or ""),
            "updated_at": str(session.get("updated_at") or ""),
            "recorded_duration_sec": float(session.get("recorded_duration_sec") or 0.0),
        },
        "recording": {
            "running": audio_running,
            "current_offset_sec": cur_off,
            "current_offset_label": format_offset_mmss(cur_off),
        },
        "my_profile": workspace_mgr.get_my_profile(),
        "summary": str(analysis.get("summary") or ""),
        "analysis_updated_at": str(analysis.get("updated_at") or ""),
        "counts": {
            "requirements": len(reqs),
            "open_questions_unresolved": sum(1 for q in open_qs if isinstance(q, dict) and not q.get("resolved")),
            "open_questions_total": len(open_qs),
            "conflicts": len(conflicts),
            "history_conflicts": sum(
                1 for c in conflicts
                if isinstance(c, dict) and str(c.get("conflict_type") or "code") in ("history_decision", "history_rejected")
            ),
            "rejected": len(rejected),
            "transcript_entries": len(transcript),
            "archives": len(archives),
        },
        "memory_ledger": workspace_mgr.get_memory_ledger_status(),
        "recent_archives": [
            {
                "archive_id": a.get("id", ""),
                "title": a.get("title", ""),
                "archived_at": a.get("archived_at", ""),
                "requirement_count": int(a.get("requirement_count") or 0),
                "rejected_count": int(a.get("rejected_count") or 0),
            }
            for a in archives[:10]
        ],
    }


def _tool_get_prd(workspace_mgr: Any, args: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
    aid, _, _, prd_md, meta = _load_target_session(workspace_mgr, archive_id=args.get("archive_id"))
    ws = str(workspace_mgr.current_workspace or "")
    structured = {
        "workspace": ws,
        "archive_id": aid,
        "title": str(meta.get("title") or ""),
        "prd_markdown": prd_md,
    }
    return prd_md, structured


def _tool_list_items(workspace_mgr: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    category = str(args.get("category") or "all").strip().lower()
    if category not in ("requirement", "question", "conflict", "rejected", "all"):
        raise ValueError(f"不支持的 category 参数：{category}")
    owner_type = str(args.get("owner_type") or "all").strip().lower()
    if owner_type not in ("me", "other", "unassigned", "all"):
        raise ValueError(f"不支持的 owner_type 参数：{owner_type}")

    aid, analysis, entries, _, meta = _load_target_session(workspace_mgr, archive_id=args.get("archive_id"))
    tx_by_id = {int(e.get("id") or 0): _format_transcript_item(e) for e in entries if isinstance(e, dict)}

    def _resolve_sources(ids: Any) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for raw_id in (ids or []):
            try:
                eid = int(raw_id)
            except (TypeError, ValueError):
                continue
            item = tx_by_id.get(eid)
            if item:
                out.append({
                    "id": item["id"],
                    "ts": item["ts"],
                    "offset_sec": item["offset_sec"],
                    "offset_label": item["offset_label"],
                    "speaker": item["speaker"],
                    "text": item["text"],
                })
        return out

    items: List[Dict[str, Any]] = []

    if category in ("all", "requirement"):
        for r in analysis.get("confirmed_requirements") or []:
            if not isinstance(r, dict):
                continue
            rt = str(r.get("owner_type") or "unassigned").strip().lower()
            if owner_type != "all" and rt != owner_type:
                continue
            rfiles = list(r.get("related_files") or [])
            items.append({
                "category": "requirement",
                "id": str(r.get("id") or ""),
                "module": str(r.get("module") or "通用"),
                "owner_type": rt,
                "owner": str(r.get("owner") or ""),
                "owner_reason": str(r.get("owner_reason") or ""),
                "content": str(r.get("content") or ""),
                "related_files": rfiles,
                "repo_aliases": _collect_repo_aliases(rfiles),
                "line_start": r.get("line_start"),
                "line_end": r.get("line_end"),
                "source_entry_ids": list(r.get("source_entry_ids") or []),
                "source_entries": _resolve_sources(r.get("source_entry_ids")),
                "confidence_stage": str(r.get("confidence_stage") or "verified"),
                "edited_by_user": bool(r.get("edited_by_user", False)),
            })

    if category in ("all", "question"):
        for q in analysis.get("open_questions") or []:
            if not isinstance(q, dict) or q.get("converted_to"):
                continue
            qfiles = list(q.get("related_files") or [])
            items.append({
                "category": "question",
                "id": str(q.get("id") or ""),
                "priority": str(q.get("priority") or "medium"),
                "question": str(q.get("question") or ""),
                "reason": str(q.get("reason") or ""),
                "resolved": bool(q.get("resolved", False)),
                "related_files": qfiles,
                "repo_aliases": _collect_repo_aliases(qfiles),
                "line_start": q.get("line_start"),
                "line_end": q.get("line_end"),
                "confidence_stage": str(q.get("confidence_stage") or "verified"),
                "edited_by_user": bool(q.get("edited_by_user", False)),
            })

    if category in ("all", "conflict"):
        for c in analysis.get("code_conflicts") or []:
            if not isinstance(c, dict):
                continue
            cfile = str(c.get("file") or "")
            items.append({
                "category": "conflict",
                "id": str(c.get("id") or ""),
                "severity": str(c.get("severity") or "warning"),
                "conflict_type": str(c.get("conflict_type") or "code"),
                "title": str(c.get("title") or ""),
                "detail": str(c.get("detail") or ""),
                "file": cfile,
                "repo_aliases": _collect_repo_aliases([cfile] if cfile else []),
                "line_start": c.get("line_start"),
                "line_end": c.get("line_end"),
                "history_ref": c.get("history_ref") if isinstance(c.get("history_ref"), dict) else None,
                "confidence_stage": str(c.get("confidence_stage") or "verified"),
                "edited_by_user": bool(c.get("edited_by_user", False)),
            })

    if category in ("all", "rejected"):
        for d in analysis.get("rejected_decisions") or []:
            if not isinstance(d, dict):
                continue
            items.append({
                "category": "rejected",
                "id": str(d.get("id") or ""),
                "proposal": str(d.get("proposal") or ""),
                "reason": str(d.get("reason") or ""),
                "source_entry_ids": list(d.get("source_entry_ids") or []),
                "source_entries": _resolve_sources(d.get("source_entry_ids")),
                "confidence_stage": str(d.get("confidence_stage") or "verified"),
                "edited_by_user": bool(d.get("edited_by_user", False)),
            })

    return {
        "workspace": str(workspace_mgr.current_workspace or ""),
        "linked_repos": [
            {"alias": r.get("alias", ""), "path": r.get("path", ""), "enabled": bool(r.get("enabled", True))}
            for r in workspace_mgr.get_linked_repos()
        ],
        "archive_id": aid,
        "title": str(meta.get("title") or ""),
        "filters": {"category": category, "owner_type": owner_type},
        "total": len(items),
        "items": items,
    }


def _tool_get_transcript(workspace_mgr: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    aid, _, entries, _, _ = _load_target_session(workspace_mgr, archive_id=args.get("archive_id"))
    raw_ids = args.get("entry_ids")
    want_ids: set[int] = set()
    if isinstance(raw_ids, list):
        for x in raw_ids:
            try:
                v = int(x)
                if v > 0:
                    want_ids.add(v)
            except (TypeError, ValueError):
                continue
    keyword = str(args.get("keyword") or "").strip().lower()
    try:
        limit = max(1, min(300, int(args.get("limit") or 50)))
    except (TypeError, ValueError):
        limit = 50

    formatted = [_format_transcript_item(e) for e in entries if isinstance(e, dict)]
    if want_ids:
        matched = [e for e in formatted if e["id"] in want_ids]
    elif keyword:
        matched = [
            e for e in formatted
            if keyword in e["text"].lower() or keyword in e["speaker"].lower()
        ]
    else:
        matched = formatted

    sliced = matched[-limit:] if not want_ids else matched[:limit]
    return {
        "workspace": str(workspace_mgr.current_workspace or ""),
        "archive_id": aid,
        "total_entries": len(formatted),
        "returned": len(sliced),
        "entries": sliced,
    }


def _tool_search_history(workspace_mgr: Any, args: Dict[str, Any]) -> Dict[str, Any]:
    if not getattr(workspace_mgr, "current_workspace", None):
        raise ValueError("听析当前未选择项目工作区")
    query = str(args.get("query") or "").strip()
    if not query:
        raise ValueError("query 参数不能为空")
    try:
        limit = max(1, min(50, int(args.get("limit") or 15)))
    except (TypeError, ValueError):
        limit = 15

    ledger = workspace_mgr.get_memory_ledger(auto_sync=True)
    recalled, _ = recall_relevant_decisions(
        ledger,
        transcript_text=query,
        max_items=limit,
        max_chars=12000,
    )

    # Supplement with direct case-insensitive substring hits (e.g. exact 1-char/ID queries)
    q_low = query.lower()
    seen_dec_keys = {(d.get("archive_id"), d.get("kind"), d.get("item_id")) for d in recalled}
    combined_decs = list(recalled)
    for d in ledger.get("decisions") or []:
        if not isinstance(d, dict):
            continue
        k = (d.get("archive_id"), d.get("kind"), d.get("item_id"))
        if k in seen_dec_keys:
            continue
        blob = " ".join([
            str(d.get("meeting_title") or ""),
            str(d.get("module") or ""),
            str(d.get("summary") or ""),
            str(d.get("reason") or ""),
            " ".join(str(f) for f in (d.get("related_files") or [])),
        ]).lower()
        if q_low in blob:
            seen_dec_keys.add(k)
            combined_decs.append(d)
        if len(combined_decs) >= limit:
            break

    matched_aids = {str(d.get("archive_id") or "") for d in combined_decs}
    archives = workspace_mgr.list_archives()
    matched_archives: List[Dict[str, Any]] = []
    for a in archives:
        aid = str(a.get("id") or "")
        hay = f"{a.get('title', '')} {a.get('summary', '')} {aid}".lower()
        if aid in matched_aids or q_low in hay:
            matched_archives.append({
                "archive_id": aid,
                "title": str(a.get("title") or ""),
                "archived_at": str(a.get("archived_at") or ""),
                "summary": str(a.get("summary") or ""),
                "requirement_count": int(a.get("requirement_count") or 0),
                "rejected_count": int(a.get("rejected_count") or 0),
            })

    summary_view = get_ledger_summary_view(ledger)
    return {
        "workspace": str(workspace_mgr.current_workspace or ""),
        "query": query,
        "ledger_stats": {
            "source_archive_count": summary_view["source_archive_count"],
            "decision_count": summary_view["decision_count"],
            "requirement_count": summary_view["requirement_count"],
            "rejected_count": summary_view["rejected_count"],
        },
        "matched_archives": matched_archives[:limit],
        "matched_decisions": combined_decs[:limit],
    }


def _execute_tool(
    name: str,
    arguments: Dict[str, Any],
    workspace_mgr: Any,
    audio_mgr: Any = None,
) -> Dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}
    try:
        if name == "hearparse_get_context":
            data = _tool_get_context(workspace_mgr, audio_mgr=audio_mgr)
            return {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                "structuredContent": data,
                "isError": False,
            }
        if name == "hearparse_get_prd":
            prd_md, structured = _tool_get_prd(workspace_mgr, args)
            return {
                "content": [{"type": "text", "text": prd_md}],
                "structuredContent": structured,
                "isError": False,
            }
        if name == "hearparse_list_items":
            data = _tool_list_items(workspace_mgr, args)
            return {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                "structuredContent": data,
                "isError": False,
            }
        if name == "hearparse_get_transcript":
            data = _tool_get_transcript(workspace_mgr, args)
            return {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                "structuredContent": data,
                "isError": False,
            }
        if name == "hearparse_search_history":
            data = _tool_search_history(workspace_mgr, args)
            return {
                "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
                "structuredContent": data,
                "isError": False,
            }
        return {
            "content": [{"type": "text", "text": f"未知或不允许的工具（仅开放只读工具）：{name}"}],
            "isError": True,
        }
    except (ValueError, FileNotFoundError) as exc:
        return {
            "content": [{"type": "text", "text": str(exc)}],
            "isError": True,
        }


def _read_resource(uri: str, workspace_mgr: Any, audio_mgr: Any = None) -> Dict[str, Any]:
    target = str(uri or "").strip()
    if target == "hearparse://context":
        data = _tool_get_context(workspace_mgr, audio_mgr=audio_mgr)
        return {
            "contents": [{
                "uri": target,
                "mimeType": "application/json",
                "text": json.dumps(data, ensure_ascii=False, indent=2),
            }]
        }
    if target == "hearparse://prd/current":
        prd_md, _ = _tool_get_prd(workspace_mgr, {})
        return {
            "contents": [{
                "uri": target,
                "mimeType": "text/markdown",
                "text": prd_md,
            }]
        }
    if target == "hearparse://analysis/current":
        data = _tool_list_items(workspace_mgr, {"category": "all"})
        return {
            "contents": [{
                "uri": target,
                "mimeType": "application/json",
                "text": json.dumps(data, ensure_ascii=False, indent=2),
            }]
        }
    if target == "hearparse://transcript/current":
        data = _tool_get_transcript(workspace_mgr, {"limit": 300})
        return {
            "contents": [{
                "uri": target,
                "mimeType": "application/json",
                "text": json.dumps(data, ensure_ascii=False, indent=2),
            }]
        }
    if target == "hearparse://memory/ledger":
        view = workspace_mgr.get_memory_ledger_view(auto_sync=True)
        return {
            "contents": [{
                "uri": target,
                "mimeType": "application/json",
                "text": json.dumps(view, ensure_ascii=False, indent=2),
            }]
        }
    raise KeyError(f"未知的资源 URI：{target}")


# ── JSON-RPC 2.0 Dispatcher ─────────────────────────────────────────────────

def _jsonrpc_ok(req_id: Any, result: Any) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_err(req_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    err: Dict[str, Any] = {"code": int(code), "message": str(message)}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _handle_single_rpc(
    req: Any,
    workspace_mgr: Any,
    audio_mgr: Any = None,
) -> Optional[Dict[str, Any]]:
    if not isinstance(req, dict):
        return _jsonrpc_err(None, -32600, "Invalid Request: expected JSON object")

    has_id = "id" in req
    req_id = req.get("id")
    if req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
        return _jsonrpc_err(req_id if has_id else None, -32600, "Invalid JSON-RPC 2.0 Request")

    method = str(req["method"]).strip()
    params = req.get("params")
    if params is None:
        params = {}
    if not isinstance(params, dict):
        return _jsonrpc_err(req_id, -32602, "Invalid params: expected JSON object") if has_id else None

    # Notifications (no `id`) require no JSON-RPC response body
    if method.startswith("notifications/") or (not has_id):
        return None

    if method == "initialize":
        client_ver = str(params.get("protocolVersion") or "").strip()
        negotiated = client_ver if client_ver in SUPPORTED_PROTOCOL_VERSIONS else MCP_PROTOCOL_VERSION
        return _jsonrpc_ok(
            req_id,
            {
                "protocolVersion": negotiated,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                },
                "serverInfo": {
                    "name": MCP_SERVER_NAME,
                    "title": f"听析 {APP_NAME} Local Read-Only MCP",
                    "version": get_version(),
                },
                "instructions": (
                    "听析 (HearParse) 本地只读 MCP Server：用于读取实时会议 PRD、待确认追问、"
                    "代码冲突与跨会历史冲突（含 [alias]/path:line 与 offset_sec 时间戳）。所有接口严格只读。"
                ),
            },
        )

    if method == "ping":
        return _jsonrpc_ok(req_id, {})

    if method == "tools/list":
        return _jsonrpc_ok(req_id, {"tools": MCP_TOOLS})

    if method == "tools/call":
        tool_name = str(params.get("name") or "").strip()
        if not tool_name:
            return _jsonrpc_err(req_id, -32602, "Invalid params: missing tool `name`")
        raw_args = params.get("arguments")
        if raw_args is not None and not isinstance(raw_args, dict):
            return _jsonrpc_err(req_id, -32602, "Invalid params: `arguments` must be an object")
        known_names = {t["name"] for t in MCP_TOOLS}
        if tool_name not in known_names:
            return _jsonrpc_err(req_id, -32602, f"Unknown or disallowed tool: {tool_name}")
        result = _execute_tool(tool_name, raw_args or {}, workspace_mgr, audio_mgr=audio_mgr)
        return _jsonrpc_ok(req_id, result)

    if method == "resources/list":
        return _jsonrpc_ok(req_id, {"resources": MCP_RESOURCES})

    if method == "resources/read":
        uri = str(params.get("uri") or "").strip()
        if not uri:
            return _jsonrpc_err(req_id, -32602, "Invalid params: missing resource `uri`")
        try:
            res = _read_resource(uri, workspace_mgr, audio_mgr=audio_mgr)
            return _jsonrpc_ok(req_id, res)
        except KeyError as exc:
            return _jsonrpc_err(req_id, -32602, str(exc))
        except (ValueError, FileNotFoundError) as exc:
            return _jsonrpc_err(req_id, -32002, str(exc))

    return _jsonrpc_err(req_id, -32601, f"Method not found: {method}")


def handle_mcp_jsonrpc(
    payload: Any,
    workspace_mgr: Any,
    audio_mgr: Any = None,
) -> Optional[Any]:
    """Dispatches a single JSON-RPC object or batch list; returns None for pure notifications."""
    if isinstance(payload, list):
        if not payload:
            return _jsonrpc_err(None, -32600, "Invalid Request: empty batch")
        responses = []
        for item in payload:
            r = _handle_single_rpc(item, workspace_mgr, audio_mgr=audio_mgr)
            if r is not None:
                responses.append(r)
        return responses if responses else None
    return _handle_single_rpc(payload, workspace_mgr, audio_mgr=audio_mgr)


# ── Console Stdio Companion Bridge (`hearparse-mcp.exe`) ───────────────────

def _ensure_utf8_stdio() -> None:
    """Forces UTF-8 on stdin/stdout/stderr so Windows GBK pipes never corrupt Chinese JSON."""
    for stream_name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace", newline="\n")
            except Exception:
                pass


def _discover_mcp_targets(
    explicit_url: str = "",
    explicit_token: str = "",
) -> Tuple[List[str], str]:
    """Discovers candidate local `/mcp` endpoints from explicit args, `runtime.json`, and default port 8765."""
    urls: List[str] = []

    def _add(u: str) -> None:
        cleaned = str(u or "").strip().rstrip("/")
        if not cleaned:
            return
        if not cleaned.endswith("/mcp"):
            cleaned = f"{cleaned}/mcp"
        if cleaned not in urls:
            urls.append(cleaned)

    env_url = os.environ.get("HEARPARSE_MCP_URL", "").strip()
    if explicit_url.strip():
        _add(explicit_url)
    elif env_url:
        _add(env_url)
    else:
        runtime_path = get_user_data_dir() / "runtime.json"
        rt = _read_json_safe(runtime_path, {})
        if isinstance(rt, dict):
            if rt.get("url"):
                _add(str(rt["url"]))
            elif rt.get("port"):
                _add(f"http://127.0.0.1:{int(rt['port'])}/mcp")
        _add("http://127.0.0.1:8765/mcp")

    token = str(explicit_token or os.environ.get("HEARPARSE_MCP_TOKEN", "") or "").strip()
    if not token:
        cfg = _read_json_safe(get_config_file(), {})
        if isinstance(cfg, dict):
            token = str(cfg.get("mcp_auth_token") or "").strip()
    return urls, token


_LOCAL_HTTP_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _post_mcp_http(
    urls: Sequence[str],
    body_bytes: bytes,
    token: str = "",
    timeout_sec: float = 15.0,
) -> Tuple[Optional[bytes], Optional[str]]:
    """Forwards raw JSON-RPC bytes to local HearParse HTTP `/mcp`; returns `(resp_bytes, err_msg)`."""
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "Accept": "application/json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    last_err = ""
    for url in urls:
        req = urllib.request.Request(url, data=body_bytes, headers=headers, method="POST")
        try:
            with _LOCAL_HTTP_OPENER.open(req, timeout=timeout_sec) as resp:
                status = getattr(resp, "status", 200)
                data = resp.read()
                if status == 202 or not data.strip():
                    return None, None
                return data, None
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace").strip()
            except Exception:
                err_body = str(exc)
            # If server already returned a valid JSON-RPC error object (e.g. 401/403), forward it directly
            if err_body.startswith("{"):
                return err_body.encode("utf-8"), None
            return None, f"听析 MCP 端点返回 HTTP {exc.code}：{err_body or exc.reason}"
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = f"{url} ({getattr(exc, 'reason', exc)})"
            continue

    tried = "、".join(urls)
    return None, (
        f"听析 (HearParse) 本地服务未运行或端口不可达（已尝试 {tried}；{last_err}）。"
        f"请先启动听析桌面端，并确认「设置 → AI 与偏好 → 本地 MCP 接入」已开启。"
    )


def _read_exact_utf8_bytes_from_text_stream(stream: Any, byte_len: int) -> str:
    """Reads `byte_len` UTF-8 bytes from a text stream (e.g. io.StringIO) without over-reading."""
    chunks: List[str] = []
    acc_bytes = 0
    while acc_bytes < byte_len:
        ch = stream.read(1)
        if not ch:
            break
        chunks.append(ch)
        acc_bytes += len(ch.encode("utf-8"))
    return "".join(chunks)


def _read_exact_bytes(stream: Any, byte_len: int) -> bytes:
    """Reads up to `byte_len` bytes from a binary stream until satisfied or EOF."""
    chunks: List[bytes] = []
    remaining = byte_len
    while remaining > 0:
        chunk = stream.read(remaining)
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _read_stdio_message(stdin_stream: Any) -> Tuple[Optional[str], bool]:
    """Reads one MCP stdio frame (newline-delimited JSON or UTF-8 byte Content-Length framed).

    Supports both binary streams (`sys.stdin.buffer`, `io.BytesIO`) and text streams (`io.StringIO`).
    Returns `(raw_json_str, use_content_length)` or `(None, False)` immediately on EOF.
    """
    while True:
        line = stdin_stream.readline()
        if line == "" or line == b"":
            return None, False
        is_binary = isinstance(line, (bytes, bytearray))
        text_line = line.decode("utf-8", errors="replace") if is_binary else str(line)
        stripped = text_line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith("content-length:"):
            try:
                length = int(stripped.split(":", 1)[1].strip())
            except ValueError:
                continue
            if length < 0:
                continue
            # Consume remaining headers until blank line
            while True:
                hdr = stdin_stream.readline()
                if hdr == "" or hdr == b"":
                    return None, True
                hdr_text = hdr.decode("utf-8", errors="replace") if isinstance(hdr, (bytes, bytearray)) else str(hdr)
                if hdr_text.strip() == "":
                    break
            if is_binary:
                raw_body = _read_exact_bytes(stdin_stream, length)
                if not raw_body:
                    return None, True
                return raw_body.decode("utf-8", errors="replace"), True
            body = _read_exact_utf8_bytes_from_text_stream(stdin_stream, length)
            if not body:
                return None, True
            return body, True
        return stripped, False


def _write_stdio_message(stdout_stream: Any, payload_obj: Any, use_content_length: bool) -> None:
    text = json.dumps(payload_obj, ensure_ascii=False, separators=(",", ":"))
    text_bytes = text.encode("utf-8")
    is_binary = hasattr(stdout_stream, "mode") and "b" in str(getattr(stdout_stream, "mode", ""))
    if not is_binary and isinstance(stdout_stream, (io.RawIOBase, io.BufferedIOBase)):
        is_binary = True

    if use_content_length:
        header = f"Content-Length: {len(text_bytes)}\r\n\r\n"
        if is_binary:
            stdout_stream.write(header.encode("ascii") + text_bytes)
        else:
            stdout_stream.write(header + text)
    else:
        if is_binary:
            stdout_stream.write(text_bytes + b"\n")
        else:
            stdout_stream.write(text + "\n")
    stdout_stream.flush()


def run_mcp_stdio(
    argv: Optional[Sequence[str]] = None,
    *,
    stdin_stream: Any = None,
    stdout_stream: Any = None,
    forward_fn: Any = None,
) -> int:
    """Runs the UTF-8 stdio MCP bridge forwarding requests to the running local HearParse `/mcp` endpoint."""
    if stdin_stream is None and stdout_stream is None:
        _ensure_utf8_stdio()

    parser = argparse.ArgumentParser(
        prog="hearparse-mcp",
        description="HearParse local read-only MCP stdio bridge",
        add_help=True,
    )
    parser.add_argument("--url", default="", help="Override local HearParse MCP HTTP endpoint URL")
    parser.add_argument("--token", default="", help="Override optional Bearer token")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP forward timeout in seconds")
    # Accept and ignore `--stdio` flag when invoked as `python -m backend.mcp_server --stdio`
    parser.add_argument("--stdio", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(list(argv) if argv is not None else sys.argv[1:])

    inp = stdin_stream if stdin_stream is not None else getattr(sys.stdin, "buffer", sys.stdin)
    out = stdout_stream if stdout_stream is not None else getattr(sys.stdout, "buffer", sys.stdout)
    forwarder = forward_fn or _post_mcp_http

    while True:
        raw_msg, use_cl = _read_stdio_message(inp)
        if raw_msg is None:
            # Clean immediate exit on stdin EOF (zero orphan processes)
            return 0

        try:
            parsed = json.loads(raw_msg)
        except Exception as exc:
            _write_stdio_message(out, _jsonrpc_err(None, -32700, f"Parse error: {exc}"), use_cl)
            continue

        is_single_notification = (
            isinstance(parsed, dict)
            and ("id" not in parsed or str(parsed.get("method") or "").startswith("notifications/"))
        )
        req_id = parsed.get("id") if isinstance(parsed, dict) and "id" in parsed else None

        urls, token = _discover_mcp_targets(args.url, args.token)
        resp_bytes, err_msg = forwarder(urls, raw_msg.encode("utf-8"), token, args.timeout)

        if err_msg:
            if not is_single_notification:
                _write_stdio_message(out, _jsonrpc_err(req_id, -32001, err_msg), use_cl)
            continue

        if resp_bytes is None:
            continue

        try:
            resp_obj = json.loads(resp_bytes.decode("utf-8", errors="replace"))
        except Exception as exc:
            if not is_single_notification:
                _write_stdio_message(
                    out,
                    _jsonrpc_err(req_id, -32603, f"听析 MCP 端点返回了非 JSON 响应：{exc}"),
                    use_cl,
                )
            continue

        _write_stdio_message(out, resp_obj, use_cl)


if __name__ == "__main__":
    raise SystemExit(run_mcp_stdio())
