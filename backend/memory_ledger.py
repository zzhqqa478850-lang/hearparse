"""Zero-vector-DB project-level historical decision ledger for 听析 (HearParse).

Extracts confirmed requirements and rejected decisions purely via structured JSON
rules from `<workspace>/.meeting-copilot/archive/` (zero external vector DBs, zero
embedding models, zero extra LLM calls), and persists them atomically to
`<workspace>/.meeting-copilot/memory_ledger.json`.

Design guarantees:
- Strictly incremental via per-archive `(analysis_mtime_ns, meta_mtime_ns)` signatures.
- Automatically removes purged archive entries when a user deletes an archive.
- Provides lightweight bigram + identifier + module + file-stem weighted recall
  strictly bounded to <= 2,000 characters for Fast/Slow Pass prompt injection.
- Exposes an authoritative `archive_id` whitelist so `normalize_and_merge_analysis`
  can reject fabricated history references and backfill true `meeting_date`/`meeting_title`.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from backend.workspace_tools import _normalize_related_files, parse_repo_file_reference

LEDGER_SCHEMA_VERSION = 1
LEDGER_FILENAME = "memory_ledger.json"
DEFAULT_MAX_ARCHIVES = 15
DEFAULT_RECALL_MAX_ITEMS = 15
DEFAULT_RECALL_MAX_CHARS = 2000

_LEGACY_ANALYSIS_RX = re.compile(r"^(\d{8}_\d{6})_analysis\.json$")
_ARCHIVE_DATE_RX = re.compile(r"^(\d{4})(\d{2})(\d{2})_(\d{2})(\d{2})(\d{2})(?:_(.*))?$")
_ISO_DATE_RX = re.compile(r"(\d{4}-\d{2}-\d{2})")
_CJK_RUN_RX = re.compile(r"[\u4e00-\u9fff]+")
_ASCII_TOKEN_RX = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{1,36}")

_ASCII_STOPWORDS = {
    "the", "and", "for", "with", "this", "that", "from", "have", "will", "into",
    "json", "http", "https", "true", "false", "null", "none", "auto", "manual",
    "api", "app", "src", "file", "line", "code", "data", "item", "list", "type",
    "main", "test", "todo", "info", "warn", "error", "fast", "slow",
}

_CJK_STOP_BIGRAMS = {
    "这个", "那个", "我们", "你们", "他们", "可以", "应该", "需要", "进行", "一个",
    "一下", "然后", "因为", "所以", "但是", "如果", "就是", "还是", "或者", "已经",
    "目前", "现在", "这里", "那里", "没有", "不是", "这样", "那样", "大家", "觉得",
    "问题", "方案", "需求", "会议", "讨论", "决定", "确认", "一下", "一下", "一下",
}


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default: Any) -> Any:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def ledger_file_path(workspace: Path) -> Path:
    return Path(workspace).expanduser().resolve() / ".meeting-copilot" / LEDGER_FILENAME


def _derive_date_and_title(
    archive_id: str,
    meta: Dict[str, Any],
    analysis: Dict[str, Any],
) -> Tuple[str, str]:
    meeting_date = ""
    for candidate in (
        str(meta.get("archived_at") or ""),
        str(meta.get("meeting_date") or ""),
        str(analysis.get("updated_at") or ""),
    ):
        m = _ISO_DATE_RX.search(candidate)
        if m:
            meeting_date = m.group(1)
            break

    id_match = _ARCHIVE_DATE_RX.match(archive_id)
    if not meeting_date and id_match:
        meeting_date = f"{id_match.group(1)}-{id_match.group(2)}-{id_match.group(3)}"

    title = str(meta.get("title") or meta.get("meeting_title") or "").strip()
    if not title and id_match:
        suffix = (id_match.group(7) or "").strip()
        if suffix and not suffix.isdigit():
            title = suffix
        else:
            title = f"历史会议 {id_match.group(2)}-{id_match.group(3)} {id_match.group(4)}:{id_match.group(5)}"
    if not title:
        title = archive_id
    return meeting_date, title[:100]


def _discover_archives(workspace: Path, max_archives: int = DEFAULT_MAX_ARCHIVES) -> List[Dict[str, Any]]:
    """Discovers folder-based and legacy flat archives under `.meeting-copilot/archive/` (newest first)."""
    cdir = Path(workspace).expanduser().resolve() / ".meeting-copilot"
    found: Dict[str, Dict[str, Any]] = {}

    # Primary directory is `archive` (v1.2 standard); also tolerate `archives` if present
    for dir_name in ("archive", "archives"):
        adir = cdir / dir_name
        if not adir.is_dir():
            continue
        try:
            children = list(adir.iterdir())
        except OSError:
            continue

        # 1. Folder-based archives: `<archive_id>/analysis.json` (+ optional `meta.json`)
        for child in children:
            if not child.is_dir():
                continue
            aid = child.name.strip()
            if not aid or aid.startswith(".") or aid in found:
                continue
            af = child / "analysis.json"
            if not af.is_file():
                continue
            mf = child / "meta.json"
            try:
                a_mt = int(af.stat().st_mtime_ns)
                m_mt = int(mf.stat().st_mtime_ns) if mf.is_file() else 0
            except OSError:
                continue
            found[aid] = {
                "archive_id": aid,
                "analysis_path": af,
                "meta_path": mf if mf.is_file() else None,
                "analysis_mtime_ns": a_mt,
                "meta_mtime_ns": m_mt,
            }

        # 2. Legacy flat archives: `<YYYYMMDD_HHMMSS>_analysis.json`
        for child in children:
            if not child.is_file():
                continue
            m = _LEGACY_ANALYSIS_RX.match(child.name)
            if not m:
                continue
            aid = m.group(1)
            if aid in found:
                continue
            try:
                a_mt = int(child.stat().st_mtime_ns)
            except OSError:
                continue
            found[aid] = {
                "archive_id": aid,
                "analysis_path": child,
                "meta_path": None,
                "analysis_mtime_ns": a_mt,
                "meta_mtime_ns": 0,
            }

    cap = max(1, int(max_archives or DEFAULT_MAX_ARCHIVES))
    ordered_ids = sorted(found.keys(), reverse=True)[:cap]
    return [found[aid] for aid in ordered_ids]


def _extract_archive_decisions(descriptor: Dict[str, Any]) -> Tuple[str, str, List[Dict[str, Any]]]:
    """Pure JSON rule extractor turning one archived `analysis.json` into ledger decision entries."""
    aid = str(descriptor["archive_id"])
    analysis = _read_json(descriptor["analysis_path"], {})
    if not isinstance(analysis, dict):
        analysis = {}
    meta_path = descriptor.get("meta_path")
    meta = _read_json(meta_path, {}) if isinstance(meta_path, Path) else {}
    if not isinstance(meta, dict):
        meta = {}

    meeting_date, meeting_title = _derive_date_and_title(aid, meta, analysis)
    decisions: List[Dict[str, Any]] = []

    # 1. Confirmed requirements
    for idx, r in enumerate(analysis.get("confirmed_requirements") or [], 1):
        if not isinstance(r, dict):
            continue
        summary = str(r.get("content") or "").strip()
        if not summary:
            continue
        item_id = str(r.get("id") or f"r{idx}").strip() or f"r{idx}"
        module = str(r.get("module") or "通用").strip() or "通用"
        reason = str(r.get("owner_reason") or "").strip()
        related_files = _normalize_related_files(r.get("related_files"), limit=6)
        decisions.append({
            "archive_id": aid,
            "meeting_date": meeting_date,
            "meeting_title": meeting_title,
            "kind": "requirement",
            "item_id": item_id,
            "module": module,
            "summary": summary[:280],
            "reason": reason[:180],
            "related_files": related_files,
        })

    # 2. Rejected decisions
    for idx, d in enumerate(analysis.get("rejected_decisions") or [], 1):
        if not isinstance(d, dict):
            continue
        proposal = str(d.get("proposal") or d.get("title") or d.get("content") or "").strip()
        reason = str(d.get("reason") or d.get("detail") or "").strip()
        if not (proposal or reason):
            continue
        item_id = str(d.get("id") or f"d{idx}").strip() or f"d{idx}"
        module = str(d.get("module") or "").strip()
        related_files = _normalize_related_files(d.get("related_files"), limit=6)
        decisions.append({
            "archive_id": aid,
            "meeting_date": meeting_date,
            "meeting_title": meeting_title,
            "kind": "rejected",
            "item_id": item_id,
            "module": module,
            "summary": (proposal or reason[:80])[:280],
            "reason": reason[:280],
            "related_files": related_files,
        })

    return meeting_date, meeting_title, decisions


def empty_ledger() -> Dict[str, Any]:
    return {
        "schema_version": LEDGER_SCHEMA_VERSION,
        "updated_at": "",
        "source_archive_count": 0,
        "archives": [],
        "decisions": [],
        "_archive_mtimes": {},
    }


def _is_valid_ledger(data: Any) -> bool:
    return (
        isinstance(data, dict)
        and int(data.get("schema_version") or 0) == LEDGER_SCHEMA_VERSION
        and isinstance(data.get("decisions"), list)
    )


def sync_memory_ledger(
    workspace: Path,
    *,
    max_archives: int = DEFAULT_MAX_ARCHIVES,
    force_rebuild: bool = False,
) -> Dict[str, Any]:
    """Incrementally synchronizes `<workspace>/.meeting-copilot/memory_ledger.json` from archives.

    - Reuses cached decisions for unchanged archives based on `(analysis_mtime_ns, meta_mtime_ns)`.
    - Automatically purges decisions belonging to deleted archives or archives beyond `max_archives`.
    - Zero LLM calls and zero vector database dependencies.
    """
    ws = Path(workspace).expanduser().resolve()
    lp = ledger_file_path(ws)
    if not ws.is_dir():
        return empty_ledger()

    prev = None if force_rebuild else _read_json(lp, None)
    if not _is_valid_ledger(prev):
        prev = None

    prev_mtimes: Dict[str, List[int]] = (
        dict(prev.get("_archive_mtimes") or {}) if isinstance(prev, dict) else {}
    )
    prev_by_aid: Dict[str, List[Dict[str, Any]]] = {}
    prev_arch_meta: Dict[str, Dict[str, Any]] = {}
    if isinstance(prev, dict):
        for dec in prev.get("decisions") or []:
            if isinstance(dec, dict) and dec.get("archive_id"):
                prev_by_aid.setdefault(str(dec["archive_id"]), []).append(dec)
        for am in prev.get("archives") or []:
            if isinstance(am, dict) and am.get("archive_id"):
                prev_arch_meta[str(am["archive_id"])] = am

    discovered = _discover_archives(ws, max_archives=max_archives)
    next_mtimes: Dict[str, List[int]] = {}
    next_archives: List[Dict[str, Any]] = []
    next_decisions: List[Dict[str, Any]] = []
    changed = force_rebuild or (prev is None)

    for desc in discovered:
        aid = desc["archive_id"]
        sig = [int(desc["analysis_mtime_ns"]), int(desc["meta_mtime_ns"])]
        next_mtimes[aid] = sig

        if prev is not None and prev_mtimes.get(aid) == sig and aid in prev_arch_meta:
            arch_decs = list(prev_by_aid.get(aid) or [])
            next_archives.append(dict(prev_arch_meta[aid]))
            next_decisions.extend(arch_decs)
            continue

        changed = True
        meeting_date, meeting_title, arch_decs = _extract_archive_decisions(desc)
        req_cnt = sum(1 for d in arch_decs if d.get("kind") == "requirement")
        rej_cnt = sum(1 for d in arch_decs if d.get("kind") == "rejected")
        next_archives.append({
            "archive_id": aid,
            "meeting_date": meeting_date,
            "meeting_title": meeting_title,
            "requirement_count": req_cnt,
            "rejected_count": rej_cnt,
        })
        next_decisions.extend(arch_decs)

    if prev is not None and set(prev_mtimes.keys()) != set(next_mtimes.keys()):
        changed = True

    now_str = _now_iso()
    payload: Dict[str, Any] = {
        "schema_version": LEDGER_SCHEMA_VERSION,
        "updated_at": now_str if changed else str((prev or {}).get("updated_at") or now_str),
        "source_archive_count": len(discovered),
        "archives": next_archives,
        "decisions": next_decisions,
        "_archive_mtimes": next_mtimes,
    }

    if changed or not lp.is_file():
        try:
            _atomic_write_json(lp, payload)
        except OSError:
            pass

    return payload


def remove_archive_from_ledger(
    workspace: Path,
    archive_id: str,
    *,
    max_archives: int = DEFAULT_MAX_ARCHIVES,
) -> Dict[str, Any]:
    """Removes a deleted archive's entries and re-syncs `memory_ledger.json` atomically."""
    aid = str(archive_id or "").strip()
    ws = Path(workspace).expanduser().resolve()
    lp = ledger_file_path(ws)

    # First immediately strip from any cached file on disk (even if caller calls before/after unlink)
    prev = _read_json(lp, None)
    if _is_valid_ledger(prev) and aid:
        prev["decisions"] = [d for d in (prev.get("decisions") or []) if str(d.get("archive_id") or "") != aid]
        prev["archives"] = [a for a in (prev.get("archives") or []) if str(a.get("archive_id") or "") != aid]
        mtimes = dict(prev.get("_archive_mtimes") or {})
        mtimes.pop(aid, None)
        prev["_archive_mtimes"] = mtimes
        prev["source_archive_count"] = len(prev["archives"])
        prev["updated_at"] = _now_iso()
        try:
            _atomic_write_json(lp, prev)
        except OSError:
            pass

    return sync_memory_ledger(ws, max_archives=max_archives, force_rebuild=False)


def load_memory_ledger(
    workspace: Path,
    *,
    auto_sync: bool = True,
    max_archives: int = DEFAULT_MAX_ARCHIVES,
) -> Dict[str, Any]:
    """Loads `memory_ledger.json`, incrementally syncing if missing, stale, or outdated schema."""
    ws = Path(workspace).expanduser().resolve()
    if not ws.is_dir():
        return empty_ledger()
    lp = ledger_file_path(ws)
    data = _read_json(lp, None)
    if not _is_valid_ledger(data):
        return sync_memory_ledger(ws, max_archives=max_archives, force_rebuild=True) if auto_sync else empty_ledger()
    if auto_sync:
        return sync_memory_ledger(ws, max_archives=max_archives, force_rebuild=False)
    return data


def build_archive_whitelist(ledger: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Builds an authoritative `{archive_id: {meeting_date, meeting_title, decisions}}` lookup table."""
    whitelist: Dict[str, Dict[str, Any]] = {}
    if not isinstance(ledger, dict):
        return whitelist

    for am in ledger.get("archives") or []:
        if not isinstance(am, dict):
            continue
        aid = str(am.get("archive_id") or "").strip()
        if not aid:
            continue
        whitelist[aid] = {
            "archive_id": aid,
            "meeting_date": str(am.get("meeting_date") or "").strip(),
            "meeting_title": str(am.get("meeting_title") or "").strip() or aid,
            "decisions": [],
        }

    for dec in ledger.get("decisions") or []:
        if not isinstance(dec, dict):
            continue
        aid = str(dec.get("archive_id") or "").strip()
        if not aid:
            continue
        entry = whitelist.get(aid)
        if entry is None:
            entry = {
                "archive_id": aid,
                "meeting_date": str(dec.get("meeting_date") or "").strip(),
                "meeting_title": str(dec.get("meeting_title") or "").strip() or aid,
                "decisions": [],
            }
            whitelist[aid] = entry
        else:
            if not entry["meeting_date"] and dec.get("meeting_date"):
                entry["meeting_date"] = str(dec.get("meeting_date") or "").strip()
            if (not entry["meeting_title"] or entry["meeting_title"] == aid) and dec.get("meeting_title"):
                entry["meeting_title"] = str(dec.get("meeting_title") or "").strip()
        entry["decisions"].append(dec)

    return whitelist


def get_ledger_archive_detail(ledger: Dict[str, Any], archive_id: str) -> Optional[Dict[str, Any]]:
    """Returns full stored conclusions & rejected proposals for a single `archive_id`."""
    aid = str(archive_id or "").strip()
    if not aid:
        return None
    wl = build_archive_whitelist(ledger)
    info = wl.get(aid)
    if not info:
        return None
    decs = list(info.get("decisions") or [])
    return {
        "archive_id": aid,
        "meeting_date": info.get("meeting_date") or "",
        "meeting_title": info.get("meeting_title") or aid,
        "requirements": [d for d in decs if d.get("kind") == "requirement"],
        "rejected": [d for d in decs if d.get("kind") == "rejected"],
        "decisions": decs,
    }


def get_ledger_summary_view(
    ledger: Dict[str, Any],
    *,
    archive_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Returns a public API view of `memory_ledger.json` (hiding internal mtime caches)."""
    decs = [d for d in (ledger.get("decisions") or []) if isinstance(d, dict)]
    archives = [a for a in (ledger.get("archives") or []) if isinstance(a, dict)]
    req_count = sum(1 for d in decs if d.get("kind") == "requirement")
    rej_count = sum(1 for d in decs if d.get("kind") == "rejected")
    view: Dict[str, Any] = {
        "schema_version": int(ledger.get("schema_version") or LEDGER_SCHEMA_VERSION),
        "updated_at": str(ledger.get("updated_at") or ""),
        "source_archive_count": int(ledger.get("source_archive_count") or len(archives)),
        "decision_count": len(decs),
        "requirement_count": req_count,
        "rejected_count": rej_count,
        "archives": archives,
        "decisions": decs,
    }
    if archive_id:
        aid = str(archive_id).strip()
        detail = get_ledger_archive_detail(ledger, aid)
        view["archive_id"] = aid
        view["detail"] = detail
        view["decisions"] = list(detail["decisions"]) if detail else []
    return view


# ── Lightweight Weighted Recall (Zero Vector DB / Zero Embeddings) ──────────

def _extract_cjk_bigrams(text: str) -> Set[str]:
    out: Set[str] = set()
    for run in _CJK_RUN_RX.findall(text or ""):
        n = len(run)
        if n < 2:
            continue
        for i in range(n - 1):
            bg = run[i : i + 2]
            if bg not in _CJK_STOP_BIGRAMS:
                out.add(bg)
    return out


def _extract_ascii_tokens(text: str) -> Set[str]:
    out: Set[str] = set()
    for raw in _ASCII_TOKEN_RX.findall(text or ""):
        tok = raw.lower().strip("._-")
        if len(tok) < 2 or tok in _ASCII_STOPWORDS:
            continue
        out.add(tok)
        # Also split snake_case / kebab-case / dot paths into sub-tokens
        for part in re.split(r"[._/-]+", tok):
            if len(part) >= 3 and part not in _ASCII_STOPWORDS:
                out.add(part)
    return out


def _extract_file_stems(files: Sequence[str]) -> Set[str]:
    stems: Set[str] = set()
    for f in files or ():
        _, rel, _, _ = parse_repo_file_reference(str(f or ""))
        rel_clean = rel.replace("\\", "/").strip().lower()
        if not rel_clean:
            continue
        stems.add(rel_clean)
        base = rel_clean.rsplit("/", 1)[-1]
        if base:
            stems.add(base)
            stem = base.rsplit(".", 1)[0]
            if len(stem) >= 3:
                stems.add(stem)
    return stems


def format_history_prompt_block(
    decisions: Sequence[Dict[str, Any]],
    *,
    max_chars: int = DEFAULT_RECALL_MAX_CHARS,
) -> str:
    """Formats recalled historical decisions into a compact prompt block strictly <= `max_chars`."""
    if not decisions:
        return ""
    header = (
        "## 历史会议已定结论与已否决方案\n"
        "以下为当前工作区真实历史归档记录；若当前讨论推翻往期拍板或重提已否决方案，"
        "请在 `code_conflicts` 中输出 `conflict_type`（`history_decision` 或 `history_rejected`）"
        "及对应的 `history_ref`（必须原样填写下方真实的 `archive_id`）："
    )
    lines: List[str] = [header]
    used = len(header)
    cap = max(300, int(max_chars or DEFAULT_RECALL_MAX_CHARS))

    def _one_line(val: Any, limit: int) -> str:
        return re.sub(r"\s+", " ", str(val or "")).strip()[:limit]

    for dec in decisions:
        kind = str(dec.get("kind") or "requirement")
        kind_tag = "已否决方案" if kind == "rejected" else "已定结论"
        aid = _one_line(dec.get("archive_id"), 80)
        mdate = _one_line(dec.get("meeting_date"), 24)
        mtitle = _one_line(dec.get("meeting_title"), 80)
        mod = _one_line(dec.get("module"), 40)
        summary = _one_line(dec.get("summary"), 140)
        reason = _one_line(dec.get("reason"), 90)
        files = [_one_line(f, 80) for f in (dec.get("related_files") or []) if _one_line(f, 80)][:2]

        mod_part = f"[{mod}] " if mod and mod != "通用" else ""
        reason_part = f"｜原因：{reason}" if reason else ""
        file_part = f"｜文件：{', '.join(files)}" if files else ""
        row = f"- [{kind_tag}] archive_id=`{aid}` ({mdate} · {mtitle}) {mod_part}{summary}{reason_part}{file_part}"

        if used + 1 + len(row) > cap:
            break
        lines.append(row)
        used += 1 + len(row)

    return "\n".join(lines) if len(lines) > 1 else ""


def recall_relevant_decisions(
    ledger: Optional[Dict[str, Any]],
    *,
    transcript_text: str = "",
    active_modules: Sequence[str] = (),
    related_files: Sequence[str] = (),
    max_items: int = DEFAULT_RECALL_MAX_ITEMS,
    max_chars: int = DEFAULT_RECALL_MAX_CHARS,
) -> Tuple[List[Dict[str, Any]], str]:
    """Selects top relevant historical decisions via weighted keyword/bigram/file overlap.

    Returns `(selected_decisions, formatted_prompt_block)` with `len(prompt_block) <= max_chars`.
    """
    if not isinstance(ledger, dict):
        return [], ""
    decisions = [d for d in (ledger.get("decisions") or []) if isinstance(d, dict) and d.get("archive_id")]
    if not decisions:
        return [], ""

    q_bigrams = _extract_cjk_bigrams(transcript_text)
    q_ascii = _extract_ascii_tokens(transcript_text)
    q_modules = {str(m).strip().lower() for m in (active_modules or ()) if str(m).strip() and str(m).strip() != "通用"}
    for m in q_modules:
        q_bigrams |= _extract_cjk_bigrams(m)
        q_ascii |= _extract_ascii_tokens(m)
    q_files = _extract_file_stems(related_files)

    # Order archives newest-first for subtle recency tie-breaking
    archive_order: Dict[str, int] = {}
    for idx, am in enumerate(ledger.get("archives") or []):
        if isinstance(am, dict) and am.get("archive_id"):
            archive_order[str(am["archive_id"])] = idx

    has_query = bool(q_bigrams or q_ascii or q_modules or q_files)
    scored: List[Tuple[float, int, Dict[str, Any]]] = []

    for idx, dec in enumerate(decisions):
        aid = str(dec.get("archive_id") or "")
        rec_rank = archive_order.get(aid, idx)
        recency_tie = max(0.0, 0.25 - rec_rank * 0.015)

        if not has_query:
            # Empty query (e.g. full review): prioritize recent rejected & confirmed items slightly
            base_score = (1.2 if dec.get("kind") == "rejected" else 1.0) + recency_tie
            scored.append((base_score, rec_rank, dec))
            continue

        score = 0.0
        dec_files = _extract_file_stems(dec.get("related_files") or ())
        file_hits = len(q_files & dec_files)
        if file_hits:
            score += 5.0 * min(3, file_hits)

        dec_mod = str(dec.get("module") or "").strip().lower()
        if dec_mod and dec_mod != "通用":
            if dec_mod in q_modules or any(dec_mod in qm or qm in dec_mod for qm in q_modules):
                score += 3.5
            elif dec_mod in (transcript_text or "").lower():
                score += 3.0

        haystack = " ".join([
            str(dec.get("module") or ""),
            str(dec.get("summary") or ""),
            str(dec.get("reason") or ""),
            str(dec.get("meeting_title") or ""),
            " ".join(str(f) for f in (dec.get("related_files") or [])),
        ])
        dec_ascii = _extract_ascii_tokens(haystack)
        ascii_hits = len(q_ascii & dec_ascii)
        if ascii_hits:
            score += 2.4 * min(5, ascii_hits)

        dec_bigrams = _extract_cjk_bigrams(haystack)
        bg_hits = len(q_bigrams & dec_bigrams)
        if bg_hits:
            score += 1.6 * min(8, bg_hits)

        if score > 0:
            if dec.get("kind") == "rejected":
                score += 0.35
            score += recency_tie
            scored.append((score, rec_rank, dec))

    if not scored:
        return [], ""

    scored.sort(key=lambda t: (-t[0], t[1]))
    picked = [item[2] for item in scored[: max(1, int(max_items or DEFAULT_RECALL_MAX_ITEMS))]]
    block = format_history_prompt_block(picked, max_chars=max_chars)
    if not block:
        return [], ""

    # Trim picked list to match what actually fit within `max_chars`
    fitted_count = max(0, len(block.splitlines()) - 2)
    return picked[:fitted_count], block
