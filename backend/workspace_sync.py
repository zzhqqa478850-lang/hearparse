from __future__ import annotations

import json
import os
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.paths import get_bundle_dir, get_config_file, get_user_data_dir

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
        self._last_trigger_ts: float = 0.0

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
                "ai_api_enable_tools": True,
                "quick_hotkey": "Ctrl+Alt+L",
                "prompt_on_stop": True,
                "telemetry_enabled": True,
                "telemetry_install_id": "",
                "telemetry_last_ping_date": "",
                "telemetry_last_meeting_date": "",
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
        cfg.setdefault("ai_api_enable_tools", True)
        cfg.setdefault("quick_hotkey", "Ctrl+Alt+L")
        cfg.setdefault("prompt_on_stop", True)
        cfg.setdefault("telemetry_enabled", True)
        cfg.setdefault("telemetry_install_id", "")
        cfg.setdefault("telemetry_last_ping_date", "")
        cfg.setdefault("telemetry_last_meeting_date", "")
        return cfg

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
            "ai_api_key_set": bool(raw_key),
            "ai_api_key_masked": masked,
            "ai_api_enable_tools": bool(self.config.get("ai_api_enable_tools", True)),
            "quick_hotkey": self.config.get("quick_hotkey", "Ctrl+Alt+L"),
            "prompt_on_stop": bool(self.config.get("prompt_on_stop", True)),
            "telemetry_enabled": bool(self.config.get("telemetry_enabled", True)),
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
            "quick_hotkey",
        }
        bool_keys = {
            "use_hf_mirror",
            "auto_trigger_enabled",
            "ai_auto_connect",
            "ai_api_enable_tools",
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
            "ai_api_enable_tools",
            "quick_hotkey",
            "prompt_on_stop",
            "telemetry_enabled",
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

        if "auto_trigger_enabled" in updates and updates["auto_trigger_enabled"] is not None:
            self.auto_trigger_enabled = bool(updates["auto_trigger_enabled"])
        self.save_config()
        if profile_changed:
            self.sync_profile_to_workspace()
        return self.config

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
                    "summary": "等待 Antigravity 接入分析会议内容...",
                    "open_questions": [],
                    "code_conflicts": [],
                    "confirmed_requirements": [],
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
                f"> 状态：等待会议讨论并由 Antigravity 结合代码库生成\n",
                encoding="utf-8",
            )

        # Restore entry counter from existing transcript
        entries = self.get_transcript()
        self.entry_counter = entries[-1]["id"] if entries else 0
        self._entries_since_trigger = 0
        self._last_trigger_ts = time.time()

        # Save to recent workspaces
        recent: List[str] = [p for p in self.config.get("recent_workspaces", []) if p != str(target)]
        recent.insert(0, str(target))
        self.config["recent_workspaces"] = recent[:12]
        self.config["current_workspace"] = str(target)
        self.save_config()

        return self.get_state_snapshot()

    def append_transcript(
        self,
        speaker: str,
        text: str,
        source: str = "asr",
        is_me: Optional[bool] = None,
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

        self.entry_counter += 1
        entry = {
            "id": self.entry_counter,
            "ts": datetime.now().strftime("%H:%M:%S"),
            "full_ts": _now_iso(),
            "speaker": speaker_label,
            "is_me": resolved_is_me,
            "speaker_role": speaker_role,
            "source": source,
            "text": text,
        }

        jsonl_path = self.copilot_dir / "transcript.jsonl"
        with jsonl_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

        md_path = self.copilot_dir / "live_transcript.md"
        with md_path.open("a", encoding="utf-8") as f:
            f.write(f"- **[{entry['ts']}] [{speaker_label}]** {text}\n")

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
                "summary": summary_text,
                "open_questions": [],
                "code_conflicts": [],
                "confirmed_requirements": [],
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
        self._last_trigger_ts = time.time()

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
            archive_dir = self.copilot_dir / "archive"
            archive_dir.mkdir(parents=True, exist_ok=True)
            archived_id = self._next_archive_id(archive_dir)
            slot = archive_dir / archived_id
            slot.mkdir(parents=True, exist_ok=True)
            for fname in ("live_transcript.md", "transcript.jsonl", "analysis.json", "PRD_draft.md"):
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
                "summary": str(analysis.get("summary") or "").strip()[:240],
                "exported_prd_path": exported_path,
            }
            _atomic_write_json(slot / "meta.json", meta)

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
        self._last_trigger_ts = time.time()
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
        default = {
            "updated_at": "",
            "last_processed_entry_id": 0,
            "summary": "请先选择工作区并启动语音收听",
            "open_questions": [],
            "code_conflicts": [],
            "confirmed_requirements": [],
        }
        if not self.copilot_dir:
            return default
        return _read_json(self.copilot_dir / "analysis.json", default)

    def toggle_question_resolved(self, qid: str) -> Dict[str, Any]:
        if not self.copilot_dir:
            raise ValueError("请先选择一个工作区")
        analysis = self.get_analysis()
        for q in analysis.get("open_questions", []):
            if str(q.get("id")) == str(qid):
                q["resolved"] = not bool(q.get("resolved", False))
                break
        _atomic_write_json(self.copilot_dir / "analysis.json", analysis)
        return analysis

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
            # Build a clean fallback markdown from structured analysis + transcript
            lines = [
                f"# {self.current_workspace.name} 会议需求文档",
                "",
                f"- 导出时间：{_now_iso()}",
                f"- 工作区：`{self.current_workspace}`",
                "",
                "## 1. 会议摘要",
                analysis.get("summary") or "暂无摘要",
                "",
                "## 2. 已明确需求",
            ]
            reqs = analysis.get("confirmed_requirements") or []
            if reqs:
                for idx, r in enumerate(reqs, 1):
                    owner_type = (r.get("owner_type") or "unassigned").lower()
                    owner_name = (r.get("owner") or "").strip()
                    if owner_type == "me":
                        owner_tag = f"【归我: {owner_name or self.get_my_profile()['display_label']}】"
                    elif owner_type == "other":
                        owner_tag = f"【他人: {owner_name or '其他同事'}】"
                    else:
                        owner_tag = "【待认领】"
                    lines.append(f"{idx}. {owner_tag} **[{r.get('module', '通用')}]** {r.get('content', '')}")
            else:
                lines.append("- 暂无")

            lines.extend(["", "## 3. 待确认问题"])
            qs = analysis.get("open_questions") or []
            if qs:
                for q in qs:
                    mark = "x" if q.get("resolved") else " "
                    lines.append(f"- [{mark}] ({q.get('priority', 'medium')}) {q.get('question', '')} — {q.get('reason', '')}")
            else:
                lines.append("- 暂无")

            lines.extend(["", "## 4. 代码冲突与技术风险"])
            cs = analysis.get("code_conflicts") or []
            if cs:
                for c in cs:
                    lines.append(f"- **{c.get('title', '')}** (`{c.get('file', '')}`): {c.get('detail', '')}")
            else:
                lines.append("- 暂无")

            lines.extend(["", "## 5. 原始语音转写记录", ""])
            for e in self.get_transcript(limit=1000):
                lines.append(f"- **[{e.get('ts')}] [{e.get('speaker')}]** {e.get('text')}")
            prd_content = "\n".join(lines) + "\n"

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
        if status == "analyzing" and age < 180:
            return {
                "connected": True,
                "status": "analyzing",
                "agent_name": agent_name,
                "managed": managed,
                "engine": engine,
                "provider": provider,
                "message": f"{agent_name} 正在查代码并分析需求...",
                "age_sec": round(age, 1),
            }
        if status == "listening" and age < 20:
            return {
                "connected": True,
                "status": "listening",
                "agent_name": agent_name,
                "managed": managed,
                "engine": engine,
                "provider": provider,
                "message": f"{agent_name} 已接入，实时监听中",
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
        }
