from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.memory_ledger import (
    DEFAULT_MAX_ARCHIVES,
    empty_ledger,
    get_ledger_summary_view,
    load_memory_ledger,
    remove_archive_from_ledger,
    sync_memory_ledger,
)
from backend.paths import get_bundle_dir, get_config_file, get_user_data_dir
from backend.repo_indexer import (
    MULTI_REPO_HOTWORDS_LIMIT,
    RepoIndexer,
    build_index_status_view,
    get_cached_linked_repo_statuses,
    sync_multi_repo_index,
)
from backend.workspace_tools import (
    _extract_line_bounds,
    _normalize_related_files,
    format_offset_mmss,
    item_fingerprint,
    render_prd_markdown,
    sanitize_repo_alias,
    scan_workspace_hotword_candidates,
    validate_repo_alias,
    write_analysis_and_prd,
)

REPO_MAP_TTL_SEC = 300.0
MAX_LINKED_REPOS = 10
_MAX_HOTWORD_LEN = 48
_HOTWORD_SPLIT_RE = re.compile(r"[\r\n,，、;；]+")
_PUNCT_STRIP_RE = re.compile(r"[\s，。！？、,.!?;；:：~～…·—\-_（）()\[\]【】\"'“”‘’「」『』《》<>]+")
_ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9_/-]{2,}")

_HIGH_SIGNAL_KEYWORDS = (
    "不行", "不要", "不做", "不用", "砍掉", "去掉", "取消", "放弃", "否决", "推翻",
    "先不", "暂缓", "延期", "改用", "换成", "同意", "通过", "拍板", "确认", "确定",
    "就这么定", "定了", "没问题", "我来做", "我负责", "我跟进", "我来处理", "有问题",
    "报错", "冲突", "上线", "发版", "兼容", "回滚", "接口", "字段", "表结构",
)

_ASCII_FILLER_WORDS = {
    "ok", "okay", "yes", "yeah", "yep", "yup", "sure", "hi", "hey", "hello",
    "bye", "byebye", "thanks", "thank", "you", "thx", "ty", "got", "it",
    "ha", "haha", "hahaha", "hehe", "um", "umm", "uh", "uhh", "ah", "oh",
    "hm", "hmm", "hmmm", "yo", "test", "testing", "well", "right",
}

_FILLER_EXACT = {
    "嗯", "嗯嗯", "嗯嗯嗯", "恩", "恩恩", "啊", "啊啊", "哦", "哦哦", "噢", "噢噢",
    "呃", "呃呃", "额", "额额", "诶", "哎", "唉", "嘿", "哈", "哈哈", "哈哈哈",
    "哈哈哈哈", "呵呵", "嘿嘿", "嘶", "唔", "嘛", "呀", "哇",
    "好", "好的", "好好", "好好好", "好嘞", "好哒", "好呀", "行", "行行", "行吧",
    "对", "对对", "对对对", "对的", "是对的", "是", "是的", "是的是的", "没错",
    "收到", "了解", "明白", "知道了", "懂了", "了解了解", "收到收到",
    "谢谢", "谢谢啊", "多谢", "感谢", "辛苦", "辛苦了", "麻烦了",
    "不好意思", "抱歉", "没事", "没事儿", "没关系", "不客气",
    "稍等", "稍等一下", "等一下", "等会", "等会儿", "我看看", "我看一下",
    "喂", "喂喂", "喂喂喂", "你好", "您好", "大家好", "哈喽",
    "早", "早上好", "上午好", "下午好", "晚上好", "拜拜", "再见", "回头聊", "先这样",
    "ok", "okay", "yes", "yeah", "yep", "yup", "sure", "gotit",
    "thanks", "thankyou", "thx", "hi", "hey", "hello", "bye", "byebye",
}

_PHATIC_REGEXES = (
    re.compile(r"^[嗯恩啊哦噢呃额哈呵嘿诶哎嘶唔呀哇]+$"),
    re.compile(r"^(?:喂+)?(?:大家|你|你们)?(?:现在)?(?:能|可以)?(?:听到|听见|听得见|听得到)(?:我|我说话|我的声音|我这边)?(?:吗|么)$"),
    re.compile(r"^(?:有声音|能看到屏幕|看得到屏幕|能看见屏幕|屏幕能看到|看得清|清楚)(?:吗|么)$"),
    re.compile(r"^(?:声音|网络|麦)?(?:有点|太)?(?:小|卡|卡顿|断断续续|听不清|听不太清)(?:了|啊|呀)?$"),
    re.compile(r"^(?:ha|he|um|uh|hm)+$", re.IGNORECASE),
)

_SINGLE_CHAR_KEEP = {"不", "否", "停", "删", "改", "加"}


def _workspace_config_key(workspace: Path | str) -> str:
    return os.path.normcase(str(Path(workspace).expanduser().resolve()))


def parse_hotwords(raw: Any, limit: int = 80) -> List[str]:
    """Parses manual hotwords from a list or delimited string, preserving spaces inside phrases."""
    if raw is None:
        return []
    if isinstance(raw, str):
        items = _HOTWORD_SPLIT_RE.split(raw)
    elif isinstance(raw, list):
        items = []
        for entry in raw:
            if isinstance(entry, str):
                items.extend(_HOTWORD_SPLIT_RE.split(entry))
    else:
        return []

    out: List[str] = []
    seen_lower: set[str] = set()
    for item in items:
        term = re.sub(r"\s+", " ", item.strip().strip("`\"'“”‘’"))
        if not term:
            continue
        if len(term) > _MAX_HOTWORD_LEN:
            term = term[:_MAX_HOTWORD_LEN].rstrip()
        low = term.lower()
        if low in seen_lower:
            continue
        seen_lower.add(low)
        out.append(term)
        if len(out) >= limit:
            break
    return out


def is_low_signal_utterance(text: str, source: str = "asr") -> bool:
    """Returns True for standalone fillers, greetings, and mic checks that should not trigger AI runs.

    Decision and negation cues (e.g. 同意/没问题/不行/砍掉/我来做/no) are intentionally retained.
    Manual user notes always bypass this gate.
    """
    if source != "asr":
        return False
    raw = (text or "").strip()
    if not raw:
        return True
    norm = _PUNCT_STRIP_RE.sub("", raw)
    if not norm:
        return True
    low = norm.lower()

    if any(kw in norm for kw in _HIGH_SIGNAL_KEYWORDS):
        return False
    for tok in _ASCII_TOKEN_RE.findall(raw):
        if tok.lower() not in _ASCII_FILLER_WORDS:
            return False
    if low in _FILLER_EXACT:
        return True
    if any(rx.fullmatch(norm) for rx in _PHATIC_REGEXES):
        return True
    if len(norm) == 1 and norm not in _SINGLE_CHAR_KEEP:
        return True
    return False

COPILOT_DIR_NAME = ".meeting-copilot"
APP_ROOT = get_bundle_dir()
DATA_DIR = get_user_data_dir()
CONFIG_FILE = get_config_file()
PROFILE_BLOCK_RE = re.compile(
    r"<!-- HEARPARSE_PROFILE_START -->.*?<!-- HEARPARSE_PROFILE_END -->",
    re.DOTALL,
)


def _parse_aliases(raw: str) -> List[str]:
    parts = re.split(r"[,，、;；/\s]+", (raw or "").strip())
    seen = set()
    result: List[str] = []
    for p in parts:
        p = p.strip()
        if p and p not in seen:
            seen.add(p)
            result.append(p)
    return result


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _atomic_write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


class WorkspaceSyncManager:
    """Manages the selected workspace's .meeting-copilot directory and live files."""

    def __init__(self, data_dir: Optional[Path] = None) -> None:
        self._data_dir = Path(data_dir).resolve() if data_dir is not None else get_user_data_dir()
        self._config_file = self._data_dir / "config.json"
        self._data_dir.mkdir(parents=True, exist_ok=True)
        self.config = self._load_config()
        self.current_workspace: Optional[Path] = None
        self.entry_counter: int = 0
        self.auto_trigger_enabled: bool = bool(self.config.get("auto_trigger_enabled", True))
        self.auto_trigger_min_entries: int = 3
        self.auto_trigger_interval_sec: int = 25
        self._entries_since_trigger: int = 0
        self._filtered_entries_since_trigger: int = 0
        self._last_trigger_ts: float = 0.0
        self._cache_lock = threading.Lock()
        self._analysis_write_lock = threading.Lock()
        self._rec_lock = threading.Lock()
        self._rec_base_sec: float = 0.0
        self._rec_started_monotonic: Optional[float] = None
        self._repo_map_cache: Dict[str, Dict[str, Any]] = {}
        self._repo_map_inflight: set[str] = set()
        self._candidates_cache: Dict[str, List[str]] = {}

        saved = self.config.get("current_workspace")
        if saved and Path(saved).is_dir():
            self.select_workspace(saved)

    def _load_config(self) -> Dict[str, Any]:
        cfg = _read_json(
            self._config_file,
            {
                "current_workspace": "",
                "recent_workspaces": [],
                "asr_engine": "sherpa-onnx",
                "local_model": "sensevoice",
                "use_hf_mirror": True,
                "auto_trigger_enabled": True,
                "my_name": "",
                "my_aliases": "",
                "my_role": "",
                "ai_mode": "auto",
                "ai_auto_connect": True,
                "ai_cli_provider": "auto",
                "ai_cli_model": "",
                "ai_cli_custom_cmd": "",
                "ai_api_preset": "deepseek",
                "ai_api_base_url": "https://api.deepseek.com/v1",
                "ai_api_key": "",
                "ai_api_model": "deepseek-chat",
                "ai_api_fast_model": "",
                "ai_api_enable_tools": True,
                "ai_dual_pass_enabled": True,
                "memory_ledger_enabled": True,
                "mcp_enabled": True,
                "mcp_auth_token": "",
                "preferred_ide": "vscode",
                "custom_ide_cmd": "",
                "quick_hotkey": "Ctrl+Alt+L",
                "prompt_on_stop": True,
                "telemetry_enabled": True,
                "telemetry_install_id": "",
                "telemetry_last_ping_date": "",
                "telemetry_last_meeting_date": "",
                "dismissed_update_version": "",
                "workspace_hotwords": {},
                "workspace_hotwords_muted": {},
                "workspace_linked_repos": {},
            },
        )
        # Migrate legacy faster-whisper config automatically
        if cfg.get("asr_engine") not in ("sherpa-onnx", "gemini"):
            cfg["asr_engine"] = "sherpa-onnx"
        if cfg.get("local_model") not in ("sensevoice", "firered"):
            cfg["local_model"] = "sensevoice"
        cfg.pop("whisper_model", None)
        if "use_hf_mirror" not in cfg:
            cfg["use_hf_mirror"] = True
        cfg.setdefault("my_name", "")
        cfg.setdefault("my_aliases", "")
        cfg.setdefault("my_role", "")
        if cfg.get("ai_mode") not in ("auto", "cli", "api", "manual"):
            cfg["ai_mode"] = "auto"
        cfg.setdefault("ai_auto_connect", True)
        if cfg.get("ai_cli_provider") not in ("auto", "agy", "claude", "codex", "gemini", "custom"):
            cfg["ai_cli_provider"] = "auto"
        cfg.setdefault("ai_cli_model", "")
        cfg.setdefault("ai_cli_custom_cmd", "")
        cfg.setdefault("ai_api_preset", "deepseek")
        cfg.setdefault("ai_api_base_url", "https://api.deepseek.com/v1")
        cfg.setdefault("ai_api_key", "")
        cfg.setdefault("ai_api_model", "deepseek-chat")
        cfg.setdefault("ai_api_fast_model", "")
        cfg.setdefault("ai_api_enable_tools", True)
        cfg.setdefault("ai_dual_pass_enabled", True)
        cfg.setdefault("memory_ledger_enabled", True)
        cfg.setdefault("mcp_enabled", True)
        cfg.setdefault("mcp_auth_token", "")
        if cfg.get("preferred_ide") not in ("vscode", "cursor", "windsurf", "idea", "pycharm", "auto", "custom"):
            cfg["preferred_ide"] = "vscode"
        cfg.setdefault("custom_ide_cmd", "")
        cfg.setdefault("quick_hotkey", "Ctrl+Alt+L")
        cfg.setdefault("prompt_on_stop", True)
        cfg.setdefault("telemetry_enabled", True)
        cfg.setdefault("telemetry_install_id", "")
        cfg.setdefault("telemetry_last_ping_date", "")
        cfg.setdefault("telemetry_last_meeting_date", "")
        cfg.setdefault("dismissed_update_version", "")
        if not isinstance(cfg.get("workspace_hotwords"), dict):
            cfg["workspace_hotwords"] = {}
        if not isinstance(cfg.get("workspace_hotwords_muted"), dict):
            cfg["workspace_hotwords_muted"] = {}
        if not isinstance(cfg.get("workspace_linked_repos"), dict):
            cfg["workspace_linked_repos"] = {}
        return cfg

    # ── Per-Workspace Hotwords & Persistent Incremental Repo Index ─────────
    def _resolve_workspace(self, workspace: Optional[Path] = None) -> Optional[Path]:
        ws = workspace if workspace is not None else self.current_workspace
        if not ws:
            return None
        try:
            return Path(ws).expanduser().resolve()
        except OSError:
            return None

    def _compute_and_store_index(
        self,
        ws: Path,
        key: str,
        *,
        force_rebuild: bool = False,
    ) -> Tuple[Dict[str, Any], List[str]]:
        linked = self.get_linked_repos(ws)
        raw_index = sync_multi_repo_index(ws, linked, force_rebuild=force_rebuild)
        status_view = build_index_status_view(raw_index)
        summary_text = str(raw_index.get("summary_text") or "")
        auto_hotwords = list(raw_index.get("hotwords_auto") or [])
        repo_map = {**status_view, "text": summary_text}
        entry = {**repo_map, "_monotonic_ts": time.monotonic()}
        with self._cache_lock:
            self._repo_map_cache[key] = entry
            self._candidates_cache[key] = auto_hotwords
        return repo_map, auto_hotwords

    # ── Per-Workspace Linked Read-Only Repositories (Multi-Repo v1.3) ──────
    def _invalidate_index_cache(self, key: str) -> None:
        with self._cache_lock:
            self._repo_map_cache.pop(key, None)
            self._candidates_cache.pop(key, None)

    def _get_raw_linked_repos_for_key(self, key: str) -> List[Dict[str, Any]]:
        lr_map = self.config.get("workspace_linked_repos")
        if not isinstance(lr_map, dict):
            return []
        raw_list: Any = None
        if key in lr_map:
            raw_list = lr_map[key]
        else:
            for raw_k, raw_v in lr_map.items():
                try:
                    if _workspace_config_key(raw_k) == key:
                        raw_list = raw_v
                        break
                except OSError:
                    continue
        if not isinstance(raw_list, list):
            return []

        out: List[Dict[str, Any]] = []
        seen_paths: set[str] = {key}
        seen_aliases: set[str] = set()
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            raw_path = str(item.get("path") or "").strip()
            raw_alias = str(item.get("alias") or "").strip()
            if not raw_path:
                continue
            try:
                resolved = Path(raw_path).expanduser().resolve()
                p_key = _workspace_config_key(resolved)
                alias = validate_repo_alias(raw_alias) if raw_alias else sanitize_repo_alias(resolved.name)
            except (ValueError, OSError):
                continue
            if p_key in seen_paths or alias.lower() in seen_aliases:
                continue
            seen_paths.add(p_key)
            seen_aliases.add(alias.lower())
            out.append({
                "alias": alias,
                "path": str(resolved),
                "enabled": bool(item.get("enabled", True)),
            })
            if len(out) >= MAX_LINKED_REPOS:
                break
        return out

    def _set_linked_repos_for_key(self, key: str, items: List[Dict[str, Any]]) -> None:
        lr_map = self.config.get("workspace_linked_repos")
        if not isinstance(lr_map, dict):
            lr_map = {}
        for existing_k in [k for k in list(lr_map.keys()) if k != key]:
            try:
                if _workspace_config_key(existing_k) == key:
                    lr_map.pop(existing_k, None)
            except OSError:
                pass
        if items:
            lr_map[key] = items
        else:
            lr_map.pop(key, None)
        self.config["workspace_linked_repos"] = lr_map

    def _validate_linked_repos_list(
        self,
        main_ws: Path,
        raw_repos: Any,
        *,
        require_existing: bool = True,
    ) -> List[Dict[str, Any]]:
        if not isinstance(raw_repos, list):
            raise ValueError("关联仓库列表格式无效")
        if len(raw_repos) > MAX_LINKED_REPOS:
            raise ValueError(f"最多允许绑定 {MAX_LINKED_REPOS} 个关联只读仓库")

        main_key = _workspace_config_key(main_ws)
        seen_paths: set[str] = set()
        seen_aliases: set[str] = set()
        cleaned: List[Dict[str, Any]] = []

        for entry in raw_repos:
            if not isinstance(entry, dict):
                raise ValueError("关联仓库条目格式无效")
            raw_path = str(entry.get("path") or "").strip()
            if not raw_path:
                raise ValueError("关联仓库路径不能为空")
            try:
                resolved = Path(raw_path).expanduser().resolve()
            except OSError as exc:
                raise ValueError(f"关联仓库路径无效: {raw_path}") from exc

            enabled = bool(entry.get("enabled", True))
            if require_existing and enabled and not resolved.is_dir():
                raise ValueError(f"关联仓库目录不存在: {resolved}")

            repo_key = _workspace_config_key(resolved)
            if repo_key == main_key:
                raise ValueError("不能将当前主工作区自身添加为关联只读仓库")
            if repo_key in seen_paths:
                raise ValueError(f"不能重复添加相同路径的关联仓库: {resolved}")
            seen_paths.add(repo_key)

            raw_alias = str(entry.get("alias") or "").strip()
            if raw_alias:
                alias = validate_repo_alias(raw_alias)
            else:
                base_alias = sanitize_repo_alias(resolved.name)
                alias = base_alias
                suffix = 2
                while alias.lower() in seen_aliases:
                    alias = f"{base_alias[:36]}-{suffix}"
                    suffix += 1

            if alias.lower() in seen_aliases:
                raise ValueError(f"仓库别名 `{alias}` 重复，请使用不同的别名")
            seen_aliases.add(alias.lower())

            cleaned.append({
                "alias": alias,
                "path": str(resolved),
                "enabled": enabled,
            })

        return cleaned

    def get_linked_repos(self, workspace: Optional[Path] = None) -> List[Dict[str, Any]]:
        ws = self._resolve_workspace(workspace)
        if not ws:
            return []
        return self._get_raw_linked_repos_for_key(_workspace_config_key(ws))

    def get_linked_repos_with_status(self, workspace: Optional[Path] = None) -> List[Dict[str, Any]]:
        ws = self._resolve_workspace(workspace)
        if not ws:
            return []
        configured = self.get_linked_repos(ws)
        if not configured:
            return []
        key = _workspace_config_key(ws)
        with self._cache_lock:
            cached = self._repo_map_cache.get(key)
        cached_list = (cached or {}).get("linked_repos") if isinstance(cached, dict) else None
        if isinstance(cached_list, list) and len(cached_list) == len(configured):
            by_alias = {str(x.get("alias") or ""): x for x in cached_list if isinstance(x, dict)}
            if all(
                c["alias"] in by_alias
                and bool(by_alias[c["alias"]].get("enabled")) == bool(c["enabled"])
                and _workspace_config_key(by_alias[c["alias"]].get("path") or "") == _workspace_config_key(c["path"])
                for c in configured
            ):
                return [dict(by_alias[c["alias"]]) for c in configured]
        return get_cached_linked_repo_statuses(ws, configured)

    def set_linked_repos(
        self,
        repos: List[Dict[str, Any]],
        workspace: Optional[Path] = None,
        *,
        require_existing: bool = True,
    ) -> List[Dict[str, Any]]:
        ws = self._resolve_workspace(workspace)
        if not ws:
            raise ValueError("请先选择一个项目工作区")
        key = _workspace_config_key(ws)
        cleaned = self._validate_linked_repos_list(ws, repos, require_existing=require_existing)
        self._set_linked_repos_for_key(key, cleaned)
        self.save_config()
        self._invalidate_index_cache(key)
        return cleaned

    def add_linked_repo(
        self,
        path: str,
        alias: str = "",
        enabled: bool = True,
        workspace: Optional[Path] = None,
    ) -> List[Dict[str, Any]]:
        ws = self._resolve_workspace(workspace)
        if not ws:
            raise ValueError("请先选择一个项目工作区")
        raw_path = str(path or "").strip()
        if not raw_path:
            raise ValueError("关联仓库路径不能为空")
        resolved = Path(raw_path).expanduser().resolve()
        if not resolved.is_dir():
            raise ValueError(f"关联仓库目录不存在: {resolved}")
        current = self.get_linked_repos(ws)
        updated = [*current, {"alias": str(alias or "").strip(), "path": str(resolved), "enabled": bool(enabled)}]
        return self.set_linked_repos(updated, ws, require_existing=False)

    def toggle_linked_repo(
        self,
        alias: str,
        enabled: bool,
        workspace: Optional[Path] = None,
    ) -> List[Dict[str, Any]]:
        ws = self._resolve_workspace(workspace)
        if not ws:
            raise ValueError("请先选择一个项目工作区")
        target_alias = str(alias or "").strip()
        current = self.get_linked_repos(ws)
        matched = False
        updated: List[Dict[str, Any]] = []
        for item in current:
            row = dict(item)
            if row["alias"] == target_alias:
                row["enabled"] = bool(enabled)
                matched = True
            updated.append(row)
        if not matched:
            raise KeyError(f"未找到关联仓库: {target_alias}")
        return self.set_linked_repos(updated, ws, require_existing=bool(enabled))

    def rename_linked_repo(
        self,
        alias: str,
        new_alias: str,
        workspace: Optional[Path] = None,
    ) -> List[Dict[str, Any]]:
        ws = self._resolve_workspace(workspace)
        if not ws:
            raise ValueError("请先选择一个项目工作区")
        old_a = str(alias or "").strip()
        validated_new = validate_repo_alias(new_alias)
        current = self.get_linked_repos(ws)
        matched = False
        updated: List[Dict[str, Any]] = []
        for item in current:
            row = dict(item)
            if row["alias"] == old_a:
                row["alias"] = validated_new
                matched = True
            updated.append(row)
        if not matched:
            raise KeyError(f"未找到关联仓库: {old_a}")
        return self.set_linked_repos(updated, ws, require_existing=False)

    def remove_linked_repo(
        self,
        alias: str,
        workspace: Optional[Path] = None,
    ) -> List[Dict[str, Any]]:
        ws = self._resolve_workspace(workspace)
        if not ws:
            raise ValueError("请先选择一个项目工作区")
        target_alias = str(alias or "").strip()
        current = self.get_linked_repos(ws)
        updated = [item for item in current if item["alias"] != target_alias]
        if len(updated) == len(current):
            raise KeyError(f"未找到关联仓库: {target_alias}")
        return self.set_linked_repos(updated, ws, require_existing=False)

    def schedule_workspace_index(self, workspace: Optional[Path] = None, force: bool = False) -> None:
        """Silently warms/syncs the persistent incremental index & deep hotwords in a daemon thread."""
        ws = self._resolve_workspace(workspace)
        if not ws or not ws.is_dir():
            return
        key = _workspace_config_key(ws)
        with self._cache_lock:
            if key in self._repo_map_inflight:
                return
            cached = self._repo_map_cache.get(key)
            if (
                not force
                and cached is not None
                and cached.get("ready")
                and (time.monotonic() - float(cached.get("_monotonic_ts", 0.0))) < REPO_MAP_TTL_SEC
                and key in self._candidates_cache
            ):
                return
            self._repo_map_inflight.add(key)

        def _worker() -> None:
            try:
                self._compute_and_store_index(ws, key, force_rebuild=False)
            except Exception:
                pass
            finally:
                with self._cache_lock:
                    self._repo_map_inflight.discard(key)

        threading.Thread(target=_worker, daemon=True, name="workspace-index").start()

    def refresh_workspace_index(
        self,
        workspace: Optional[Path] = None,
        *,
        force_rebuild: bool = True,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """Synchronously rebuilds (or incrementally refreshes) the persistent workspace index."""
        ws = self._resolve_workspace(workspace)
        if not ws or not ws.is_dir():
            raise ValueError("请先选择一个有效的工作区")
        key = _workspace_config_key(ws)
        self._compute_and_store_index(ws, key, force_rebuild=force_rebuild)
        return self.get_repo_map_status(ws), self.get_workspace_hotwords(ws, allow_sync_scan=False)

    def sync_workspace_index_incremental(self, workspace: Optional[Path] = None) -> Dict[str, Any]:
        """Fast (<1s) incremental index refresh called prior to live AI analysis turns."""
        ws = self._resolve_workspace(workspace)
        if not ws or not ws.is_dir():
            return self.get_repo_map(ws, allow_sync=False)
        key = _workspace_config_key(ws)
        repo_map, _ = self._compute_and_store_index(ws, key, force_rebuild=False)
        return repo_map

    def get_repo_map(
        self,
        workspace: Optional[Path] = None,
        *,
        refresh: bool = False,
        allow_sync: bool = True,
        force_rebuild: bool = False,
    ) -> Dict[str, Any]:
        ws = self._resolve_workspace(workspace)
        if not ws:
            return {
                "workspace": "",
                "ready": False,
                "text": "",
                "file_count": 0,
                "tree_count": 0,
                "key_file_count": 0,
                "symbol_count": 0,
                "route_count": 0,
                "table_count": 0,
                "hotwords_auto_count": 0,
                "hotwords_auto": [],
                "truncated": False,
                "chars": 0,
                "updated_at": "",
                "generated_at": "",
                "elapsed_ms": 0,
            }
        key = _workspace_config_key(ws)
        if not refresh:
            with self._cache_lock:
                cached = self._repo_map_cache.get(key)
            if cached is not None:
                age = time.monotonic() - float(cached.get("_monotonic_ts", 0.0))
                if age >= REPO_MAP_TTL_SEC:
                    self.schedule_workspace_index(ws, force=True)
                return {k: v for k, v in cached.items() if k != "_monotonic_ts"}
        if not allow_sync:
            # Fast-path: load cached metadata from disk immediately while triggering background incremental sync
            disk_status = RepoIndexer(ws).get_cached_status()
            linked_statuses = get_cached_linked_repo_statuses(ws, self.get_linked_repos(ws))
            enabled_linked = [r for r in linked_statuses if r.get("enabled") and r.get("exists", True)]
            self.schedule_workspace_index(ws, force=refresh)
            if disk_status is not None:
                return {
                    **disk_status,
                    "linked_repo_count": len(enabled_linked),
                    "linked_repos": linked_statuses,
                    "text": "",
                }
            return {
                "workspace": str(ws),
                "ready": False,
                "text": "",
                "file_count": 0,
                "tree_count": 0,
                "key_file_count": 0,
                "symbol_count": 0,
                "route_count": 0,
                "table_count": 0,
                "hotwords_auto_count": 0,
                "hotwords_auto": [],
                "linked_repo_count": len(enabled_linked),
                "linked_repos": linked_statuses,
                "truncated": False,
                "chars": 0,
                "updated_at": "",
                "generated_at": "",
                "elapsed_ms": 0,
            }
        repo_map, _ = self._compute_and_store_index(ws, key, force_rebuild=force_rebuild)
        return repo_map

    def get_repo_map_status(self, workspace: Optional[Path] = None) -> Dict[str, Any]:
        info = self.get_repo_map(workspace, allow_sync=False)
        info.pop("text", None)
        return info

    def get_index_status(self, workspace: Optional[Path] = None, *, allow_sync: bool = False) -> Dict[str, Any]:
        info = self.get_repo_map(workspace, allow_sync=allow_sync)
        info.pop("text", None)
        return info

    def _get_list_for_workspace_key(self, cfg_field: str, key: str) -> List[str]:
        hw_map = self.config.get(cfg_field)
        if not isinstance(hw_map, dict):
            return []
        if key in hw_map:
            return parse_hotwords(hw_map[key])
        for raw_k, raw_v in hw_map.items():
            try:
                if _workspace_config_key(raw_k) == key:
                    return parse_hotwords(raw_v)
            except OSError:
                continue
        return []

    def _set_list_for_workspace_key(self, cfg_field: str, key: str, items: List[str]) -> None:
        hw_map = self.config.get(cfg_field)
        if not isinstance(hw_map, dict):
            hw_map = {}
        for existing_k in [k for k in list(hw_map.keys()) if k != key]:
            try:
                if _workspace_config_key(existing_k) == key:
                    hw_map.pop(existing_k, None)
            except OSError:
                pass
        if items:
            hw_map[key] = items
        else:
            hw_map.pop(key, None)
        self.config[cfg_field] = hw_map

    def _get_manual_hotwords_for_key(self, key: str) -> List[str]:
        return self._get_list_for_workspace_key("workspace_hotwords", key)

    def _get_muted_hotwords_for_key(self, key: str) -> List[str]:
        return self._get_list_for_workspace_key("workspace_hotwords_muted", key)

    def get_workspace_hotwords(
        self,
        workspace: Optional[Path] = None,
        *,
        allow_sync_scan: bool = True,
    ) -> Dict[str, Any]:
        ws = self._resolve_workspace(workspace)
        if not ws:
            return {
                "workspace": "",
                "auto": [],
                "muted": [],
                "manual": [],
                "manual_text": "",
                "candidates": [],
                "effective": [],
            }
        key = _workspace_config_key(ws)
        manual = self._get_manual_hotwords_for_key(key)
        muted = self._get_muted_hotwords_for_key(key)
        with self._cache_lock:
            auto_all = list(self._candidates_cache[key]) if key in self._candidates_cache else None
        if auto_all is None:
            disk_status = RepoIndexer(ws).get_cached_status()
            if disk_status and disk_status.get("hotwords_auto"):
                auto_all = list(disk_status["hotwords_auto"])
                with self._cache_lock:
                    self._candidates_cache[key] = auto_all
                self.schedule_workspace_index(ws)
            elif allow_sync_scan and ws.is_dir():
                _, auto_all = self._compute_and_store_index(ws, key, force_rebuild=False)
                if not auto_all:
                    auto_all = scan_workspace_hotword_candidates(ws)
                    with self._cache_lock:
                        self._candidates_cache[key] = auto_all
            else:
                self.schedule_workspace_index(ws)
                auto_all = []

        muted_lower = {t.lower() for t in muted}
        manual_lower = {t.lower() for t in manual}
        active_auto = [t for t in auto_all if t.lower() not in muted_lower]
        extra_auto = [t for t in active_auto if t.lower() not in manual_lower]
        effective = (manual + extra_auto)[:80]
        return {
            "workspace": str(ws),
            "auto": active_auto[:MULTI_REPO_HOTWORDS_LIMIT],
            "muted": muted,
            "manual": manual,
            "manual_text": "\n".join(manual),
            "candidates": extra_auto[:24],
            "effective": effective,
        }

    def set_workspace_hotwords(
        self,
        hotwords: Any = None,
        workspace: Optional[Path] = None,
        *,
        muted: Any = None,
        mute_term: Optional[str] = None,
        unmute_term: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Saves per-workspace manual hotwords and/or muted auto-hotwords inside user-dir config.json."""
        ws = self._resolve_workspace(workspace)
        if not ws:
            raise ValueError("请先选择一个项目工作区")
        key = _workspace_config_key(ws)

        if hotwords is not None:
            parsed = parse_hotwords(hotwords)
            self._set_list_for_workspace_key("workspace_hotwords", key, parsed)

        if muted is not None:
            parsed_muted = parse_hotwords(muted, limit=120)
            self._set_list_for_workspace_key("workspace_hotwords_muted", key, parsed_muted)

        if mute_term is not None:
            term = str(mute_term or "").strip()
            if term:
                cur_muted = self._get_muted_hotwords_for_key(key)
                if not any(m.lower() == term.lower() for m in cur_muted):
                    cur_muted.append(term)
                self._set_list_for_workspace_key("workspace_hotwords_muted", key, cur_muted[:120])

        if unmute_term is not None:
            term = str(unmute_term or "").strip()
            if term:
                cur_muted = [
                    m for m in self._get_muted_hotwords_for_key(key)
                    if m.lower() != term.lower()
                ]
                self._set_list_for_workspace_key("workspace_hotwords_muted", key, cur_muted)

        self.save_config()
        return self.get_workspace_hotwords(ws, allow_sync_scan=False)

    def get_my_profile(self) -> Dict[str, Any]:
        name = str(self.config.get("my_name", "") or "").strip()
        aliases_raw = str(self.config.get("my_aliases", "") or "").strip()
        role = str(self.config.get("my_role", "") or "").strip()
        aliases = [a for a in _parse_aliases(aliases_raw) if a != name]
        return {
            "name": name,
            "aliases": aliases,
            "aliases_raw": aliases_raw,
            "role": role,
            "display_label": f"{name}(我)" if name else "我",
        }

    def _profile_md_block(self) -> str:
        p = self.get_my_profile()
        parts = [f"本人发言标签：`{p['display_label']}`"]
        if p["name"]:
            parts.append(f"会议姓名：`{p['name']}`")
        if p["aliases"]:
            parts.append(f"简称/别名：`{'、'.join(p['aliases'])}`")
        if p["role"]:
            parts.append(f"岗位职责：`{p['role']}`")
        line = "> " + " | ".join(parts)
        return f"<!-- HEARPARSE_PROFILE_START -->\n{line}\n<!-- HEARPARSE_PROFILE_END -->"

    def sync_profile_to_workspace(self) -> None:
        if not self.copilot_dir or not self.copilot_dir.exists():
            return
        profile = self.get_my_profile()
        session_file = self.copilot_dir / "session.json"
        if session_file.exists():
            sdata = _read_json(session_file, {})
            sdata["my_profile"] = profile
            sdata["updated_at"] = _now_iso()
            _atomic_write_json(session_file, sdata)

        md_path = self.copilot_dir / "live_transcript.md"
        if md_path.exists():
            block = self._profile_md_block()
            content = md_path.read_text(encoding="utf-8")
            if PROFILE_BLOCK_RE.search(content):
                updated = PROFILE_BLOCK_RE.sub(lambda _: block, content, count=1)
            elif "\n---\n" in content:
                updated = content.replace("\n---\n", f"\n{block}\n\n---\n", 1)
            else:
                updated = block + "\n\n" + content
            if updated != content:
                md_path.write_text(updated, encoding="utf-8")

    def save_config(self) -> None:
        self.config["auto_trigger_enabled"] = self.auto_trigger_enabled
        _atomic_write_json(self._config_file, self.config)

    def get_public_settings(self) -> Dict[str, Any]:
        """Returns persisted settings with secrets (`ai_api_key`) masked."""
        raw_key = str(self.config.get("ai_api_key", "") or "").strip()
        if not raw_key:
            masked = ""
        elif len(raw_key) <= 8:
            masked = "••••" + raw_key[-2:] if len(raw_key) > 2 else "••••"
        else:
            masked = f"{raw_key[:4]}••••{raw_key[-4:]}"
        return {
            "asr_engine": self.config.get("asr_engine", "sherpa-onnx"),
            "local_model": self.config.get("local_model", "sensevoice"),
            "use_hf_mirror": bool(self.config.get("use_hf_mirror", True)),
            "auto_trigger_enabled": self.auto_trigger_enabled,
            "my_name": self.config.get("my_name", ""),
            "my_aliases": self.config.get("my_aliases", ""),
            "my_role": self.config.get("my_role", ""),
            "ai_mode": self.config.get("ai_mode", "auto"),
            "ai_auto_connect": bool(self.config.get("ai_auto_connect", True)),
            "ai_cli_provider": self.config.get("ai_cli_provider", "auto"),
            "ai_cli_model": self.config.get("ai_cli_model", ""),
            "ai_cli_custom_cmd": self.config.get("ai_cli_custom_cmd", ""),
            "ai_api_preset": self.config.get("ai_api_preset", "deepseek"),
            "ai_api_base_url": self.config.get("ai_api_base_url", "https://api.deepseek.com/v1"),
            "ai_api_model": self.config.get("ai_api_model", "deepseek-chat"),
            "ai_api_fast_model": self.config.get("ai_api_fast_model", ""),
            "ai_api_key_set": bool(raw_key),
            "ai_api_key_masked": masked,
            "ai_api_enable_tools": bool(self.config.get("ai_api_enable_tools", True)),
            "ai_dual_pass_enabled": bool(self.config.get("ai_dual_pass_enabled", True)),
            "memory_ledger_enabled": bool(self.config.get("memory_ledger_enabled", True)),
            "mcp_enabled": bool(self.config.get("mcp_enabled", True)),
            "mcp_auth_token_set": bool(str(self.config.get("mcp_auth_token", "") or "").strip()),
            "preferred_ide": str(self.config.get("preferred_ide", "vscode") or "vscode"),
            "custom_ide_cmd": str(self.config.get("custom_ide_cmd", "") or ""),
            "quick_hotkey": self.config.get("quick_hotkey", "Ctrl+Alt+L"),
            "prompt_on_stop": bool(self.config.get("prompt_on_stop", True)),
            "telemetry_enabled": bool(self.config.get("telemetry_enabled", True)),
            "dismissed_update_version": str(self.config.get("dismissed_update_version", "") or ""),
        }

    def update_settings(self, updates: Dict[str, Any]) -> Dict[str, Any]:
        profile_changed = False
        str_trim_keys = {
            "my_name",
            "my_aliases",
            "my_role",
            "ai_cli_model",
            "ai_cli_custom_cmd",
            "ai_api_preset",
            "ai_api_base_url",
            "ai_api_model",
            "ai_api_fast_model",
            "custom_ide_cmd",
            "quick_hotkey",
            "dismissed_update_version",
        }
        bool_keys = {
            "use_hf_mirror",
            "auto_trigger_enabled",
            "ai_auto_connect",
            "ai_api_enable_tools",
            "ai_dual_pass_enabled",
            "memory_ledger_enabled",
            "mcp_enabled",
            "prompt_on_stop",
            "telemetry_enabled",
        }
        for key in (
            "asr_engine",
            "local_model",
            "use_hf_mirror",
            "auto_trigger_enabled",
            "my_name",
            "my_aliases",
            "my_role",
            "ai_mode",
            "ai_auto_connect",
            "ai_cli_provider",
            "ai_cli_model",
            "ai_cli_custom_cmd",
            "ai_api_preset",
            "ai_api_base_url",
            "ai_api_model",
            "ai_api_fast_model",
            "ai_api_enable_tools",
            "ai_dual_pass_enabled",
            "memory_ledger_enabled",
            "mcp_enabled",
            "preferred_ide",
            "custom_ide_cmd",
            "quick_hotkey",
            "prompt_on_stop",
            "telemetry_enabled",
            "dismissed_update_version",
        ):
            if key in updates and updates[key] is not None:
                raw_val = updates[key]
                if key == "ai_mode":
                    val = str(raw_val).strip().lower()
                    if val not in ("auto", "cli", "api", "manual"):
                        continue
                elif key == "ai_cli_provider":
                    val = str(raw_val).strip().lower()
                    if val not in ("auto", "agy", "claude", "codex", "gemini", "custom"):
                        continue
                elif key == "preferred_ide":
                    val = str(raw_val).strip().lower()
                    if val not in ("vscode", "cursor", "windsurf", "idea", "pycharm", "auto", "custom"):
                        continue
                elif key in bool_keys:
                    val = bool(raw_val)
                elif key in str_trim_keys and isinstance(raw_val, str):
                    val = raw_val.strip()
                else:
                    val = raw_val
                if key.startswith("my_") and self.config.get(key) != val:
                    profile_changed = True
                self.config[key] = val

        if updates.get("clear_api_key"):
            self.config["ai_api_key"] = ""
        elif "ai_api_key" in updates and updates["ai_api_key"] is not None:
            new_key = str(updates["ai_api_key"]).strip()
            # Keep existing key when caller submits empty string or keep-sentinel
            if new_key and new_key != "__KEEP__":
                self.config["ai_api_key"] = new_key

        if updates.get("clear_mcp_auth_token"):
            self.config["mcp_auth_token"] = ""
        elif "mcp_auth_token" in updates and updates["mcp_auth_token"] is not None:
            self.config["mcp_auth_token"] = str(updates["mcp_auth_token"]).strip()[:128]

        if "auto_trigger_enabled" in updates and updates["auto_trigger_enabled"] is not None:
            self.auto_trigger_enabled = bool(updates["auto_trigger_enabled"])
        if "workspace_hotwords" in updates and updates["workspace_hotwords"] is not None and self.current_workspace:
            self.set_workspace_hotwords(updates["workspace_hotwords"])
        else:
            self.save_config()
        if profile_changed:
            self.sync_profile_to_workspace()
        return self.config

    # ── Cross-Meeting Memory Ledger & Continuous Recording Clock (v1.3) ────
    def get_memory_ledger(
        self,
        workspace: Optional[Path] = None,
        *,
        auto_sync: bool = True,
    ) -> Dict[str, Any]:
        ws = self._resolve_workspace(workspace)
        if not ws or not ws.is_dir():
            return empty_ledger()
        return load_memory_ledger(ws, auto_sync=auto_sync, max_archives=DEFAULT_MAX_ARCHIVES)

    def get_memory_ledger_view(
        self,
        workspace: Optional[Path] = None,
        *,
        archive_id: Optional[str] = None,
        auto_sync: bool = True,
    ) -> Dict[str, Any]:
        ledger = self.get_memory_ledger(workspace, auto_sync=auto_sync)
        view = get_ledger_summary_view(ledger, archive_id=archive_id)
        view["enabled"] = bool(self.config.get("memory_ledger_enabled", True))
        return view

    def get_memory_ledger_status(self, workspace: Optional[Path] = None) -> Dict[str, Any]:
        """Lightweight summary metadata for UI/state snapshots (omits full decisions list)."""
        view = self.get_memory_ledger_view(workspace, auto_sync=False)
        return {
            "enabled": bool(self.config.get("memory_ledger_enabled", True)),
            "schema_version": view["schema_version"],
            "updated_at": view["updated_at"],
            "source_archive_count": view["source_archive_count"],
            "decision_count": view["decision_count"],
            "requirement_count": view["requirement_count"],
            "rejected_count": view["rejected_count"],
        }

    def rebuild_memory_ledger(self, workspace: Optional[Path] = None) -> Dict[str, Any]:
        ws = self._resolve_workspace(workspace)
        if not ws or not ws.is_dir():
            raise ValueError("请先选择一个有效的工作区")
        ledger = sync_memory_ledger(ws, max_archives=DEFAULT_MAX_ARCHIVES, force_rebuild=True)
        view = get_ledger_summary_view(ledger)
        view["enabled"] = bool(self.config.get("memory_ledger_enabled", True))
        return view

    def schedule_memory_ledger_sync(self, workspace: Optional[Path] = None) -> None:
        ws = self._resolve_workspace(workspace)
        if not ws or not ws.is_dir():
            return

        def _worker() -> None:
            try:
                sync_memory_ledger(ws, max_archives=DEFAULT_MAX_ARCHIVES, force_rebuild=False)
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True, name="memory-ledger-sync").start()

    def _load_session_recorded_sec(self) -> float:
        if not self.copilot_dir:
            return 0.0
        sdata = _read_json(self.copilot_dir / "session.json", {})
        if not isinstance(sdata, dict):
            return 0.0
        try:
            val = float(sdata.get("recorded_duration_sec") or 0.0)
            return max(0.0, val)
        except (TypeError, ValueError):
            return 0.0

    def _save_session_recorded_sec(self, total_sec: float) -> None:
        if not self.copilot_dir:
            return
        session_file = self.copilot_dir / "session.json"
        sdata = _read_json(session_file, {})
        if not isinstance(sdata, dict):
            sdata = {}
        sdata["recorded_duration_sec"] = round(max(0.0, float(total_sec)), 2)
        sdata["updated_at"] = _now_iso()
        _atomic_write_json(session_file, sdata)

    def mark_recording_started(self, *, now_monotonic: Optional[float] = None) -> float:
        """Starts/resumes the session's cumulative recording clock without resetting prior duration."""
        now_m = time.monotonic() if now_monotonic is None else float(now_monotonic)
        with self._rec_lock:
            if self._rec_started_monotonic is not None:
                return self._rec_base_sec + max(0.0, now_m - self._rec_started_monotonic)
            self._rec_base_sec = self._load_session_recorded_sec()
            self._rec_started_monotonic = now_m
            return self._rec_base_sec

    def mark_recording_stopped(self, *, now_monotonic: Optional[float] = None) -> float:
        """Pauses/stops the session's cumulative recording clock and persists total seconds to session.json."""
        now_m = time.monotonic() if now_monotonic is None else float(now_monotonic)
        with self._rec_lock:
            if self._rec_started_monotonic is not None:
                self._rec_base_sec += max(0.0, now_m - self._rec_started_monotonic)
                self._rec_started_monotonic = None
            total = self._rec_base_sec
        self._save_session_recorded_sec(total)
        return total

    def get_current_recording_offset_sec(self, *, now_monotonic: Optional[float] = None) -> Optional[int]:
        """Returns current cumulative recording offset in integer seconds, or None when not actively recording."""
        now_m = time.monotonic() if now_monotonic is None else float(now_monotonic)
        with self._rec_lock:
            if self._rec_started_monotonic is None:
                return None
            total = self._rec_base_sec + max(0.0, now_m - self._rec_started_monotonic)
        return max(0, int(total))

    @property
    def copilot_dir(self) -> Optional[Path]:
        if not self.current_workspace:
            return None
        return self.current_workspace / COPILOT_DIR_NAME

    def select_workspace(self, workspace_path: str) -> Dict[str, Any]:
        target = Path(workspace_path).expanduser().resolve()
        if not target.exists() or not target.is_dir():
            raise ValueError(f"工作区目录不存在: {target}")

        self.current_workspace = target
        cdir = self.copilot_dir
        assert cdir is not None
        cdir.mkdir(parents=True, exist_ok=True)

        # Initialize session files if missing
        session_file = cdir / "session.json"
        if not session_file.exists():
            _atomic_write_json(
                session_file,
                {
                    "workspace": str(target),
                    "workspace_name": target.name,
                    "title": f"{target.name} · 听析需求会议",
                    "created_at": _now_iso(),
                    "updated_at": _now_iso(),
                    "conversation_id": "",
                    "recorded_duration_sec": 0.0,
                },
            )

        transcript_jsonl = cdir / "transcript.jsonl"
        transcript_md = cdir / "live_transcript.md"
        if not transcript_jsonl.exists():
            transcript_jsonl.write_text("", encoding="utf-8")
        if not transcript_md.exists():
            transcript_md.write_text(
                f"# 听析 (HearParse) 实时会议转写 - {target.name}\n\n"
                f"> 工作区：`{target}`\n"
                f"> 创建时间：{_now_iso()}\n"
                f"{self._profile_md_block()}\n\n---\n\n",
                encoding="utf-8",
            )
        self.sync_profile_to_workspace()

        analysis_file = cdir / "analysis.json"
        if not analysis_file.exists():
            _atomic_write_json(
                analysis_file,
                {
                    "updated_at": "",
                    "last_processed_entry_id": 0,
                    "analysis_stage": "idle",
                    "summary": "等待 AI 助手接入分析会议内容...",
                    "open_questions": [],
                    "code_conflicts": [],
                    "confirmed_requirements": [],
                    "rejected_decisions": [],
                    "deleted_fingerprints": [],
                },
            )

        trigger_file = cdir / "trigger.json"
        if not trigger_file.exists():
            _atomic_write_json(
                trigger_file,
                {
                    "trigger_id": 0,
                    "requested_at": "",
                    "reason": "",
                    "stop": False,
                },
            )

        prd_file = cdir / "PRD_draft.md"
        if not prd_file.exists():
            prd_file.write_text(
                f"# {target.name} - 听析需求文档草稿（自动同步）\n\n"
                f"> 状态：等待会议讨论并由 AI 助手结合代码库生成\n",
                encoding="utf-8",
            )

        # Restore entry counter & cumulative recording clock from existing session
        entries = self.get_transcript()
        self.entry_counter = entries[-1]["id"] if entries else 0
        self._entries_since_trigger = 0
        self._filtered_entries_since_trigger = 0
        self._last_trigger_ts = time.time()
        with self._rec_lock:
            self._rec_base_sec = self._load_session_recorded_sec()
            self._rec_started_monotonic = None

        # Save to recent workspaces
        recent: List[str] = [p for p in self.config.get("recent_workspaces", []) if p != str(target)]
        recent.insert(0, str(target))
        self.config["recent_workspaces"] = recent[:12]
        self.config["current_workspace"] = str(target)
        self.save_config()

        # Warm lightweight Repo Map & cross-meeting memory ledger silently in background
        self.schedule_workspace_index(target)
        self.schedule_memory_ledger_sync(target)

        return self.get_state_snapshot()

    def append_transcript(
        self,
        speaker: str,
        text: str,
        source: str = "asr",
        is_me: Optional[bool] = None,
        offset_sec: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        text = text.strip()
        if not text or not self.copilot_dir:
            return None

        resolved_is_me = (
            bool(is_me)
            if is_me is not None
            else (speaker in ("我", "me") or speaker.endswith("(我)"))
        )
        profile = self.get_my_profile()
        speaker_label = profile["display_label"] if resolved_is_me else speaker
        speaker_role = "me" if resolved_is_me else ("other" if speaker in ("对方发言", "飞书语音") else "note")

        resolved_offset: Optional[int] = None
        if offset_sec is not None and not isinstance(offset_sec, bool):
            try:
                val = int(offset_sec)
                if val >= 0:
                    resolved_offset = val
            except (TypeError, ValueError):
                resolved_offset = None
        elif source == "asr":
            resolved_offset = self.get_current_recording_offset_sec()
            if resolved_offset is not None:
                # Persist cumulative progress so an unexpected restart resumes continuously
                self._save_session_recorded_sec(float(resolved_offset))

        low_signal = is_low_signal_utterance(text, source=source)
        self.entry_counter += 1
        entry = {
            "id": self.entry_counter,
            "ts": datetime.now().strftime("%H:%M:%S"),
            "full_ts": _now_iso(),
            "offset_sec": resolved_offset,
            "speaker": speaker_label,
            "is_me": resolved_is_me,
            "speaker_role": speaker_role,
            "source": source,
            "text": text,
            "low_signal": low_signal,
        }

        jsonl_path = self.copilot_dir / "transcript.jsonl"
        with jsonl_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

        md_path = self.copilot_dir / "live_transcript.md"
        mmss = format_offset_mmss(resolved_offset)
        ts_part = f"{entry['ts']} · {mmss}" if mmss else entry["ts"]
        with md_path.open("a", encoding="utf-8") as f:
            f.write(f"- **[{ts_part}] [{speaker_label}]** {text}\n")

        if low_signal:
            self._filtered_entries_since_trigger += 1
        else:
            self._entries_since_trigger += 1
        return entry

    def should_auto_trigger(self) -> bool:
        if not self.auto_trigger_enabled or not self.copilot_dir:
            return False
        if self._entries_since_trigger <= 0:
            return False
        if not self.get_agent_status().get("connected"):
            return False
        elapsed = time.time() - self._last_trigger_ts
        if self._entries_since_trigger >= self.auto_trigger_min_entries and elapsed >= 8:
            return True
        if elapsed >= self.auto_trigger_interval_sec:
            return True
        return False

    def trigger_analysis(self, reason: str = "manual") -> Dict[str, Any]:
        if not self.copilot_dir:
            raise ValueError("请先选择一个工作区")

        trigger_file = self.copilot_dir / "trigger.json"
        current = _read_json(trigger_file, {"trigger_id": 0})
        new_data = {
            "trigger_id": int(current.get("trigger_id", 0)) + 1,
            "requested_at": _now_iso(),
            "reason": reason,
            "latest_entry_id": self.entry_counter,
            "stop": False,
        }
        _atomic_write_json(trigger_file, new_data)
        self._entries_since_trigger = 0
        self._filtered_entries_since_trigger = 0
        self._last_trigger_ts = time.time()
        return new_data

    def request_agent_stop(self) -> None:
        if not self.copilot_dir:
            return
        trigger_file = self.copilot_dir / "trigger.json"
        current = _read_json(trigger_file, {"trigger_id": 0})
        current["trigger_id"] = int(current.get("trigger_id", 0)) + 1
        current["requested_at"] = _now_iso()
        current["reason"] = "stop"
        current["stop"] = True
        _atomic_write_json(trigger_file, current)

    def _has_session_content(self) -> bool:
        if not self.copilot_dir:
            return False
        if self.get_transcript(limit=1):
            return True
        a = self.get_analysis()
        return bool(
            (a.get("open_questions") or [])
            or (a.get("code_conflicts") or [])
            or (a.get("confirmed_requirements") or [])
            or (a.get("rejected_decisions") or [])
        )

    def _next_archive_id(self, archive_dir: Path) -> str:
        base = datetime.now().strftime("%Y%m%d_%H%M%S")
        cand = base
        idx = 2
        while (archive_dir / cand).exists() or (archive_dir / f"{cand}_transcript.jsonl").exists():
            cand = f"{base}_{idx}"
            idx += 1
        return cand

    @staticmethod
    def _validate_archive_id(archive_id: str) -> str:
        aid = (archive_id or "").strip()
        if not re.fullmatch(r"\d{8}_\d{6}(?:_\d+)?", aid):
            raise ValueError(f"无效的归档 ID: {archive_id}")
        return aid

    def _reset_active_session_files(self, summary_text: str = "已开启新会议记录，等待新的语音输入...") -> None:
        assert self.copilot_dir is not None and self.current_workspace is not None
        (self.copilot_dir / "transcript.jsonl").write_text("", encoding="utf-8")
        (self.copilot_dir / "live_transcript.md").write_text(
            f"# 听析 (HearParse) 实时会议转写 - {self.current_workspace.name}\n\n"
            f"> 工作区：`{self.current_workspace}`\n"
            f"> 新会话时间：{_now_iso()}\n"
            f"{self._profile_md_block()}\n\n---\n\n",
            encoding="utf-8",
        )
        self.sync_profile_to_workspace()
        _atomic_write_json(
            self.copilot_dir / "analysis.json",
            {
                "updated_at": "",
                "last_processed_entry_id": 0,
                "analysis_stage": "idle",
                "summary": summary_text,
                "open_questions": [],
                "code_conflicts": [],
                "confirmed_requirements": [],
                "rejected_decisions": [],
                "deleted_fingerprints": [],
            },
        )
        (self.copilot_dir / "PRD_draft.md").write_text(
            f"# {self.current_workspace.name} - 需求文档草稿（自动同步）\n\n"
            f"> 新会话时间：{_now_iso()}\n",
            encoding="utf-8",
        )
        cursor_file = self.copilot_dir / "agent_cursor.json"
        if cursor_file.exists():
            cur = _read_json(cursor_file, {})
            _atomic_write_json(
                cursor_file,
                {"last_trigger_id": int(cur.get("last_trigger_id", 0) or 0), "last_entry_id": 0},
            )
        self.entry_counter = 0
        self._entries_since_trigger = 0
        self._filtered_entries_since_trigger = 0
        self._last_trigger_ts = time.time()
        with self._rec_lock:
            self._rec_base_sec = 0.0
            self._rec_started_monotonic = None
        self._save_session_recorded_sec(0.0)

    def clear_session(
        self,
        *,
        action: str = "archive",
        title: str = "",
        export_prd: bool = False,
    ) -> Dict[str, Any]:
        """Archives or permanently deletes the current meeting session and resets to a blank slate."""
        if not self.copilot_dir or not self.current_workspace:
            raise ValueError("请先选择一个工作区")

        act = (action or "archive").strip().lower()
        if act not in ("archive", "delete"):
            raise ValueError("action 仅支持 'archive' 或 'delete'")

        has_content = self._has_session_content()
        exported_path = ""
        if export_prd and has_content:
            exported_path = str(self.export_prd_to_workspace())

        archived_id = ""
        if act == "archive" and has_content:
            # Flush any active recording clock before copying session.json into the archive
            if self._rec_started_monotonic is not None:
                self.mark_recording_stopped()
            archive_dir = self.copilot_dir / "archive"
            archive_dir.mkdir(parents=True, exist_ok=True)
            archived_id = self._next_archive_id(archive_dir)
            slot = archive_dir / archived_id
            slot.mkdir(parents=True, exist_ok=True)
            for fname in ("live_transcript.md", "transcript.jsonl", "analysis.json", "PRD_draft.md", "session.json"):
                src = self.copilot_dir / fname
                if src.exists():
                    (slot / fname).write_bytes(src.read_bytes())
            entries = self.get_transcript(limit=5000)
            analysis = self.get_analysis()
            clean_title = (title or "").strip()[:80]
            if not clean_title:
                clean_title = f"{self.current_workspace.name} · {datetime.now().strftime('%m-%d %H:%M')} 会议"
            meta = {
                "id": archived_id,
                "title": clean_title,
                "archived_at": _now_iso(),
                "workspace_name": self.current_workspace.name,
                "entry_count": len(entries),
                "question_count": len(analysis.get("open_questions") or []),
                "conflict_count": len(analysis.get("code_conflicts") or []),
                "requirement_count": len(analysis.get("confirmed_requirements") or []),
                "rejected_count": len(analysis.get("rejected_decisions") or []),
                "summary": str(analysis.get("summary") or "").strip()[:240],
                "exported_prd_path": exported_path,
            }
            _atomic_write_json(slot / "meta.json", meta)
            # Incrementally refresh project-level cross-meeting memory ledger
            try:
                sync_memory_ledger(self.current_workspace, max_archives=DEFAULT_MAX_ARCHIVES, force_rebuild=False)
            except Exception:
                pass

        summary_msg = (
            "已删除上次会议记录，等待新的语音输入..."
            if act == "delete"
            else "已开启新会议记录，等待新的语音输入..."
        )
        self._reset_active_session_files(summary_text=summary_msg)
        snap = self.get_state_snapshot()
        snap["last_action"] = {
            "action": act,
            "archived_id": archived_id,
            "exported_prd_path": exported_path,
            "had_content": has_content,
        }
        return snap

    def list_archives(self) -> List[Dict[str, Any]]:
        """Lists both folder-based (with meta.json) and legacy flat archives, newest first."""
        if not self.copilot_dir:
            return []
        archive_dir = self.copilot_dir / "archive"
        if not archive_dir.is_dir():
            return []

        items: Dict[str, Dict[str, Any]] = {}
        # 1. Folder-based archives
        for p in archive_dir.iterdir():
            if not p.is_dir():
                continue
            if not re.fullmatch(r"\d{8}_\d{6}(?:_\d+)?", p.name):
                continue
            meta = _read_json(p / "meta.json", {})
            aid = p.name
            if not meta:
                analysis = _read_json(p / "analysis.json", {})
                tx_file = p / "transcript.jsonl"
                tx_cnt = 0
                if tx_file.is_file():
                    tx_cnt = sum(1 for ln in tx_file.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip())
                meta = {
                    "id": aid,
                    "title": f"归档 {aid[:4]}-{aid[4:6]}-{aid[6:8]} {aid[9:11]}:{aid[11:13]}",
                    "archived_at": f"{aid[:4]}-{aid[4:6]}-{aid[6:8]} {aid[9:11]}:{aid[11:13]}:{aid[13:15]}",
                    "entry_count": tx_cnt,
                    "question_count": len(analysis.get("open_questions") or []),
                    "conflict_count": len(analysis.get("code_conflicts") or []),
                    "requirement_count": len(analysis.get("confirmed_requirements") or []),
                    "rejected_count": len(analysis.get("rejected_decisions") or []),
                    "summary": str(analysis.get("summary") or "").strip()[:240],
                    "exported_prd_path": "",
                }
            meta["id"] = aid
            meta["format"] = "folder"
            items[aid] = meta

        # 2. Legacy flat archives: YYYYMMDD_HHMMSS_<fname>
        legacy_ids = set()
        for p in archive_dir.iterdir():
            if not p.is_file():
                continue
            m = re.match(r"^(\d{8}_\d{6})_(live_transcript\.md|transcript\.jsonl|analysis\.json|PRD_draft\.md)$", p.name)
            if m and m.group(1) not in items:
                legacy_ids.add(m.group(1))
        for aid in legacy_ids:
            analysis = _read_json(archive_dir / f"{aid}_analysis.json", {})
            tx_file = archive_dir / f"{aid}_transcript.jsonl"
            tx_cnt = 0
            if tx_file.is_file():
                tx_cnt = sum(1 for ln in tx_file.read_text(encoding="utf-8", errors="ignore").splitlines() if ln.strip())
            items[aid] = {
                "id": aid,
                "title": f"历史归档 · {aid[4:6]}-{aid[6:8]} {aid[9:11]}:{aid[11:13]}",
                "archived_at": f"{aid[:4]}-{aid[4:6]}-{aid[6:8]} {aid[9:11]}:{aid[11:13]}:{aid[13:15]}",
                "entry_count": tx_cnt,
                "question_count": len(analysis.get("open_questions") or []),
                "conflict_count": len(analysis.get("code_conflicts") or []),
                "requirement_count": len(analysis.get("confirmed_requirements") or []),
                "rejected_count": len(analysis.get("rejected_decisions") or []),
                "summary": str(analysis.get("summary") or "").strip()[:240],
                "exported_prd_path": "",
                "format": "legacy",
            }

        return [items[k] for k in sorted(items.keys(), reverse=True)]

    def delete_archive(self, archive_id: str) -> bool:
        if not self.copilot_dir:
            raise ValueError("请先选择一个工作区")
        aid = self._validate_archive_id(archive_id)
        archive_dir = self.copilot_dir / "archive"
        if not archive_dir.is_dir():
            return False
        removed = False
        slot = archive_dir / aid
        if slot.is_dir():
            shutil.rmtree(slot)
            removed = True
        for fname in ("live_transcript.md", "transcript.jsonl", "analysis.json", "PRD_draft.md"):
            fp = archive_dir / f"{aid}_{fname}"
            if fp.is_file():
                fp.unlink()
                removed = True
        if removed and self.current_workspace:
            try:
                remove_archive_from_ledger(self.current_workspace, aid, max_archives=DEFAULT_MAX_ARCHIVES)
            except Exception:
                pass
        return removed

    def restore_archive(self, archive_id: str, archive_current: bool = True) -> Dict[str, Any]:
        """Restores an archived meeting into the active workspace view."""
        if not self.copilot_dir or not self.current_workspace:
            raise ValueError("请先选择一个工作区")
        aid = self._validate_archive_id(archive_id)
        archive_dir = self.copilot_dir / "archive"
        slot = archive_dir / aid
        is_folder = slot.is_dir()
        fnames = ("live_transcript.md", "transcript.jsonl", "analysis.json", "PRD_draft.md")
        has_legacy = any((archive_dir / f"{aid}_{fn}").is_file() for fn in fnames)
        if not is_folder and not has_legacy:
            raise ValueError(f"未找到归档记录: {aid}")

        if archive_current and self._has_session_content():
            self.clear_session(action="archive")

        for fn in fnames:
            src = (slot / fn) if is_folder else (archive_dir / f"{aid}_{fn}")
            dst = self.copilot_dir / fn
            if src.is_file():
                dst.write_bytes(src.read_bytes())

        entries = self.get_transcript(limit=5000)
        self.entry_counter = int(entries[-1]["id"]) if entries else 0
        self._entries_since_trigger = 0
        self._filtered_entries_since_trigger = 0
        self._last_trigger_ts = time.time()

        # Restore cumulative recording duration from archived session.json (or max offset_sec; 0.0 for v1.2 archives)
        restored_dur = 0.0
        if is_folder and (slot / "session.json").is_file():
            arch_s = _read_json(slot / "session.json", {})
            if isinstance(arch_s, dict):
                try:
                    restored_dur = max(0.0, float(arch_s.get("recorded_duration_sec") or 0.0))
                except (TypeError, ValueError):
                    restored_dur = 0.0
        if restored_dur <= 0.0:
            max_off = max(
                (int(e["offset_sec"]) for e in entries if isinstance(e.get("offset_sec"), (int, float)) and not isinstance(e.get("offset_sec"), bool) and int(e["offset_sec"]) >= 0),
                default=0,
            )
            restored_dur = float(max_off)
        with self._rec_lock:
            self._rec_base_sec = restored_dur
            self._rec_started_monotonic = None
        self._save_session_recorded_sec(restored_dur)
        return self.get_state_snapshot()

    def get_transcript(self, limit: int = 300) -> List[Dict[str, Any]]:
        if not self.copilot_dir:
            return []
        jsonl_path = self.copilot_dir / "transcript.jsonl"
        if not jsonl_path.exists():
            return []
        entries: List[Dict[str, Any]] = []
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                entries.append(json.loads(line))
            except Exception:
                continue
        return entries[-limit:]

    def get_analysis(self) -> Dict[str, Any]:
        default: Dict[str, Any] = {
            "updated_at": "",
            "last_processed_entry_id": 0,
            "analysis_stage": "idle",
            "summary": "请先选择工作区并启动语音收听",
            "open_questions": [],
            "code_conflicts": [],
            "confirmed_requirements": [],
            "rejected_decisions": [],
            "deleted_fingerprints": [],
        }
        if not self.copilot_dir:
            return default
        data = _read_json(self.copilot_dir / "analysis.json", default)
        if not isinstance(data, dict):
            return default
        data.setdefault("analysis_stage", "verified")
        data.setdefault("open_questions", [])
        data.setdefault("code_conflicts", [])
        data.setdefault("confirmed_requirements", [])
        data.setdefault("rejected_decisions", [])
        data.setdefault("deleted_fingerprints", [])
        for c in data["code_conflicts"]:
            if isinstance(c, dict):
                c.setdefault("conflict_type", "code")
                c.setdefault("history_ref", None)
        return data

    def _next_item_id(self, items: List[Dict[str, Any]], prefix: str) -> str:
        max_num = 0
        pat = re.compile(rf"^{re.escape(prefix)}(\d+)$", re.IGNORECASE)
        for it in items:
            if not isinstance(it, dict):
                continue
            m = pat.match(str(it.get("id") or "").strip())
            if m:
                max_num = max(max_num, int(m.group(1)))
        return f"{prefix}{max_num + 1}"

    def _record_deleted_fingerprint(self, analysis: Dict[str, Any], category: str, item: Dict[str, Any]) -> None:
        fp = item_fingerprint(category, item)
        if not fp:
            return
        fps = [str(x).strip() for x in (analysis.get("deleted_fingerprints") or []) if str(x).strip()]
        if fp not in fps:
            fps.append(fp)
        analysis["deleted_fingerprints"] = fps[-200:]

    def _persist_review_analysis(self, analysis: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
        assert self.current_workspace is not None
        analysis["updated_at"] = _now_iso()
        agent_name = str((self.get_agent_status() or {}).get("agent_name") or "审定台").strip() or "审定台"
        write_analysis_and_prd(
            self.current_workspace,
            analysis,
            my_profile=self.get_my_profile(),
            agent_name=agent_name,
        )
        return analysis, self.get_prd_markdown()

    def toggle_question_resolved(self, qid: str) -> Dict[str, Any]:
        if not self.copilot_dir or not self.current_workspace:
            raise ValueError("请先选择一个工作区")
        with self._analysis_write_lock:
            analysis = self.get_analysis()
            for q in analysis.get("open_questions", []):
                if str(q.get("id")) == str(qid):
                    q["resolved"] = not bool(q.get("resolved", False))
                    q["edited_by_user"] = True
                    q["confidence_stage"] = "verified"
                    q.pop("fast_turn_id", None)
                    break
            updated, _ = self._persist_review_analysis(analysis)
            return updated

    def update_analysis_item(
        self,
        category: str,
        item_id: str,
        updates: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], str]:
        """Inline-edits or deletes an item from the post-meeting PRD review workbench."""
        if not self.copilot_dir or not self.current_workspace:
            raise ValueError("请先选择一个工作区")

        cat_norm = str(category or "").strip().lower()
        cat_map = {
            "summary": ("summary", "summary"),
            "question": ("open_questions", "question"),
            "open_question": ("open_questions", "question"),
            "open_questions": ("open_questions", "question"),
            "conflict": ("code_conflicts", "conflict"),
            "code_conflict": ("code_conflicts", "conflict"),
            "code_conflicts": ("code_conflicts", "conflict"),
            "requirement": ("confirmed_requirements", "requirement"),
            "confirmed_requirement": ("confirmed_requirements", "requirement"),
            "confirmed_requirements": ("confirmed_requirements", "requirement"),
            "rejected": ("rejected_decisions", "rejected"),
            "rejected_decision": ("rejected_decisions", "rejected"),
            "rejected_decisions": ("rejected_decisions", "rejected"),
        }
        if cat_norm not in cat_map:
            raise ValueError(f"不支持的条目类型: {category}")
        list_key, fp_cat = cat_map[cat_norm]

        with self._analysis_write_lock:
            analysis = self.get_analysis()

            if list_key == "summary":
                new_summary = str(updates.get("summary") or "").strip()
                if new_summary:
                    analysis["summary"] = new_summary
                return self._persist_review_analysis(analysis)

            items = analysis.get(list_key)
            if not isinstance(items, list):
                raise ValueError("当前分析数据结构异常")

            target_idx = -1
            for i, it in enumerate(items):
                if isinstance(it, dict) and str(it.get("id")) == str(item_id):
                    target_idx = i
                    break
            if target_idx < 0:
                raise KeyError(f"未找到指定条目: {category}/{item_id}")

            target = items[target_idx]

            # Handle deletion with anti-resurrection tombstone
            if bool(updates.get("deleted")) or str(updates.get("action") or "").lower() == "delete":
                removed = items.pop(target_idx)
                self._record_deleted_fingerprint(analysis, fp_cat, removed)
                return self._persist_review_analysis(analysis)

            my_label = self.get_my_profile().get("display_label") or "我"

            if fp_cat == "question":
                if "question" in updates and updates["question"] is not None:
                    q_txt = str(updates["question"]).strip()
                    if not q_txt:
                        raise ValueError("追问内容不能为空")
                    target["question"] = q_txt
                if "reason" in updates and updates["reason"] is not None:
                    target["reason"] = str(updates["reason"]).strip()
                if "priority" in updates and updates["priority"] is not None:
                    prio = str(updates["priority"]).strip().lower()
                    if prio in ("high", "medium", "low"):
                        target["priority"] = prio
                if "resolved" in updates and updates["resolved"] is not None:
                    target["resolved"] = bool(updates["resolved"])
                if "related_files" in updates and updates["related_files"] is not None:
                    rfiles = _normalize_related_files(updates["related_files"])
                    target["related_files"] = rfiles
                    ls, le = _extract_line_bounds(updates, rfiles[0] if rfiles else "")
                    target["line_start"] = ls
                    target["line_end"] = le
            elif fp_cat == "conflict":
                if "title" in updates and updates["title"] is not None:
                    t_txt = str(updates["title"]).strip()
                    if not t_txt:
                        raise ValueError("冲突标题不能为空")
                    target["title"] = t_txt
                if "detail" in updates and updates["detail"] is not None:
                    target["detail"] = str(updates["detail"]).strip()
                if "severity" in updates and updates["severity"] is not None:
                    sev = str(updates["severity"]).strip().lower()
                    if sev in ("error", "warning", "info"):
                        target["severity"] = sev
                if "file" in updates and updates["file"] is not None:
                    f_val = str(updates["file"]).strip().strip("`")
                    target["file"] = f_val
                    ls, le = _extract_line_bounds(updates, f_val)
                    target["line_start"] = ls
                    target["line_end"] = le
            elif fp_cat == "requirement":
                if "content" in updates and updates["content"] is not None:
                    c_txt = str(updates["content"]).strip()
                    if not c_txt:
                        raise ValueError("需求内容不能为空")
                    target["content"] = c_txt
                if "module" in updates and updates["module"] is not None:
                    target["module"] = str(updates["module"]).strip() or "通用"
                if "owner_type" in updates and updates["owner_type"] is not None:
                    otype = str(updates["owner_type"]).strip().lower()
                    if otype not in ("me", "other", "unassigned"):
                        raise ValueError("owner_type 仅支持 me / other / unassigned")
                    target["owner_type"] = otype
                    if otype == "me":
                        owner_in = str(updates.get("owner") or "").strip()
                        if owner_in in ("待认领", "其他同事", "未分配"):
                            owner_in = ""
                        target["owner"] = owner_in or my_label
                    elif otype == "unassigned":
                        target["owner"] = "待认领"
                    elif otype == "other":
                        owner_in = str(updates.get("owner") or target.get("owner") or "").strip()
                        if owner_in in ("待认领", my_label, "我"):
                            owner_in = ""
                        target["owner"] = owner_in or "其他同事"
                elif "owner" in updates and updates["owner"] is not None:
                    o_val = str(updates["owner"]).strip()
                    if target.get("owner_type") == "unassigned":
                        target["owner"] = o_val or "待认领"
                    elif target.get("owner_type") == "me":
                        target["owner"] = o_val or my_label
                    else:
                        target["owner"] = o_val or "其他同事"
                if "owner_reason" in updates and updates["owner_reason"] is not None:
                    target["owner_reason"] = str(updates["owner_reason"]).strip()
                if "related_files" in updates and updates["related_files"] is not None:
                    rfiles = _normalize_related_files(updates["related_files"])
                    target["related_files"] = rfiles
                    ls, le = _extract_line_bounds(updates, rfiles[0] if rfiles else "")
                    target["line_start"] = ls
                    target["line_end"] = le
            elif fp_cat == "rejected":
                if "proposal" in updates and updates["proposal"] is not None:
                    p_txt = str(updates["proposal"]).strip()
                    if not p_txt:
                        raise ValueError("否决方案名称不能为空")
                    target["proposal"] = p_txt
                if "reason" in updates and updates["reason"] is not None:
                    target["reason"] = str(updates["reason"]).strip()

            target["edited_by_user"] = True
            target["confidence_stage"] = "verified"
            target.pop("fast_turn_id", None)
            return self._persist_review_analysis(analysis)

    def convert_question(
        self,
        qid: str,
        payload: Dict[str, Any],
    ) -> Tuple[str, Dict[str, Any], str]:
        """Converts an open question into a confirmed requirement or rejected decision atomically."""
        if not self.copilot_dir or not self.current_workspace:
            raise ValueError("请先选择一个工作区")

        target_kind = str(payload.get("target") or "").strip().lower()
        if target_kind not in ("requirement", "rejected", "rejected_decision"):
            raise ValueError("target 仅支持 'requirement' 或 'rejected'")

        with self._analysis_write_lock:
            analysis = self.get_analysis()
            qs = analysis.get("open_questions") or []
            src_q: Optional[Dict[str, Any]] = None
            for q in qs:
                if isinstance(q, dict) and str(q.get("id")) == str(qid):
                    src_q = q
                    break
            if src_q is None:
                raise KeyError(f"未找到追问条目: {qid}")

            my_label = self.get_my_profile().get("display_label") or "我"
            src_files = _normalize_related_files(
                payload.get("related_files") if payload.get("related_files") is not None else src_q.get("related_files")
            )
            ls, le = _extract_line_bounds(src_q, src_files[0] if src_files else "")

            if target_kind == "requirement":
                reqs = analysis.setdefault("confirmed_requirements", [])
                new_id = self._next_item_id(reqs, "r")
                content = str(payload.get("content") or "").strip() or str(src_q.get("question") or "").strip()
                if not content:
                    raise ValueError("需求结论内容不能为空")
                otype = str(payload.get("owner_type") or "unassigned").strip().lower()
                if otype not in ("me", "other", "unassigned"):
                    otype = "unassigned"
                owner = str(payload.get("owner") or "").strip()
                if otype == "me":
                    owner = owner or my_label
                elif otype == "unassigned":
                    owner = "待认领"
                else:
                    owner = owner or "其他同事"
                reqs.append(
                    {
                        "id": new_id,
                        "module": str(payload.get("module") or "通用").strip() or "通用",
                        "owner_type": otype,
                        "owner": owner,
                        "owner_reason": str(payload.get("owner_reason") or f"由追问 {str(qid).upper()} 确认转入").strip(),
                        "content": content,
                        "related_files": src_files,
                        "source_entry_ids": [],
                        "confidence_stage": "verified",
                        "line_start": ls,
                        "line_end": le,
                        "edited_by_user": True,
                    }
                )
            else:
                rejected = analysis.setdefault("rejected_decisions", [])
                new_id = self._next_item_id(rejected, "d")
                proposal = str(payload.get("proposal") or "").strip() or str(src_q.get("question") or "").strip()
                reason = str(payload.get("reason") or "").strip() or str(src_q.get("reason") or "").strip()
                if not proposal:
                    raise ValueError("否决方案名称不能为空")
                rejected.append(
                    {
                        "id": new_id,
                        "proposal": proposal,
                        "reason": reason,
                        "source_entry_ids": [],
                        "confidence_stage": "verified",
                        "edited_by_user": True,
                    }
                )

            src_q["resolved"] = True
            src_q["edited_by_user"] = True
            src_q["confidence_stage"] = "verified"
            src_q["converted_to"] = new_id
            src_q.pop("fast_turn_id", None)

            updated, prd_md = self._persist_review_analysis(analysis)
            return new_id, updated, prd_md

    def get_prd_markdown(self) -> str:
        if not self.copilot_dir:
            return ""
        prd_path = self.copilot_dir / "PRD_draft.md"
        if prd_path.exists():
            return prd_path.read_text(encoding="utf-8")
        return ""

    def export_prd_to_workspace(self) -> Path:
        if not self.current_workspace or not self.copilot_dir:
            raise ValueError("请先选择一个工作区")
        docs_dir = self.current_workspace / "docs"
        docs_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = docs_dir / f"PRD_{stamp}.md"

        prd_content = self.get_prd_markdown().strip()
        analysis = self.get_analysis()
        if not prd_content or "等待会议讨论" in prd_content:
            prd_content = render_prd_markdown(
                self.current_workspace.name,
                str(self.current_workspace),
                analysis,
                my_profile=self.get_my_profile(),
                agent_name="AI 助手",
                transcript_entries=self.get_transcript(limit=1000),
            )

        out_path.write_text(prd_content, encoding="utf-8")
        return out_path

    def get_agent_status(self) -> Dict[str, Any]:
        if not self.copilot_dir:
            return {"connected": False, "status": "disconnected", "agent_name": "", "message": "未选择工作区"}
        hb_file = self.copilot_dir / "agent_heartbeat.json"
        hb = _read_json(hb_file, None)
        if not hb:
            return {"connected": False, "status": "waiting", "agent_name": "", "message": "等待 AI 助手接入"}

        last_ts = float(hb.get("timestamp", 0))
        age = time.time() - last_ts
        status = hb.get("status", "listening")
        agent_name = str(hb.get("agent_name") or "AI 助手").strip() or "AI 助手"
        managed = bool(hb.get("managed", False))
        engine = str(hb.get("engine") or "").strip()
        provider = str(hb.get("provider") or "").strip()
        analysis_stage = str(hb.get("analysis_stage") or "").strip()
        dual_pass_mode = str(hb.get("dual_pass_mode") or "").strip()
        if status == "analyzing" and age < 180:
            if engine == "cli" or analysis_stage == "cli_deep":
                analyzing_msg = f"{agent_name} · CLI 深度核查中（单段直出精确结果）..."
            elif analysis_stage == "fast":
                analyzing_msg = f"{agent_name} · 快检分析中..."
            elif analysis_stage == "slow":
                analyzing_msg = f"{agent_name} · 后台深度核验代码行号..."
            else:
                analyzing_msg = f"{agent_name} 正在查代码并分析需求..."
            return {
                "connected": True,
                "status": "analyzing",
                "analysis_stage": analysis_stage,
                "dual_pass_mode": dual_pass_mode,
                "agent_name": agent_name,
                "managed": managed,
                "engine": engine,
                "provider": provider,
                "message": analyzing_msg,
                "age_sec": round(age, 1),
            }
        if status == "listening" and age < 20:
            suffix = "（CLI 深度模式）" if engine == "cli" else ("（快慢双通道）" if dual_pass_mode == "dual_pass" else "")
            return {
                "connected": True,
                "status": "listening",
                "analysis_stage": analysis_stage,
                "dual_pass_mode": dual_pass_mode,
                "agent_name": agent_name,
                "managed": managed,
                "engine": engine,
                "provider": provider,
                "message": f"{agent_name} 已接入，实时监听中{suffix}",
                "age_sec": round(age, 1),
            }
        return {
            "connected": False,
            "status": "idle",
            "agent_name": agent_name,
            "managed": managed,
            "engine": engine,
            "provider": provider,
            "message": f"{agent_name} 暂未处于监听循环（可随时重新接入）",
            "age_sec": round(age, 1),
        }

    def record_conversation_id(self, conv_id: str) -> None:
        if not self.copilot_dir:
            return
        session_file = self.copilot_dir / "session.json"
        data = _read_json(session_file, {})
        data["conversation_id"] = conv_id
        data["updated_at"] = _now_iso()
        _atomic_write_json(session_file, data)

    def get_state_snapshot(self) -> Dict[str, Any]:
        session = {}
        if self.copilot_dir:
            session = _read_json(self.copilot_dir / "session.json", {})
        return {
            "current_workspace": str(self.current_workspace) if self.current_workspace else "",
            "workspace_name": self.current_workspace.name if self.current_workspace else "",
            "copilot_dir": str(self.copilot_dir) if self.copilot_dir else "",
            "recent_workspaces": self.config.get("recent_workspaces", []),
            "settings": self.get_public_settings(),
            "my_profile": self.get_my_profile(),
            "session": session,
            "transcript": self.get_transcript(),
            "analysis": self.get_analysis(),
            "prd_markdown": self.get_prd_markdown(),
            "agent_status": self.get_agent_status(),
            "archive_count": len(self.list_archives()),
            "hotwords": self.get_workspace_hotwords(allow_sync_scan=False),
            "repo_map": self.get_repo_map_status(),
            "linked_repos": self.get_linked_repos_with_status(),
            "memory_ledger": self.get_memory_ledger_status(),
        }
