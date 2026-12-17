"""Managed dual-engine instant AI runner for 听析 (HearParse).

Eliminates manual desktop-client switching and prompt copy-pasting during
impromptu meetings by supporting two zero-friction managed engines:

- Engine A (`cli`): Spawns an already-installed local AI coding CLI headless
  inside the target workspace (Antigravity `agy`, Claude Code `claude`,
  OpenAI `codex`, Google `gemini`, or a user-defined command template).
  Zero API key configuration; reuses the user's existing CLI login/subscription
  with read-only workspace inspection and multi-turn session resumption.
- Engine B (`api`): Direct OpenAI-compatible HTTP client (BYOK: DeepSeek,
  OpenAI, Gemini OpenAI-compat, Qwen, Zhipu GLM, SiliconFlow, custom, or free
  local Ollama / LM Studio) equipped with bounded, strictly read-only workspace
  tools (`list_dir`, `search_code`, `read_file`).

Both engines persist validated results atomically through HearParse's own
`write_analysis_and_prd()` so business source code is never modified.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shlex
import shutil
import subprocess
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import httpx

from backend.memory_ledger import recall_relevant_decisions
from backend.workspace_tools import (
    ANALYSIS_JSON_SCHEMA,
    OPENAI_READONLY_TOOLS,
    execute_readonly_tool,
    format_offset_mmss,
    gather_keyword_context,
    list_dir,
    normalize_and_merge_analysis,
    parse_analysis_payload,
    settle_analysis_fast_cards,
    write_analysis_and_prd,
)

logger = logging.getLogger("hearparse.ai_runner")

CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
CLI_TURN_TIMEOUT_SEC = 180.0
API_REQUEST_TIMEOUT_SEC = 90.0
FAST_PASS_TIMEOUT_SEC = 25.0
SLOW_PASS_TIMEOUT_SEC = 120.0
HEARTBEAT_INTERVAL_SEC = 5.0
API_KEY_KEEP_SENTINEL = "__KEEP__"

API_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "deepseek",
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "key_required": True,
        "badge": "高性价比 · 推荐",
        "hint": "DeepSeek 官方开放平台（deepseek-chat 速度快，适合会议实时追问）。",
    },
    {
        "id": "gemini_oai",
        "name": "Gemini（OpenAI 兼容）",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-flash",
        "key_required": True,
        "badge": "极速",
        "hint": "Google AI Studio Key，gemini-2.5-flash 首轮响应快。",
    },
    {
        "id": "openai",
        "name": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "key_required": True,
        "badge": "稳定",
        "hint": "OpenAI 官方或兼容中转（可在下方修改 Base URL）。",
    },
    {
        "id": "qwen",
        "name": "通义千问（百炼）",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-plus",
        "key_required": True,
        "badge": "国内直连",
        "hint": "阿里云百炼 DashScope 兼容模式，中文需求提炼准确。",
    },
    {
        "id": "zhipu",
        "name": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "default_model": "glm-4-flash",
        "key_required": True,
        "badge": "国内直连",
        "hint": "智谱开放平台，glm-4-flash 延迟低。",
    },
    {
        "id": "siliconflow",
        "name": "硅基流动 SiliconFlow",
        "base_url": "https://api.siliconflow.cn/v1",
        "default_model": "Qwen/Qwen2.5-7B-Instruct",
        "key_required": True,
        "badge": "国内直连",
        "hint": "兼容多家开源模型，支持轻量快模型。",
    },
    {
        "id": "ollama",
        "name": "Ollama（本机离线免费）",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5-coder:7b",
        "key_required": False,
        "badge": "本地免费 · 零上传",
        "hint": "连接本机 Ollama 服务，API Key 可留空，完全离线免费。",
    },
    {
        "id": "lmstudio",
        "name": "LM Studio（本机离线免费）",
        "base_url": "http://127.0.0.1:1234/v1",
        "default_model": "local-model",
        "key_required": False,
        "badge": "本地免费 · 零上传",
        "hint": "连接本机 LM Studio Local Server，API Key 可留空。",
    },
    {
        "id": "custom",
        "name": "自定义 OpenAI 兼容",
        "base_url": "",
        "default_model": "",
        "key_required": False,
        "badge": "通用协议",
        "hint": "填写任意支持 /chat/completions 的接口地址与模型名。",
    },
]

CLI_PROVIDER_META: List[Dict[str, str]] = [
    {
        "id": "agy",
        "name": "Antigravity CLI",
        "binary": "agy",
        "badge": "免 Key · 推荐",
        "model_placeholder": "留空用默认，或填如 gemini-4-neon-low",
        "tip": "复用本机已登录的 Antigravity CLI（只读 plan 模式 + 自动续接会话上下文）。",
    },
    {
        "id": "claude",
        "name": "Claude Code CLI",
        "binary": "claude",
        "badge": "免 Key · 复用订阅",
        "model_placeholder": "留空用默认，或填 sonnet / haiku",
        "tip": "复用本机 Claude Code CLI（严格限定 Read/Grep/Glob 只读工具 + 自动续聊）。",
    },
    {
        "id": "codex",
        "name": "Codex CLI",
        "binary": "codex",
        "badge": "免 Key · 复用订阅",
        "model_placeholder": "留空用默认，或填模型名",
        "tip": "复用本机 OpenAI Codex CLI（read-only 沙箱模式 + 自动续接 thread）。",
    },
    {
        "id": "gemini",
        "name": "Gemini CLI",
        "binary": "gemini",
        "badge": "免 Key · 复用账号",
        "model_placeholder": "留空用默认，或填 gemini-2.5-flash",
        "tip": "复用本机 Google Gemini CLI（只读提示词 + JSON 输出）。",
    },
    {
        "id": "custom",
        "name": "自定义 CLI",
        "binary": "",
        "badge": "高级",
        "model_placeholder": "（由自定义命令决定）",
        "tip": "填任意从 stdin 读取提示词并输出 JSON 到 stdout 的命令（支持 {workspace} 占位符）。",
    },
]

_CLI_DISPLAY_MAP = {m["id"]: m["name"] for m in CLI_PROVIDER_META}
_PRESET_MAP = {p["id"]: p for p in API_PRESETS}


def mask_api_key(key: str) -> str:
    raw = (key or "").strip()
    if not raw:
        return ""
    if len(raw) <= 8:
        return "••••" + raw[-2:] if len(raw) > 2 else "••••"
    return f"{raw[:4]}••••{raw[-4:]}"


def is_local_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").strip().lower()
    except Exception:
        return False
    return host in ("127.0.0.1", "localhost", "::1", "0.0.0.0")


def normalize_chat_completions_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return ""
    if url.lower().endswith("/chat/completions"):
        return url
    return url + "/chat/completions"


def _candidate_cli_paths(provider_id: str) -> List[Path]:
    home = Path.home()
    out: List[Path] = []
    if sys.platform == "win32":
        local_app = Path(os.environ.get("LOCALAPPDATA") or (home / "AppData" / "Local"))
        roaming_app = Path(os.environ.get("APPDATA") or (home / "AppData" / "Roaming"))
        if provider_id == "agy":
            out.extend([
                local_app / "agy" / "bin" / "agy.exe",
                home / ".local" / "bin" / "agy.exe",
            ])
        elif provider_id == "claude":
            out.extend([
                home / ".local" / "bin" / "claude.exe",
                local_app / "Programs" / "claude" / "claude.exe",
                roaming_app / "npm" / "claude.cmd",
                roaming_app / "npm" / "claude.exe",
                roaming_app / "npm" / "claude.ps1",
            ])
        elif provider_id == "codex":
            out.extend([
                home / ".local" / "bin" / "codex.exe",
                local_app / "Programs" / "codex" / "codex.exe",
                roaming_app / "npm" / "codex.cmd",
                roaming_app / "npm" / "codex.exe",
                roaming_app / "npm" / "codex.ps1",
            ])
        elif provider_id == "gemini":
            out.extend([
                home / ".local" / "bin" / "gemini.exe",
                roaming_app / "npm" / "gemini.cmd",
                roaming_app / "npm" / "gemini.exe",
                roaming_app / "npm" / "gemini.ps1",
            ])
    else:
        for d in (home / ".local" / "bin", Path("/usr/local/bin"), Path("/opt/homebrew/bin")):
            out.append(d / provider_id)
    return out


def resolve_cli_binary(provider_id: str) -> str:
    """Finds the best executable path for `provider_id`, preferring `.exe` > `.cmd` > `.ps1` on Windows."""
    if provider_id == "custom":
        return ""
    if sys.platform == "win32":
        for ext in (".exe", ".cmd", ".bat", ".com", ".ps1"):
            found = shutil.which(provider_id + ext)
            if found and Path(found).is_file():
                return str(Path(found).resolve())
    found_plain = shutil.which(provider_id)
    if found_plain and Path(found_plain).is_file():
        p = Path(found_plain).resolve()
        # Avoid POSIX shell shim next to `.cmd` on Windows
        if sys.platform == "win32" and p.suffix == "":
            for alt_ext in (".exe", ".cmd", ".bat", ".ps1"):
                alt = p.with_suffix(alt_ext)
                if alt.is_file():
                    return str(alt)
        else:
            return str(p)
    for cand in _candidate_cli_paths(provider_id):
        if cand.is_file():
            return str(cand.resolve())
    return ""


def detect_local_clis(custom_cmd: str = "") -> List[Dict[str, Any]]:
    """Returns metadata + availability status for all supported local AI CLIs."""
    items: List[Dict[str, Any]] = []
    for meta in CLI_PROVIDER_META:
        pid = meta["id"]
        if pid == "custom":
            cmd_txt = (custom_cmd or "").strip()
            items.append({
                **meta,
                "available": bool(cmd_txt),
                "path": cmd_txt,
                "kind": "custom",
            })
            continue
        path = resolve_cli_binary(pid)
        items.append({
            **meta,
            "available": bool(path),
            "path": path,
            "kind": Path(path).suffix.lower().lstrip(".") if path else "",
        })
    return items


def _wrap_executable(binary_path: str, args: List[str]) -> Tuple[List[str], bool]:
    """Wraps `.cmd`/`.bat`/`.ps1` safely on Windows. Returns `(argv, is_native_exe)`."""
    low = binary_path.lower()
    if sys.platform == "win32":
        if low.endswith(".ps1"):
            return (
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", binary_path, *args],
                False,
            )
        if low.endswith((".cmd", ".bat")):
            # Try unwrapping standard npm shim (`node.exe` + `cli.js`) if simple,
            # otherwise call via `cmd.exe /d /s /c`.
            unwrapped = _try_unwrap_npm_cmd(Path(binary_path))
            if unwrapped:
                return [*unwrapped, *args], True
            return ["cmd.exe", "/d", "/s", "/c", binary_path, *args], False
    return [binary_path, *args], True


def _try_unwrap_npm_cmd(cmd_file: Path) -> Optional[List[str]]:
    """Directly resolves standard npm `.cmd` wrappers to native `[exe]` or `[node.exe, script.js]`."""
    try:
        content = cmd_file.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    import re

    # Case 1: direct native executable shim (e.g. `@anthropic-ai\claude-code\bin\claude.exe`)
    m_exe = re.search(r'"%dp0%\\([^"]+\.exe)"', content, re.IGNORECASE)
    if m_exe:
        exe_path = (cmd_file.parent / m_exe.group(1)).resolve()
        if exe_path.is_file():
            return [str(exe_path)]

    # Case 2: standard Node.js script shim (`"%dp0%\node_modules\...\cli.js"`)
    m_js = re.search(r'"%dp0%\\([^"]+\.(?:c?m?js))"', content, re.IGNORECASE)
    if not m_js:
        return None
    script = (cmd_file.parent / m_js.group(1)).resolve()
    if not script.is_file():
        return None
    local_node = cmd_file.parent / "node.exe"
    node_bin = str(local_node) if local_node.is_file() else (shutil.which("node.exe") or shutil.which("node") or "")
    if not node_bin:
        return None
    return [node_bin, str(script)]


def _format_profile_section(my_profile: Optional[Dict[str, Any]]) -> str:
    p = my_profile or {}
    label = str(p.get("display_label") or "我").strip() or "我"
    name = str(p.get("name") or "").strip()
    aliases = p.get("aliases") or []
    role = str(p.get("role") or "").strip()
    parts = [f"发言标签 `{label}`"]
    if name:
        parts.append(f"真实姓名 `{name}`")
    if aliases:
        parts.append(f"别名/简称 `{'、'.join(aliases)}`")
    if role:
        parts.append(f"岗位职责 `{role}`")
    return "，".join(parts)


def _format_entries(entries: List[Dict[str, Any]]) -> str:
    if not entries:
        return "(暂无转写记录)"
    rows: List[str] = []
    for e in entries:
        mmss = format_offset_mmss(e.get("offset_sec"))
        ts_lbl = f"{e.get('ts', '')} · {mmss}" if mmss else str(e.get("ts", ""))
        rows.append(f"#{int(e.get('id', 0))} [{ts_lbl}] [{e.get('speaker', '')}] {e.get('text', '')}")
    return "\n".join(rows)


def _compact_existing_analysis(analysis: Optional[Dict[str, Any]]) -> str:
    if not analysis or not isinstance(analysis, dict):
        return "{}"
    slim = {
        "last_processed_entry_id": analysis.get("last_processed_entry_id", 0),
        "summary": analysis.get("summary", ""),
        "open_questions": analysis.get("open_questions", []),
        "code_conflicts": analysis.get("code_conflicts", []),
        "confirmed_requirements": analysis.get("confirmed_requirements", []),
        "rejected_decisions": analysis.get("rejected_decisions", []),
    }
    return json.dumps(slim, ensure_ascii=False)


def _format_hotwords_section(hotwords_info: Optional[Dict[str, Any]]) -> str:
    if not isinstance(hotwords_info, dict):
        return ""
    manual = [str(x).strip() for x in (hotwords_info.get("manual") or []) if str(x).strip()]
    auto_terms = [
        str(x).strip()
        for x in (hotwords_info.get("auto") or hotwords_info.get("candidates") or [])
        if str(x).strip()
    ]
    manual_lower = {x.lower() for x in manual}
    auto_dedup = [x for x in auto_terms if x.lower() not in manual_lower]
    lines: List[str] = []
    if manual:
        lines.append("- 用户自定义热词（人名/业务黑话，语音同音字或缩写偏差时优先按此纠偏）：" + "、".join(manual[:40]))
    if auto_dedup:
        lines.append("- 代码索引自动提取术语（数据表/核心类/路由词，供中英混杂纠偏参考）：" + "、".join(auto_dedup[:32]))
    return "\n".join(lines)


def _hotwords_signature(hotwords_info: Optional[Dict[str, Any]]) -> str:
    if not isinstance(hotwords_info, dict):
        return ""
    manual = [str(x).strip() for x in (hotwords_info.get("manual") or []) if str(x).strip()][:40]
    auto_terms = [
        str(x).strip()
        for x in (hotwords_info.get("auto") or hotwords_info.get("candidates") or [])
        if str(x).strip()
    ][:32]
    if not manual and not auto_terms:
        return ""
    return json.dumps({"m": manual, "a": auto_terms}, ensure_ascii=False, separators=(",", ":"))


def _extract_fast_hints(merged_fast: Dict[str, Any], raw_candidate: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Extracts Fast Pass preliminary card IDs/titles and suspected files to guide Slow Pass."""
    fast_cards: List[Dict[str, str]] = []
    suspected: List[str] = []
    seen_files: set[str] = set()

    def _add_file(f: str) -> None:
        s = str(f or "").strip().strip("`")
        if s and s not in seen_files and len(suspected) < 12:
            seen_files.add(s)
            suspected.append(s)

    if isinstance(raw_candidate, dict):
        raw_sf = raw_candidate.get("suspected_files")
        if isinstance(raw_sf, list):
            for f in raw_sf:
                _add_file(str(f or ""))

    for q in merged_fast.get("open_questions") or []:
        if isinstance(q, dict) and q.get("confidence_stage") == "fast":
            fast_cards.append({"category": "open_question", "id": str(q.get("id") or ""), "text": str(q.get("question") or "")[:100]})
            for rf in q.get("related_files") or []:
                _add_file(rf)
    for c in merged_fast.get("code_conflicts") or []:
        if isinstance(c, dict) and c.get("confidence_stage") == "fast":
            fast_cards.append({"category": "code_conflict", "id": str(c.get("id") or ""), "text": str(c.get("title") or "")[:100]})
            if c.get("file"):
                _add_file(c["file"])
    for r in merged_fast.get("confirmed_requirements") or []:
        if isinstance(r, dict) and r.get("confidence_stage") == "fast":
            fast_cards.append({"category": "confirmed_requirement", "id": str(r.get("id") or ""), "text": str(r.get("content") or "")[:100]})
            for rf in r.get("related_files") or []:
                _add_file(rf)

    return {"fast_cards": fast_cards[:12], "suspected_files": suspected}


def _format_linked_repos_section(linked_repos: Optional[List[Dict[str, Any]]], *, include_paths: bool = False) -> str:
    enabled = [
        r for r in (linked_repos or [])
        if isinstance(r, dict) and r.get("enabled", True) and r.get("alias") and r.get("path")
    ]
    if not enabled:
        return ""
    lines: List[str] = []
    for r in enabled:
        alias = str(r["alias"]).strip()
        if include_paths:
            lines.append(f"- `[{alias}]` -> `{r['path']}`（只读，严禁写入）")
        else:
            lines.append(f"- `[{alias}]`（关联只读仓，引用代码请使用 `[{alias}]/相对路径:行号`，工具调用传 `repo=\"{alias}\"` 或 `repo=\"*\"`）")
    return "\n".join(lines)


def build_fast_api_messages(
    workspace: Path,
    my_profile: Optional[Dict[str, Any]],
    all_entries: List[Dict[str, Any]],
    new_entries: List[Dict[str, Any]],
    existing_analysis: Dict[str, Any],
    reason: str,
    *,
    repo_map: str = "",
    hotwords_info: Optional[Dict[str, Any]] = None,
    linked_repos: Optional[List[Dict[str, Any]]] = None,
    history_context: str = "",
) -> List[Dict[str, Any]]:
    """Builds a compact single-shot Fast Pass prompt (no Tool Calling, target latency 2-3s)."""
    latest_id = int(all_entries[-1]["id"]) if all_entries else 0
    recent_entries = all_entries[-28:]
    map_block = (repo_map or "").strip() or "(索引预热中)"
    hw_section = _format_hotwords_section(hotwords_info)
    linked_section = _format_linked_repos_section(linked_repos, include_paths=False)
    multi_repo_rule = (
        "- 引用关联只读仓库文件时必须保留 `[alias]/相对路径` 前缀（例如 `[web-admin]/src/api/order.ts`）；主仓文件保持原相对路径。\n"
        if linked_section
        else ""
    )
    history_rule = (
        "- 若当前讨论推翻了下方历史会议已定结论或重提了已否决方案，请在 `code_conflicts` 中标出 "
        "`conflict_type`（`\"history_decision\"` 或 `\"history_rejected\"`）与 `history_ref`（必须严格引用下方真实 `archive_id`，切勿编造）。\n"
        if history_context
        else ""
    )
    sys_msg = (
        "你是「听析 (HearParse)」快检通道（Fast Pass）实时会议助手，目标是在 2-3 秒内给出初步预警。\n"
        f"本人身份：{_format_profile_section(my_profile)}。\n"
        "快检规则：\n"
        "- 不需要调用任何工具，仅依据下方紧凑代码索引摘要与热词快速识别：\n"
        "  1) 需要当场向对方追问的模糊点/边界缺口（`open_questions`）；\n"
        "  2) 与索引中的表结构/接口/模块明显潜在冲突点（`code_conflicts`）；\n"
        "  3) 已明确敲定的结论（`confirmed_requirements`）或已明确否决的方案（`rejected_decisions`）。\n"
        f"{multi_repo_rule}"
        f"{history_rule}"
        "- 切勿编造不确定的代码行号；可附加可选数组 `suspected_files` 列出值得后台慢通道优先深度查阅的相对路径。\n"
        "- 保留已有分析中的 `resolved: true` 与既有条目 ID；新增快检条目请分配简洁稳定 ID（如 `q_fast_1`、`c_fast_1`）。\n"
        "- 只输出一个合法纯 JSON 对象（不要多余说明文字），格式遵循：\n"
        f"{SCHEMA_GUIDE_TEXT}"
    )
    user_parts = [
        f"工作区：{workspace.name} · 触发：{reason} · 最新条目：#{latest_id}",
        f"### 紧凑代码索引摘要（Index Summary）\n{map_block}",
    ]
    if linked_section:
        user_parts.append(f"### 关联只读仓库\n{linked_section}")
    if history_context:
        user_parts.append(history_context)
    if hw_section:
        user_parts.append(f"### 项目热词 / 术语表\n{hw_section}")
    user_parts.extend([
        f"### 已有分析结果\n```json\n{_compact_existing_analysis(existing_analysis)}\n```",
        f"### 最近语音转写（{len(recent_entries)} 条）\n{_format_entries(recent_entries)}",
        f"### 本轮新增发言\n{_format_entries(new_entries) if new_entries else '(复核)'}",
        f"请立刻输出紧凑纯 JSON（可附 `suspected_files: [...]`，`last_processed_entry_id` = {latest_id}）。",
    ])
    return [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]


SCHEMA_GUIDE_TEXT = """{
  "summary": "2-3句话概括当前会议核心诉求与确认进度",
  "last_processed_entry_id": 12,
  "open_questions": [
    {
      "id": "q1",
      "priority": "high",
      "question": "需要向对方直接追问清楚的具体问题",
      "reason": "结合原话时间戳(如 10:15:20 或 #5)与真实代码说明原因",
      "related_files": ["src/example.py"],
      "resolved": false
    }
  ],
  "code_conflicts": [
    {
      "id": "c1",
      "severity": "warning",
      "title": "代码冲突、架构风险或推翻历史拍板简述",
      "detail": "具体与现有代码/表结构或往期历史决策哪里冲突及建议方案",
      "file": "src/example.py",
      "conflict_type": "code",
      "history_ref": null
    }
  ],
  "confirmed_requirements": [
    {
      "id": "r1",
      "module": "所属模块",
      "owner_type": "me",
      "owner": "负责人称呼",
      "owner_reason": "对方点名 / 我方认领 / 匹配岗位职责",
      "content": "双方已敲定的明确需求",
      "related_files": ["src/example.py"],
      "source_entry_ids": [3, 5]
    }
  ],
  "rejected_decisions": [
    {
      "id": "d1",
      "proposal": "讨论过但最终被否决/放弃/推翻的方案",
      "reason": "否决或暂缓的具体原因",
      "source_entry_ids": [4, 6]
    }
  ]
}"""


def build_cli_prompt(
    workspace: Path,
    my_profile: Optional[Dict[str, Any]],
    all_entries: List[Dict[str, Any]],
    new_entries: List[Dict[str, Any]],
    existing_analysis: Dict[str, Any],
    is_resume: bool,
    reason: str,
    *,
    repo_map: str = "",
    hotwords_info: Optional[Dict[str, Any]] = None,
    hotwords_updated: bool = False,
    linked_repos: Optional[List[Dict[str, Any]]] = None,
    history_context: str = "",
) -> str:
    """Builds a tight, read-only prompt for headless CLI turns (returns pure JSON on stdout)."""
    latest_id = int(all_entries[-1]["id"]) if all_entries else 0
    resolved_ids = [
        str(q.get("id"))
        for q in (existing_analysis.get("open_questions") or [])
        if isinstance(q, dict) and q.get("resolved") and q.get("id")
    ]
    hw_section = _format_hotwords_section(hotwords_info)
    if is_resume:
        delta_block = _format_entries(new_entries) if new_entries else "(无新增条目，请复核当前上下文)"
        resolved_note = (
            f"\n用户已在界面勾选 resolved=true 的问题 ID：{', '.join(resolved_ids)}（必须保持 resolved=true）。"
            if resolved_ids
            else ""
        )
        hw_update_block = ""
        if hotwords_updated:
            body = hw_section or "- （用户已清空项目自定义热词，仅按当前对话与代码上下文理解）"
            hw_update_block = f"\n\n### 更新后的项目热词/术语表（本轮起生效）\n{body}"
        hist_resume_block = f"\n\n{history_context}" if history_context else ""
        return (
            f"【听析增量更新 · 触发原因：{reason} · 最新条目 #{latest_id}】\n"
            f"保持严格只读（不要修改任何业务代码，也不要运行监听脚本）。"
            f"结合新增语音，如有涉及新的模块/接口/字段请快速只读查阅工作区代码核实；"
            f"若推翻/否决了某项方案请记入 `rejected_decisions`（不要混入 `confirmed_requirements`），"
            f"已拍板需求尽量附 `related_files` 与 `source_entry_ids` 原话数字编号。{resolved_note}"
            f"{hw_update_block}{hist_resume_block}\n\n"
            f"### 新增语音转写\n{delta_block}\n\n"
            f"请直接输出更新后的**完整**纯 JSON 对象（不要 markdown 围栏、不要多余解释），"
            f"`last_processed_entry_id` 设为 {latest_id}，字段与上一轮一致。"
        )

    recent_entries = all_entries[-80:]
    map_block = (repo_map or "").strip() or f"```\n{list_dir(workspace, '.', depth=2, limit=70)}\n```"
    hw_block = f"\n\n### 项目热词 / 术语表（纠偏参考）\n{hw_section}" if hw_section else ""
    linked_section = _format_linked_repos_section(linked_repos, include_paths=True)
    linked_block = (
        f"\n\n### 关联只读仓库（严禁写入，引用文件时请用 `[alias]/相对路径:行号`）\n{linked_section}"
        if linked_section
        else ""
    )
    history_block = f"\n\n{history_context}" if history_context else ""
    return (
        f"你是「听析 (HearParse)」实时会议需求旁听助手，当前工作区：`{workspace}`。\n\n"
        f"### 硬性规则\n"
        f"1. **严格只读**：严禁修改、创建或删除工作区及关联仓库内的任何文件（由听析主程序负责原子写入 `analysis.json` 与 `PRD_draft.md`），"
        f"**也不要**启动 `hearparse-wait` / `wait_for_meeting_update.py` 监听脚本。\n"
        f"2. **本人身份**：{_format_profile_section(my_profile)}。\n"
        f"3. **双通道角色**：\n"
        f"   - `[对方发言]` 为对方/需求方（主要需求来源），提炼业务诉求、模糊点、任务指派（注意语音同音字，如把姓名或术语识别为近音字）。\n"
        f"   - `[我]` / `[姓名(我)]` 为本人：识别主动认领（`owner_type: \"me\"`）、已追问且对方明确答复的问题（标 `resolved: true` 并沉淀到 `confirmed_requirements`）、核查本人口头技术判断是否有偏差。\n"
        f"   - 若同一时间 `[对方发言]` 与本人发言高度重复（外放串音），以 `[对方发言]` 为准。\n"
        f"4. **借助 Repo Map 快速查代码**：优先根据下方项目结构索引直奔目标文件，只查阅与当前讨论直接相关的少量文件（保持快速响应），核对字段/接口/表结构冲突与边界缺口。\n"
        f"5. **溯源与原话编号**：在 `open_questions[].reason` 中尽量引用原话时间或编号（如 `10:15:20` 或 `#3`）；在 `confirmed_requirements[]` 中尽量填写关联代码路径 `related_files` 和原话数字 ID 数组 `source_entry_ids`。\n"
        f"6. **沉淀被否决方案**：讨论过但最终被明确否决、推翻、砍掉或放弃的方案，写入 `rejected_decisions[]`（含 `proposal`、`reason`、`source_entry_ids`），切勿混入 `confirmed_requirements[]`。\n"
        f"7. **历史决策冲突预警**：若下方提供了历史会议记录且当前讨论推翻往期拍板或重提已否决方案，请在 `code_conflicts[]` 中写入 `conflict_type`（`\"history_decision\"` 或 `\"history_rejected\"`）和 `history_ref`（严格使用下方提供的真实 `archive_id`，切勿编造）。\n"
        f"8. **保留已勾选**：已有 `analysis.json` 中 `\"resolved\": true` 的问题必须保留为 `true`。\n"
        f"9. `owner_type` 仅允许 `\"me\"` / `\"other\"` / `\"unassigned\"`；`priority` 仅允许 `\"high\"`/`\"medium\"`/`\"low\"`；"
        f"`severity` 仅允许 `\"error\"`/`\"warning\"`/`\"info\"`。\n\n"
        f"### 工作区 Repo Map 摘要\n{map_block}"
        f"{linked_block}"
        f"{history_block}"
        f"{hw_block}\n\n"
        f"### 已有分析结果\n```json\n{_compact_existing_analysis(existing_analysis)}\n```\n\n"
        f"### 会议语音转写（最近 {len(recent_entries)} 条，最新 #{latest_id}）\n{_format_entries(recent_entries)}\n\n"
        f"### 本轮新增发言（触发原因：{reason}）\n"
        f"{_format_entries(new_entries) if new_entries else '(全量复核)'}\n\n"
        f"请**只输出一个合法的 UTF-8 JSON 对象**（不要额外说明文字），严格遵循：\n{SCHEMA_GUIDE_TEXT}"
    )


def build_api_messages(
    workspace: Path,
    my_profile: Optional[Dict[str, Any]],
    all_entries: List[Dict[str, Any]],
    new_entries: List[Dict[str, Any]],
    existing_analysis: Dict[str, Any],
    reason: str,
    use_tools: bool,
    extra_code_context: str = "",
    *,
    repo_map: str = "",
    hotwords_info: Optional[Dict[str, Any]] = None,
    fast_hints: Optional[Dict[str, Any]] = None,
    linked_repos: Optional[List[Dict[str, Any]]] = None,
    history_context: str = "",
) -> List[Dict[str, Any]]:
    latest_id = int(all_entries[-1]["id"]) if all_entries else 0
    recent_entries = all_entries[-80:]
    map_block = (repo_map or "").strip() or f"```\n{list_dir(workspace, '.', depth=2, limit=80)}\n```"
    hw_section = _format_hotwords_section(hotwords_info)
    linked_section = _format_linked_repos_section(linked_repos, include_paths=False)
    multi_repo_rule = (
        "- 涉及关联只读仓库时，引用路径请保留 `[alias]/相对路径:行号` 格式（例如 `[web-admin]/src/api/order.ts:42`）；调用 `search_code` 时可传 `repo=\"*\"` 跨仓检索，调用 `read_file` 可直接传 `[alias]/相对路径`。\n"
        if linked_section
        else ""
    )
    history_rule = (
        "- 若当前讨论推翻了下方历史会议已定结论或重提了往期已否决方案，请在 `code_conflicts[]` 中写入 `conflict_type`（`\"history_decision\"` 或 `\"history_rejected\"`）与 `history_ref`（必须原样使用下方真实的 `archive_id`，严禁编造）。\n"
        if history_context
        else ""
    )
    tool_hint = (
        "优先利用用户消息中的代码索引摘要与快检疑似文件直接定位目标文件，调用只读工具 `read_file`/`search_code`/`list_dir` 核查真实源码并补齐精确行号（`path:line_start` 及 `line_start`/`line_end`），精简在 1-4 次调用内完成。"
        if use_tools
        else "请结合下面提供的工作区代码索引摘要与关键词检索片段直接进行分析，尽量附带索引中的精确文件与行号。"
    )
    sys_msg = (
        "你是「听析 (HearParse)」实时会议需求旁听助手（深度核验通道）。\n"
        f"本人身份：{_format_profile_section(my_profile)}。\n"
        "双通道角色规则：\n"
        "- `[对方发言]` 为对方/需求方（主要需求来源）；识别任务指派与技术名词时注意结合项目热词纠偏中文语音同音字。\n"
        "- `[我]` 或 `[姓名(我)]` 为本人：识别主动认领（`owner_type: \"me\"`）、已追问并获明确答复的问题（标 `resolved: true` 并沉淀到 `confirmed_requirements`），并核实本人口头技术判断。\n"
        "- 同一时刻双通道高度重复的句子视为外放回声，以 `[对方发言]` 为准。\n"
        "- 已有 `open_questions` 中 `\"resolved\": true` 的条目必须保留为 `true`。\n"
        "- 讨论过但最终被否决/推翻/砍掉的方案记入 `rejected_decisions[]`（含 `proposal`、`reason`、`source_entry_ids`），不要混入 `confirmed_requirements[]`。\n"
        "- 在 `open_questions[].reason` 中尽量附上原话编号（如 `#3`）或时间戳（如 `10:15:20`）；在 `confirmed_requirements[]` 中尽量填写 `related_files` 与 `source_entry_ids`；核查到具体代码位置时尽量填写 `line_start`/`line_end` 并在 `file`/`related_files` 中附带 `:行号`。\n"
        f"{multi_repo_rule}"
        f"{history_rule}"
        "- 若提供了快检初检卡片 ID：经代码核实成立的条目请**沿用原 `id`** 以便前端原地无感升级，核实为误报的快检卡片可直接剔除。\n"
        f"- {tool_hint}\n"
        "- 最终回复**必须只输出一个纯 JSON 对象**（不要 Markdown 代码块外的多余文字），字段严格符合：\n"
        f"{SCHEMA_GUIDE_TEXT}"
    )
    user_parts = [
        f"工作区：{workspace.name} (`{workspace}`)",
        f"触发原因：{reason} · 最新条目：#{latest_id}",
        f"### 工作区代码索引摘要\n{map_block}",
    ]
    if linked_section:
        user_parts.append(f"### 关联只读仓库\n{linked_section}")
    if history_context:
        user_parts.append(history_context)
    if hw_section:
        user_parts.append(f"### 项目热词 / 术语表（纠偏参考）\n{hw_section}")
    if fast_hints and (fast_hints.get("fast_cards") or fast_hints.get("suspected_files")):
        hint_lines: List[str] = []
        if fast_hints.get("suspected_files"):
            hint_lines.append("疑似优先核查文件：" + ", ".join(f"`{f}`" for f in fast_hints["suspected_files"]))
        if fast_hints.get("fast_cards"):
            hint_lines.append("快检初步卡片（核验成立请沿用原 ID 并补齐精确行号）：")
            for fc in fast_hints["fast_cards"]:
                hint_lines.append(f"- [{fc.get('category')}] id=`{fc.get('id')}`: {fc.get('text')}")
        user_parts.append("### 快通道初检提示\n" + "\n".join(hint_lines))
    if extra_code_context:
        user_parts.append(f"### 自动代码检索片段\n{extra_code_context}")
    user_parts.extend([
        f"### 已有分析结果\n```json\n{_compact_existing_analysis(existing_analysis)}\n```",
        f"### 会议转写（最近 {len(recent_entries)} 条）\n{_format_entries(recent_entries)}",
        f"### 本轮新增发言\n{_format_entries(new_entries) if new_entries else '(全量复核)'}",
        f"请输出更新后的完整纯 JSON（`last_processed_entry_id` = {latest_id}）。",
    ])
    return [
        {"role": "system", "content": sys_msg},
        {"role": "user", "content": "\n\n".join(user_parts)},
    ]


class ManagedAIRunner:
    """Async lifecycle manager for HearParse's managed CLI (A) and Direct API (B) engines."""

    def __init__(
        self,
        workspace_mgr: Any,
        on_event: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self._ws_mgr = workspace_mgr
        self._on_event = on_event

        self._active: bool = False
        self._engine: str = ""  # "cli" | "api"
        self._provider: str = ""  # e.g. "agy", "claude", "deepseek", "ollama"
        self._display_name: str = ""
        self._state: str = "stopped"  # "stopped" | "listening" | "analyzing" | "error"
        self._last_error: str = ""
        self._last_run_sec: float = 0.0
        self._last_run_at: str = ""
        self._turns_completed: int = 0
        self._connected_workspace: str = ""
        self._cli_session_id: str = ""
        self._last_cli_hotwords_sig: str = ""
        self._active_proc: Optional[asyncio.subprocess.Process] = None

        self._trigger_event: Optional[asyncio.Event] = None
        self._pending_reason: str = ""
        self._worker_task: Optional[asyncio.Task[Any]] = None
        self._slow_task: Optional[asyncio.Task[Any]] = None
        self._hb_task: Optional[asyncio.Task[Any]] = None
        self._turn_seq: int = 0
        self._analysis_stage: str = "idle"  # "idle" | "fast" | "slow" | "cli_deep" | "verified"
        self._analysis_lock: Optional[asyncio.Lock] = None
        self._logs: Deque[Dict[str, str]] = deque(maxlen=50)
        self._cached_clis: Optional[List[Dict[str, Any]]] = None
        self._cached_clis_ts: float = 0.0

    def _get_analysis_lock(self) -> asyncio.Lock:
        if self._analysis_lock is None:
            self._analysis_lock = asyncio.Lock()
        return self._analysis_lock

    def _dual_pass_mode(self) -> str:
        if self._engine == "cli":
            return "cli_deep"
        if self._engine == "api":
            cfg = self._ws_mgr.config
            if not bool(cfg.get("ai_dual_pass_enabled", True)):
                return "single_api"
            enable_tools = bool(cfg.get("ai_api_enable_tools", True))
            fast_model = str(cfg.get("ai_api_fast_model", "") or "").strip()
            main_model = str(cfg.get("ai_api_model", "") or "").strip()
            if enable_tools or (fast_model and fast_model != main_model):
                return "dual_pass"
            return "single_api"
        return ""

    # ── Logging & Broadcasting ──────────────────────────────────────────────
    def _log(self, msg: str, level: str = "info") -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self._logs.append({"ts": ts, "level": level, "msg": msg})
        if level == "error":
            logger.warning("[AI] %s", msg)
        else:
            logger.info("[AI] %s", msg)

    def _emit(self, event: Dict[str, Any]) -> None:
        if self._on_event is not None:
            try:
                self._on_event(event)
            except Exception:
                pass

    def _emit_status(self) -> None:
        self._emit({
            "type": "agent_status",
            "agent_status": self._ws_mgr.get_agent_status(),
            "ai_runner": self.get_status(),
        })

    # ── Discovery & Readiness ───────────────────────────────────────────────
    def list_clis(self, refresh: bool = False) -> List[Dict[str, Any]]:
        now = time.monotonic()
        custom_cmd = str(self._ws_mgr.config.get("ai_cli_custom_cmd", "") or "")
        if refresh or self._cached_clis is None or (now - self._cached_clis_ts > 30.0):
            self._cached_clis = detect_local_clis(custom_cmd)
            self._cached_clis_ts = now
        else:
            # Always keep custom entry in sync with latest config
            for it in self._cached_clis:
                if it["id"] == "custom":
                    it["path"] = custom_cmd.strip()
                    it["available"] = bool(custom_cmd.strip())
        return [dict(x) for x in self._cached_clis]

    def is_api_configured(self, cfg_override: Optional[Dict[str, Any]] = None) -> Tuple[bool, str]:
        cfg = cfg_override or self._ws_mgr.config
        base_url = str(cfg.get("ai_api_base_url", "") or "").strip()
        model = str(cfg.get("ai_api_model", "") or "").strip()
        api_key = str(cfg.get("ai_api_key", "") or "").strip()
        if not base_url:
            return False, "请先填写 API Base URL"
        if not model:
            return False, "请先填写模型名称"
        if not api_key and not is_local_url(base_url):
            return False, "请先填写 API Key（本机 Ollama / LM Studio 可留空）"
        return True, ""

    def resolve_preferred_engine(
        self,
        mode_override: Optional[str] = None,
        cli_provider_override: Optional[str] = None,
    ) -> Tuple[str, str, str]:
        """Returns `(engine, provider_or_preset, display_or_error)`.

        `engine` is `"cli"`, `"api"`, or `""` when nothing ready.
        """
        cfg = self._ws_mgr.config
        mode = (mode_override or cfg.get("ai_mode") or "auto").strip().lower()
        pref_cli = (cli_provider_override or cfg.get("ai_cli_provider") or "auto").strip().lower()
        clis = self.list_clis(refresh=False)
        cli_map = {c["id"]: c for c in clis}

        def _pick_cli() -> Tuple[str, str, str]:
            if pref_cli and pref_cli != "auto":
                c = cli_map.get(pref_cli)
                if c and c.get("available"):
                    return "cli", c["id"], c["name"]
                if mode == "cli":
                    label = _CLI_DISPLAY_MAP.get(pref_cli, pref_cli)
                    hint = "请先填写自定义 CLI 命令" if pref_cli == "custom" else f"未检测到 {label}，请确认已安装并在 PATH 中"
                    return "", pref_cli, hint
            for pid in ("agy", "claude", "codex", "gemini", "custom"):
                c = cli_map.get(pid)
                if c and c.get("available"):
                    return "cli", c["id"], c["name"]
            return "", "", "未检测到可用的本地 AI CLI（支持 agy / claude / codex / gemini）"

        def _pick_api() -> Tuple[str, str, str]:
            ok, err = self.is_api_configured(cfg)
            if not ok:
                return "", "", err
            preset_id = str(cfg.get("ai_api_preset", "deepseek") or "custom").strip()
            model = str(cfg.get("ai_api_model", "") or "").strip()
            short_model = model.split("/")[-1][:26]
            tag = "本地" if is_local_url(str(cfg.get("ai_api_base_url", ""))) else "API"
            return "api", preset_id, f"{short_model} · {tag}"

        if mode == "manual":
            return "", "", "当前设为手动复制提示词模式"
        if mode == "cli":
            return _pick_cli()
        if mode == "api":
            return _pick_api()

        # mode == "auto": prefer installed local CLI (free, full code agent), else configured API
        eng, prov, label = _pick_cli()
        if eng:
            return eng, prov, label
        eng, prov, label = _pick_api()
        if eng:
            return eng, prov, label
        return "", "", "未检测到本地 AI CLI 且尚未配置 API Key，可在「接入 AI 助手」中配置或手动复制提示词"

    def is_external_agent_alive(self) -> bool:
        cdir = self._ws_mgr.copilot_dir
        if not cdir or not cdir.exists():
            return False
        hb_file = cdir / "agent_heartbeat.json"
        if not hb_file.exists():
            return False
        try:
            hb = json.loads(hb_file.read_text(encoding="utf-8"))
        except Exception:
            return False
        if hb.get("managed"):
            return False
        age = time.time() - float(hb.get("timestamp", 0) or 0)
        status = str(hb.get("status", ""))
        return (status == "analyzing" and age < 120) or (status == "listening" and age < 20)

    def get_public_config(self) -> Dict[str, Any]:
        cfg = self._ws_mgr.config
        raw_key = str(cfg.get("ai_api_key", "") or "").strip()
        return {
            "ai_mode": str(cfg.get("ai_mode", "auto") or "auto"),
            "ai_auto_connect": bool(cfg.get("ai_auto_connect", True)),
            "ai_cli_provider": str(cfg.get("ai_cli_provider", "auto") or "auto"),
            "ai_cli_model": str(cfg.get("ai_cli_model", "") or ""),
            "ai_cli_custom_cmd": str(cfg.get("ai_cli_custom_cmd", "") or ""),
            "ai_api_preset": str(cfg.get("ai_api_preset", "deepseek") or "deepseek"),
            "ai_api_base_url": str(cfg.get("ai_api_base_url", "https://api.deepseek.com/v1") or ""),
            "ai_api_model": str(cfg.get("ai_api_model", "deepseek-chat") or ""),
            "ai_api_fast_model": str(cfg.get("ai_api_fast_model", "") or ""),
            "ai_api_key_set": bool(raw_key),
            "ai_api_key_masked": mask_api_key(raw_key),
            "ai_api_enable_tools": bool(cfg.get("ai_api_enable_tools", True)),
            "ai_dual_pass_enabled": bool(cfg.get("ai_dual_pass_enabled", True)),
            "quick_hotkey": str(cfg.get("quick_hotkey", "Ctrl+Alt+L") or ""),
        }

    def get_status(self, refresh_clis: bool = False) -> Dict[str, Any]:
        clis = self.list_clis(refresh=refresh_clis)
        rec_eng, rec_prov, rec_label = self.resolve_preferred_engine()
        api_ok, api_err = self.is_api_configured()
        slow_running = bool(self._slow_task is not None and not self._slow_task.done())
        return {
            "active": self._active,
            "state": self._state,
            "analysis_stage": self._analysis_stage,
            "dual_pass_mode": self._dual_pass_mode(),
            "slow_running": slow_running,
            "engine": self._engine,
            "provider": self._provider,
            "display_name": self._display_name,
            "workspace": self._connected_workspace,
            "session_resumed": bool(self._cli_session_id),
            "turns_completed": self._turns_completed,
            "last_run_sec": round(self._last_run_sec, 2) if self._last_run_sec else 0.0,
            "last_run_at": self._last_run_at,
            "last_error": self._last_error,
            "ready_default": {
                "available": bool(rec_eng),
                "engine": rec_eng,
                "provider": rec_prov,
                "label": rec_label,
            },
            "api_ready": api_ok,
            "api_hint": api_err,
            "clis": clis,
            "api_presets": API_PRESETS,
            "config": self.get_public_config(),
            "logs": list(self._logs)[-25:],
        }

    # ── Heartbeat Helper ────────────────────────────────────────────────────
    def _write_heartbeat(self, status: str, workspace: Optional[Path] = None) -> None:
        ws = workspace or self._ws_mgr.current_workspace
        if not ws:
            return
        cdir = Path(ws) / ".meeting-copilot"
        try:
            cdir.mkdir(parents=True, exist_ok=True)
            hb_file = cdir / "agent_heartbeat.json"
            payload = {
                "status": status,
                "analysis_stage": self._analysis_stage,
                "dual_pass_mode": self._dual_pass_mode(),
                "agent_name": self._display_name or "AI 助手",
                "engine": self._engine,
                "provider": self._provider,
                "managed": True,
                "timestamp": time.time(),
                "workspace": str(ws),
            }
            tmp = hb_file.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, hb_file)
        except Exception as exc:
            logger.debug("Failed writing managed heartbeat: %s", exc)

    # ── Connect / Disconnect / Workspace Switch ─────────────────────────────
    async def connect(
        self,
        mode: Optional[str] = None,
        cli_provider: Optional[str] = None,
        run_initial_if_transcript: bool = True,
    ) -> Dict[str, Any]:
        ws = self._ws_mgr.current_workspace
        if not ws:
            return {"ok": False, "message": "请先选择一个项目工作区"}

        # Refresh CLI detection once if user explicitly asked for CLI and cache saw nothing
        if mode == "cli":
            self.list_clis(refresh=True)

        engine, provider, label_or_err = self.resolve_preferred_engine(
            mode_override=mode,
            cli_provider_override=cli_provider,
        )
        if not engine:
            return {"ok": False, "message": label_or_err, "ai_runner": self.get_status()}

        # If already connected with exact same engine/provider/workspace, stay warm
        if (
            self._active
            and self._engine == engine
            and self._provider == provider
            and self._connected_workspace == str(ws)
            and self._display_name == label_or_err
        ):
            self._write_heartbeat("analyzing" if self._state == "analyzing" else "listening", ws)
            self._emit_status()
            return {
                "ok": True,
                "already_connected": True,
                "engine": engine,
                "provider": provider,
                "display_name": self._display_name,
                "message": f"{self._display_name} 已在实时监听中",
                "ai_runner": self.get_status(),
            }

        await self.disconnect(silent=True)

        self._active = True
        self._engine = engine
        self._provider = provider
        self._display_name = label_or_err
        self._state = "listening"
        self._last_error = ""
        self._connected_workspace = str(ws)
        self._cli_session_id = ""
        self._last_cli_hotwords_sig = ""
        self._trigger_event = asyncio.Event()
        self._pending_reason = ""

        self._write_heartbeat("listening", ws)
        self._log(f"已接入 {self._display_name}（工作区：{ws.name}）")

        self._hb_task = asyncio.create_task(self._heartbeat_loop(), name="ai-runner-hb")
        self._worker_task = asyncio.create_task(self._worker_loop(), name="ai-runner-worker")

        # Immediately analyze if unprocessed entries are already waiting
        if run_initial_if_transcript:
            entries = self._ws_mgr.get_transcript(limit=5)
            analysis = self._ws_mgr.get_analysis()
            last_done = int(analysis.get("last_processed_entry_id", 0) or 0)
            if entries and int(entries[-1].get("id", 0)) > last_done:
                self.notify_trigger("initial_connect")

        self._emit_status()
        return {
            "ok": True,
            "engine": engine,
            "provider": provider,
            "display_name": self._display_name,
            "message": f"已接入 {self._display_name}，实时监听中",
            "ai_runner": self.get_status(),
        }

    async def auto_connect_if_enabled(self, force: bool = False) -> Dict[str, Any]:
        """Connects the configured managed engine when starting a meeting, unless already live."""
        if not force and not bool(self._ws_mgr.config.get("ai_auto_connect", True)):
            return {"ok": False, "skipped": True, "reason": "disabled", "message": "未开启自动接入"}
        if self._active and self._connected_workspace == str(self._ws_mgr.current_workspace or ""):
            return {
                "ok": True,
                "already_connected": True,
                "display_name": self._display_name,
                "message": f"{self._display_name} 已接入",
            }
        if self.is_external_agent_alive():
            st = self._ws_mgr.get_agent_status()
            return {
                "ok": True,
                "already_connected": True,
                "external": True,
                "display_name": st.get("agent_name", "AI 助手"),
                "message": f"外部助手 {st.get('agent_name', 'AI 助手')} 已在线",
            }
        mode = str(self._ws_mgr.config.get("ai_mode", "auto") or "auto").strip().lower()
        if mode == "manual":
            return {"ok": False, "skipped": True, "reason": "manual", "message": "当前为手动复制模式"}
        return await self.connect(mode=mode)

    async def disconnect(self, silent: bool = False) -> None:
        was_active = self._active
        prev_name = self._display_name
        prev_ws = Path(self._connected_workspace) if self._connected_workspace else None

        self._active = False
        self._state = "stopped"
        self._analysis_stage = "idle"
        self._pending_reason = ""
        self._cli_session_id = ""
        self._last_cli_hotwords_sig = ""
        self._turn_seq += 1

        if self._trigger_event is not None:
            self._trigger_event.set()

        await self._cancel_slow_task(settle=False)
        await self._terminate_active_proc()

        for task in (self._hb_task, self._worker_task):
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        self._hb_task = None
        self._worker_task = None
        self._trigger_event = None

        if prev_ws and prev_ws.exists():
            await self._settle_lingering_fast_cards(prev_ws, reason="连接已断开，已收口未完成快检卡片", emit=not silent)
        if was_active and prev_ws and prev_ws.exists():
            self._write_heartbeat("idle", prev_ws)
            self._log(f"已断开 {prev_name}")

        self._engine = ""
        self._provider = ""
        self._display_name = ""
        self._connected_workspace = ""

        if was_active and not silent:
            self._emit_status()

    async def on_recording_stopped(self) -> None:
        """Cleanly settles any in-flight Slow Pass or lingering `fast` cards when recording stops."""
        ws = self._ws_mgr.current_workspace
        had_slow = bool(self._slow_task is not None and not self._slow_task.done())
        if had_slow:
            self._turn_seq += 1
            await self._cancel_slow_task(settle=False)
        if ws and ws.is_dir():
            settled = await self._settle_lingering_fast_cards(
                ws,
                reason="收听已停止，已收口快检卡片",
                emit=True,
            )
            if had_slow or settled:
                self._analysis_stage = "verified"
                if self._active:
                    self._state = "listening"
                    self._write_heartbeat("listening", ws)
                    self._emit_status()

    async def on_workspace_changed(self, new_workspace: Path) -> None:
        """Seamlessly migrates an active managed runner to the newly selected workspace."""
        if not self._active:
            return
        new_str = str(new_workspace)
        if new_str == self._connected_workspace:
            return
        old_ws = Path(self._connected_workspace) if self._connected_workspace else None
        self._turn_seq += 1
        await self._cancel_slow_task(settle=False)
        if old_ws and old_ws.exists():
            await self._settle_lingering_fast_cards(old_ws, reason="切换工作区，已收口快检卡片", emit=False)
            self._write_heartbeat("idle", old_ws)
        await self._terminate_active_proc()
        self._connected_workspace = new_str
        self._cli_session_id = ""
        self._last_cli_hotwords_sig = ""
        self._state = "listening"
        self._analysis_stage = "idle"
        self._last_error = ""
        self._write_heartbeat("listening", new_workspace)
        self._log(f"已随工作区切换至：{new_workspace.name}")
        self._emit_status()

    def on_session_cleared(self) -> None:
        """Resets CLI session context & invalidates any stale background slow pass."""
        self._turn_seq += 1
        if self._slow_task is not None and not self._slow_task.done():
            self._slow_task.cancel()
        self._slow_task = None
        self._analysis_stage = "idle"
        self._cli_session_id = ""
        self._last_cli_hotwords_sig = ""
        if self._active:
            self._log("已清空会议记录，下轮将开启全新分析上下文")

    async def _cancel_slow_task(self, *, settle: bool = False, settle_reason: str = "") -> None:
        task = self._slow_task
        self._slow_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass
        if settle and self._ws_mgr.current_workspace:
            await self._settle_lingering_fast_cards(self._ws_mgr.current_workspace, reason=settle_reason)

    async def _settle_lingering_fast_cards(
        self,
        ws: Path,
        reason: str = "",
        *,
        emit: bool = True,
    ) -> bool:
        """Converts any remaining `confidence_stage == 'fast'` cards to `'verified'` so UI never hangs."""
        if not ws or not ws.is_dir():
            return False
        af = ws / ".meeting-copilot" / "analysis.json"
        if not af.is_file():
            return False
        async with self._get_analysis_lock():
            try:
                current = json.loads(af.read_text(encoding="utf-8"))
            except Exception:
                return False
            settled, changed = settle_analysis_fast_cards(current)
            if not changed:
                return False
            my_profile = self._ws_mgr.get_my_profile()
            write_analysis_and_prd(ws, settled, my_profile=my_profile, agent_name=self._display_name or "AI 助手")
        if reason:
            self._log(reason)
        if emit and str(self._ws_mgr.current_workspace or "") == str(ws):
            self._emit({"type": "analysis_updated", "stage": "verified", "settled": True, "analysis": settled})
            self._emit({"type": "prd_updated", "prd_markdown": self._ws_mgr.get_prd_markdown()})
        return True

    def notify_trigger(self, reason: str = "trigger") -> bool:
        """Wakes the worker loop immediately (coalesces overlapping triggers)."""
        if not self._active or self._trigger_event is None:
            return False
        self._pending_reason = reason or "trigger"
        self._trigger_event.set()
        return True

    async def _terminate_active_proc(self) -> None:
        proc = self._active_proc
        if proc is None or proc.returncode is not None:
            self._active_proc = None
            return
        try:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                proc.kill()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=2.0)
                except Exception:
                    pass
        except Exception:
            pass
        finally:
            self._active_proc = None

    # ── Background Loops ────────────────────────────────────────────────────
    async def _heartbeat_loop(self) -> None:
        while self._active:
            hb_state = "analyzing" if self._state == "analyzing" else "listening"
            self._write_heartbeat(hb_state)
            await asyncio.sleep(HEARTBEAT_INTERVAL_SEC)

    async def _worker_loop(self) -> None:
        while self._active:
            ev = self._trigger_event
            if ev is None:
                break
            await ev.wait()
            if not self._active:
                break
            ev.clear()
            reason = self._pending_reason or "trigger"
            self._pending_reason = ""
            await self._run_single_turn(reason)

    async def _run_single_turn(self, reason: str) -> None:
        ws = self._ws_mgr.current_workspace
        if not ws or not ws.is_dir():
            return

        all_entries = self._ws_mgr.get_transcript(limit=300)
        if not all_entries and reason != "manual_button":
            return

        existing = self._ws_mgr.get_analysis()
        last_done = int(existing.get("last_processed_entry_id", 0) or 0)
        new_entries = [e for e in all_entries if int(e.get("id", 0)) > last_done]
        latest_id = int(all_entries[-1]["id"]) if all_entries else last_done
        my_profile = self._ws_mgr.get_my_profile()

        # Advance turn sequence and cancel any stale background slow pass
        self._turn_seq += 1
        turn_id = self._turn_seq
        await self._cancel_slow_task(settle=False)

        use_dual_pass = self._dual_pass_mode() == "dual_pass"
        self._state = "analyzing"
        self._analysis_stage = "fast" if use_dual_pass else ("cli_deep" if self._engine == "cli" else "slow")
        self._last_error = ""
        self._write_heartbeat("analyzing", ws)
        self._emit_status()

        t0 = time.monotonic()
        mode_tag = "双通道快检" if use_dual_pass else ("CLI 深度核查" if self._engine == "cli" else "API 分析")
        self._log(f"开始{mode_tag}（{reason}，新增 {len(new_entries)} 条 / 共 {len(all_entries)} 条）")

        analysis_file = ws / ".meeting-copilot" / "analysis.json"
        mtime_before = analysis_file.stat().st_mtime if analysis_file.exists() else 0.0
        # Fast (<1s) incremental refresh before analysis so symbols & auto hotwords reflect latest edits
        index_info = await asyncio.to_thread(self._ws_mgr.sync_workspace_index_incremental, ws)
        hotwords_info = await asyncio.to_thread(self._ws_mgr.get_workspace_hotwords, ws, allow_sync_scan=False)
        repo_map_text = str((index_info or {}).get("text") or "")

        # Lightweight cross-meeting memory recall (<= 2,000 chars, zero vector DB)
        memory_ledger: Optional[Dict[str, Any]] = None
        history_context = ""
        if bool(self._ws_mgr.config.get("memory_ledger_enabled", True)):
            get_ledger = getattr(self._ws_mgr, "get_memory_ledger", None)
            if callable(get_ledger):
                memory_ledger = await asyncio.to_thread(get_ledger, ws, auto_sync=True)
                recall_tx = "\n".join(str(e.get("text", "")) for e in (new_entries or all_entries[-25:]))
                active_mods = [
                    str(r.get("module") or "")
                    for r in (existing.get("confirmed_requirements") or [])
                    if isinstance(r, dict) and r.get("module")
                ]
                rel_files: List[str] = []
                for q in existing.get("open_questions") or []:
                    if isinstance(q, dict):
                        rel_files.extend(q.get("related_files") or [])
                for r in existing.get("confirmed_requirements") or []:
                    if isinstance(r, dict):
                        rel_files.extend(r.get("related_files") or [])
                for c in existing.get("code_conflicts") or []:
                    if isinstance(c, dict) and c.get("file"):
                        rel_files.append(str(c["file"]))
                _, history_context = recall_relevant_decisions(
                    memory_ledger,
                    transcript_text=recall_tx,
                    active_modules=active_mods,
                    related_files=rel_files,
                    max_items=15,
                    max_chars=2000,
                )

        async def _get_repo_map_text() -> str:
            return repo_map_text

        # ── Dual-Pass Path (API Mode: Fast Pass 2-4s -> Async Slow Pass) ────
        if self._engine == "api" and use_dual_pass:
            fast_hints: Optional[Dict[str, Any]] = None
            try:
                fast_cand, fast_note = await self._execute_api_fast_pass(
                    ws,
                    my_profile,
                    all_entries,
                    new_entries,
                    existing,
                    reason,
                    repo_map=repo_map_text,
                    hotwords_info=hotwords_info,
                    history_context=history_context,
                )
                if turn_id != self._turn_seq or not self._active or str(self._ws_mgr.current_workspace or "") != str(ws):
                    return
                fast_elapsed = time.monotonic() - t0
                if fast_cand is not None:
                    async with self._get_analysis_lock():
                        if turn_id != self._turn_seq:
                            return
                        fresh_existing = self._ws_mgr.get_analysis()
                        merged_fast = normalize_and_merge_analysis(
                            fast_cand,
                            fresh_existing,
                            latest_id,
                            my_profile=my_profile,
                            stage="fast",
                            turn_id=turn_id,
                            memory_ledger=memory_ledger,
                        )
                        write_analysis_and_prd(ws, merged_fast, my_profile=my_profile, agent_name=self._display_name)
                    fast_hints = _extract_fast_hints(merged_fast, fast_cand)
                    self._last_run_sec = fast_elapsed
                    self._last_run_at = datetime.now().strftime("%H:%M:%S")
                    self._emit({
                        "type": "analysis_updated",
                        "stage": "fast",
                        "turn_id": turn_id,
                        "analysis": merged_fast,
                    })
                    self._log(f"快通道已推初步卡片（{fast_elapsed:.1f}s · {fast_note}），后台启动深度核验…")
                else:
                    self._log(f"快通道未产出有效 JSON（{fast_elapsed:.1f}s），直接转入后台深度核验")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                fast_elapsed = time.monotonic() - t0
                self._log(f"快通道降级跳过（{fast_elapsed:.1f}s）：{str(exc)[:160]}，直接启动深度核验", level="error")

            if turn_id != self._turn_seq or not self._active or str(self._ws_mgr.current_workspace or "") != str(ws):
                return

            # Spawn background Slow Pass so worker loop stays free to accept newer triggers
            self._analysis_stage = "slow"
            self._state = "analyzing"
            self._write_heartbeat("analyzing", ws)
            self._emit_status()
            self._slow_task = asyncio.create_task(
                self._run_slow_pass_task(
                    turn_id=turn_id,
                    ws=ws,
                    my_profile=my_profile,
                    all_entries=all_entries,
                    new_entries=new_entries,
                    latest_id=latest_id,
                    reason=reason,
                    repo_map_text=repo_map_text,
                    hotwords_info=hotwords_info,
                    fast_hints=fast_hints,
                    history_context=history_context,
                    memory_ledger=memory_ledger,
                ),
                name=f"ai-slow-pass-{turn_id}",
            )
            return

        # ── Single-Pass Path (CLI Deep Mode or Single-Pass API) ─────────────
        try:
            if self._engine == "cli":
                candidate, detail_note = await self._execute_cli_turn(
                    ws,
                    my_profile,
                    all_entries,
                    new_entries,
                    existing,
                    reason,
                    hotwords_info=hotwords_info,
                    get_repo_map_text=_get_repo_map_text,
                    history_context=history_context,
                )
            elif self._engine == "api":
                candidate, detail_note = await self._execute_api_turn(
                    ws,
                    my_profile,
                    all_entries,
                    new_entries,
                    existing,
                    reason,
                    repo_map=repo_map_text,
                    hotwords_info=hotwords_info,
                    history_context=history_context,
                )
            else:
                raise RuntimeError(f"未知引擎类型: {self._engine}")

            if turn_id != self._turn_seq or not self._active or str(self._ws_mgr.current_workspace or "") != str(ws):
                return

            elapsed = time.monotonic() - t0
            self._last_run_sec = elapsed
            self._last_run_at = datetime.now().strftime("%H:%M:%S")
            self._turns_completed += 1

            mtime_after = analysis_file.stat().st_mtime if analysis_file.exists() else 0.0

            if candidate is not None:
                async with self._get_analysis_lock():
                    fresh_existing = self._ws_mgr.get_analysis()
                    merged = normalize_and_merge_analysis(
                        candidate,
                        fresh_existing,
                        latest_id,
                        my_profile=my_profile,
                        stage="verified",
                        turn_id=turn_id,
                        memory_ledger=memory_ledger,
                    )
                    write_analysis_and_prd(ws, merged, my_profile=my_profile, agent_name=self._display_name)
                self._sync_cursor(ws, latest_id)
                self._analysis_stage = "verified"
                self._emit({"type": "analysis_updated", "stage": "verified", "turn_id": turn_id, "analysis": merged})
                self._emit({"type": "prd_updated", "prd_markdown": self._ws_mgr.get_prd_markdown()})
                q_cnt = sum(1 for q in merged["open_questions"] if not q.get("resolved"))
                c_cnt = len(merged["code_conflicts"])
                r_cnt = len(merged["confirmed_requirements"])
                rj_cnt = len(merged.get("rejected_decisions") or [])
                extra = f" · {detail_note}" if detail_note else ""
                self._log(f"完成分析（{elapsed:.1f}s{extra}）：{q_cnt} 待追问 / {c_cnt} 冲突 / {r_cnt} 需求 / {rj_cnt} 已否决")
            elif mtime_after > mtime_before:
                self._sync_cursor(ws, latest_id)
                self._analysis_stage = "verified"
                self._log(f"检测到助手已直接写入 analysis.json（{elapsed:.1f}s）")
            else:
                raise RuntimeError("模型返回内容未能解析为有效的 analysis.json 结构")

            self._state = "listening"
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            elapsed = time.monotonic() - t0
            self._last_run_sec = elapsed
            err_text = str(exc).strip() or repr(exc)
            if len(err_text) > 260:
                err_text = err_text[:260] + "…"
            self._last_error = err_text
            self._state = "error"
            self._analysis_stage = "idle"
            self._log(f"本轮分析失败（{elapsed:.1f}s）：{err_text}", level="error")
            self._emit({"type": "ai_error", "message": f"{self._display_name} 分析失败：{err_text}"})
        finally:
            if self._active:
                self._write_heartbeat("listening", ws)
                self._emit_status()

    async def _run_slow_pass_task(
        self,
        *,
        turn_id: int,
        ws: Path,
        my_profile: Dict[str, Any],
        all_entries: List[Dict[str, Any]],
        new_entries: List[Dict[str, Any]],
        latest_id: int,
        reason: str,
        repo_map_text: str,
        hotwords_info: Optional[Dict[str, Any]],
        fast_hints: Optional[Dict[str, Any]],
        history_context: str = "",
        memory_ledger: Optional[Dict[str, Any]] = None,
    ) -> None:
        t0 = time.monotonic()
        try:
            existing_snapshot = self._ws_mgr.get_analysis()
            candidate, detail_note = await asyncio.wait_for(
                self._execute_api_turn(
                    ws,
                    my_profile,
                    all_entries,
                    new_entries,
                    existing_snapshot,
                    reason,
                    repo_map=repo_map_text,
                    hotwords_info=hotwords_info,
                    fast_hints=fast_hints,
                    history_context=history_context,
                ),
                timeout=SLOW_PASS_TIMEOUT_SEC,
            )

            # Drop stale slow result if a newer turn superseded us or workspace changed
            if turn_id != self._turn_seq or not self._active or str(self._ws_mgr.current_workspace or "") != str(ws):
                return

            elapsed = time.monotonic() - t0
            self._last_run_sec = elapsed
            self._last_run_at = datetime.now().strftime("%H:%M:%S")
            self._turns_completed += 1

            if candidate is None:
                raise RuntimeError("深度核验返回内容未能解析为有效的 analysis.json 结构")

            async with self._get_analysis_lock():
                if turn_id != self._turn_seq or str(self._ws_mgr.current_workspace or "") != str(ws):
                    return
                fresh_existing = self._ws_mgr.get_analysis()
                merged = normalize_and_merge_analysis(
                    candidate,
                    fresh_existing,
                    latest_id,
                    my_profile=my_profile,
                    stage="verified",
                    turn_id=turn_id,
                    memory_ledger=memory_ledger,
                )
                write_analysis_and_prd(ws, merged, my_profile=my_profile, agent_name=self._display_name)

            self._sync_cursor(ws, latest_id)
            self._analysis_stage = "verified"
            self._state = "listening"
            self._emit({"type": "analysis_updated", "stage": "verified", "turn_id": turn_id, "analysis": merged})
            self._emit({"type": "prd_updated", "prd_markdown": self._ws_mgr.get_prd_markdown()})
            q_cnt = sum(1 for q in merged["open_questions"] if not q.get("resolved"))
            c_cnt = len(merged["code_conflicts"])
            r_cnt = len(merged["confirmed_requirements"])
            rj_cnt = len(merged.get("rejected_decisions") or [])
            extra = f" · {detail_note}" if detail_note else ""
            self._log(f"慢通道深度核验完成（{elapsed:.1f}s{extra}）：{q_cnt} 待追问 / {c_cnt} 冲突 / {r_cnt} 需求 / {rj_cnt} 已否决")
        except asyncio.CancelledError:
            # Superseded by newer turn or explicitly cancelled by caller (caller handles settlement)
            raise
        except asyncio.TimeoutError:
            if turn_id != self._turn_seq:
                return
            elapsed = time.monotonic() - t0
            err_text = f"深度核验超时（>{int(SLOW_PASS_TIMEOUT_SEC)}s）"
            self._last_error = err_text
            self._analysis_stage = "verified"
            self._state = "listening"
            await self._settle_lingering_fast_cards(ws, reason=f"{err_text}，已保留快检结果并收口状态")
            self._emit({"type": "ai_error", "message": f"{self._display_name} {err_text}，已保留快检卡片"})
        except Exception as exc:
            if turn_id != self._turn_seq:
                return
            elapsed = time.monotonic() - t0
            err_text = (str(exc).strip() or repr(exc))[:220]
            self._last_error = err_text
            self._analysis_stage = "verified"
            self._state = "error"
            self._log(f"慢通道核验失败（{elapsed:.1f}s）：{err_text}", level="error")
            await self._settle_lingering_fast_cards(ws, reason="深度核验失败，已收口快检卡片避免卡死")
            self._emit({"type": "ai_error", "message": f"{self._display_name} 深度核验失败：{err_text}"})
        finally:
            if turn_id == self._turn_seq and self._active:
                if self._state == "analyzing":
                    self._state = "listening"
                self._write_heartbeat("listening", ws)
                self._emit_status()

    def _sync_cursor(self, ws: Path, latest_entry_id: int) -> None:
        cdir = ws / ".meeting-copilot"
        try:
            tf = cdir / "trigger.json"
            trig_id = 0
            if tf.exists():
                trig_id = int(json.loads(tf.read_text(encoding="utf-8")).get("trigger_id", 0) or 0)
            cf = cdir / "agent_cursor.json"
            tmp = cf.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps({"last_trigger_id": trig_id, "last_entry_id": latest_entry_id}, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, cf)
        except Exception:
            pass

    # ── Engine A: Local CLI Execution ───────────────────────────────────────
    def _ensure_schema_file(self, ws: Path) -> Path:
        sf = ws / ".meeting-copilot" / "_analysis_schema.json"
        sf.parent.mkdir(parents=True, exist_ok=True)
        content = json.dumps(ANALYSIS_JSON_SCHEMA, ensure_ascii=False, indent=2)
        if not sf.exists() or sf.read_text(encoding="utf-8", errors="ignore") != content:
            sf.write_text(content, encoding="utf-8")
        return sf

    def _write_overflow_prompt(self, ws: Path, prompt_text: str) -> Path:
        pf = ws / ".meeting-copilot" / "_prompt.md"
        pf.parent.mkdir(parents=True, exist_ok=True)
        pf.write_text(prompt_text, encoding="utf-8")
        return pf

    def _build_cli_argv(
        self,
        provider: str,
        ws: Path,
        prompt_text: str,
        *,
        use_resume: bool,
        use_schema: bool,
    ) -> Tuple[List[str], bool]:
        """Returns `(argv, send_prompt_via_stdin)`."""
        cfg = self._ws_mgr.config
        model = str(cfg.get("ai_cli_model", "") or "").strip()

        if provider == "custom":
            tpl = str(cfg.get("ai_cli_custom_cmd", "") or "").strip()
            if not tpl:
                raise RuntimeError("自定义 CLI 命令为空")
            rendered = tpl.replace("{workspace}", str(ws))
            argv = shlex.split(rendered, posix=(sys.platform != "win32"))
            if not argv:
                raise RuntimeError("无法解析自定义 CLI 命令")
            # Strip outer quotes added on Windows split
            argv = [a[1:-1] if len(a) >= 2 and a[0] == a[-1] == '"' else a for a in argv]
            return argv, True

        binary = resolve_cli_binary(provider)
        if not binary:
            raise RuntimeError(f"未找到 {_CLI_DISPLAY_MAP.get(provider, provider)} 可执行文件")

        args: List[str] = []
        if provider == "agy":
            # Keep slash-command expansion enabled so `--mode plan` (read-only) takes effect.
            # `agy -p` expects the prompt value directly (ignores stdin when -p is provided);
            # Windows CreateProcessW allows up to 32,767 chars on native .exe, overflow to file above 24k.
            args.extend(["--output-format", "json", "--mode", "plan"])
            if model:
                args.extend(["--model", model])
            if use_schema:
                schema_path = self._ensure_schema_file(ws)
                args.extend(["--json-schema", str(schema_path)])
            if use_resume and self._cli_session_id:
                args.extend(["--resume", self._cli_session_id])
            if len(prompt_text) <= 24000:
                args.extend(["-p", prompt_text])
            else:
                pf = self._write_overflow_prompt(ws, prompt_text)
                args.extend(["-p", f"请只读 `{pf.name}`（位于 `.meeting-copilot/_prompt.md`）并严格执行其中指令，只输出最终纯 JSON。"])
            wrapped, _ = _wrap_executable(binary, args)
            return wrapped, False

        if provider == "claude":
            args.extend([
                "-p",
                "--output-format", "json",
                "--permission-mode", "plan",
                "--allowedTools", "Read,Grep,Glob",
                "--disallowedTools", "Edit,Write,MultiEdit,Bash,NotebookEdit",
            ])
            if model:
                args.extend(["--model", model])
            if use_resume and self._cli_session_id:
                args.extend(["--resume", self._cli_session_id])
            wrapped, is_native = _wrap_executable(binary, args)
            if use_schema and is_native:
                wrapped.extend(["--json-schema", json.dumps(ANALYSIS_JSON_SCHEMA, separators=(",", ":"))])
            return wrapped, True

        if provider == "codex":
            if use_resume and self._cli_session_id:
                args.extend(["exec", "resume", self._cli_session_id, "--json"])
                if model:
                    args.extend(["-m", model])
                args.append("-")
            else:
                args.extend(["exec", "--sandbox", "read-only", "--json", "-C", str(ws)])
                if model:
                    args.extend(["-m", model])
                args.append("-")
            wrapped, _ = _wrap_executable(binary, args)
            return wrapped, True

        if provider == "gemini":
            args.extend(["-p", "", "--output-format", "json"])
            if model:
                args.extend(["-m", model])
            wrapped, _ = _wrap_executable(binary, args)
            return wrapped, True

        raise RuntimeError(f"不支持的 CLI 类型: {provider}")

    async def _spawn_cli(self, argv: List[str], ws: Path, stdin_text: Optional[str]) -> Tuple[int, str, str]:
        env = os.environ.copy()
        env["NO_COLOR"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        # Prevent nested Claude Code session guard if launched from a Claude terminal
        env.pop("CLAUDECODE", None)

        proc = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(ws),
            stdin=asyncio.subprocess.PIPE if stdin_text is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
            creationflags=CREATE_NO_WINDOW,
        )
        self._active_proc = proc
        try:
            payload = stdin_text.encode("utf-8") if stdin_text is not None else None
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(input=payload),
                timeout=CLI_TURN_TIMEOUT_SEC,
            )
            return (
                int(proc.returncode or 0),
                stdout_b.decode("utf-8", errors="replace"),
                stderr_b.decode("utf-8", errors="replace"),
            )
        except asyncio.TimeoutError as exc:
            await self._terminate_active_proc()
            raise RuntimeError(f"CLI 执行超时（>{int(CLI_TURN_TIMEOUT_SEC)}s）") from exc
        finally:
            if self._active_proc is proc:
                self._active_proc = None

    async def _execute_cli_turn(
        self,
        ws: Path,
        my_profile: Dict[str, Any],
        all_entries: List[Dict[str, Any]],
        new_entries: List[Dict[str, Any]],
        existing: Dict[str, Any],
        reason: str,
        *,
        hotwords_info: Optional[Dict[str, Any]] = None,
        get_repo_map_text: Optional[Callable[[], Any]] = None,
        history_context: str = "",
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        provider = self._provider
        use_resume = bool(self._cli_session_id and provider in ("agy", "claude", "codex"))
        use_schema = provider in ("agy", "claude")
        hw_sig = _hotwords_signature(hotwords_info)

        for attempt in range(2):
            repo_map_text = ""
            if not use_resume and get_repo_map_text is not None:
                repo_map_text = await get_repo_map_text()
            hw_updated = bool(use_resume and hw_sig != self._last_cli_hotwords_sig)
            get_linked = getattr(self._ws_mgr, "get_linked_repos", None)
            linked_repos = get_linked(ws) if callable(get_linked) else []
            prompt_text = build_cli_prompt(
                ws,
                my_profile,
                all_entries,
                new_entries,
                existing,
                is_resume=use_resume,
                reason=reason,
                repo_map=repo_map_text,
                hotwords_info=hotwords_info,
                hotwords_updated=hw_updated,
                linked_repos=linked_repos,
                history_context=history_context,
            )
            argv, via_stdin = self._build_cli_argv(
                provider, ws, prompt_text, use_resume=use_resume, use_schema=use_schema
            )
            rc, out, err = await self._spawn_cli(argv, ws, prompt_text if via_stdin else None)

            parsed, sid = parse_analysis_payload(out)
            if sid:
                self._cli_session_id = sid

            if rc == 0 and parsed is not None:
                self._last_cli_hotwords_sig = hw_sig
                note = "续聊" if use_resume else "新会话"
                return parsed, note

            combined = f"{err}\n{out}".lower()
            # Graceful retry if resume session expired or flag unsupported
            if attempt == 0 and use_resume and rc != 0:
                self._log("续接会话失败，自动改为新会话重试")
                self._cli_session_id = ""
                self._last_cli_hotwords_sig = ""
                use_resume = False
                continue
            if attempt == 0 and use_schema and rc != 0 and ("json-schema" in combined or "unknown flag" in combined or "unknown option" in combined):
                self._log("当前 CLI 版本不支持 --json-schema，自动降级为纯文本 JSON 解析重试")
                use_schema = False
                continue

            if rc == 0:
                return None, "stdout 无 JSON"

            err_msg = (err.strip() or out.strip() or f"exit code {rc}").splitlines()[-1]
            raise RuntimeError(f"CLI 退出码 {rc}：{err_msg[:220]}")

        return None, ""

    # ── Engine B: Direct OpenAI-Compatible API Execution ────────────────────
    async def _post_chat_completions(
        self,
        url: str,
        api_key: str,
        payload: Dict[str, Any],
        timeout_sec: float = API_REQUEST_TIMEOUT_SEC,
    ) -> Dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        trust_env = not is_local_url(url)
        async with httpx.AsyncClient(timeout=timeout_sec, trust_env=trust_env) as client:
            resp = await client.post(url, json=payload, headers=headers)
            if resp.status_code >= 400:
                body_preview = resp.text.strip().replace("\n", " ")[:240]
                raise _APIHTTPError(resp.status_code, body_preview)
            return resp.json()

    async def _post_chat_completions_resilient(
        self,
        url: str,
        api_key: str,
        payload: Dict[str, Any],
        timeout_sec: float = API_REQUEST_TIMEOUT_SEC,
    ) -> Dict[str, Any]:
        """Retries once without `temperature` for reasoning models (o1/o3/R1/etc.) that reject it."""
        try:
            return await self._post_chat_completions(url, api_key, payload, timeout_sec=timeout_sec)
        except _APIHTTPError as exc:
            low = exc.body.lower()
            if (
                "temperature" in payload
                and exc.status in (400, 422)
                and any(kw in low for kw in ("temperature", "unsupported", "not supported", "invalid_request"))
            ):
                self._log("模型不支持自定义 temperature 参数，自动省略后重试")
                retry_payload = {k: v for k, v in payload.items() if k != "temperature"}
                return await self._post_chat_completions(url, api_key, retry_payload, timeout_sec=timeout_sec)
            raise

    async def _execute_api_fast_pass(
        self,
        ws: Path,
        my_profile: Dict[str, Any],
        all_entries: List[Dict[str, Any]],
        new_entries: List[Dict[str, Any]],
        existing: Dict[str, Any],
        reason: str,
        *,
        repo_map: str = "",
        hotwords_info: Optional[Dict[str, Any]] = None,
        history_context: str = "",
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        cfg = self._ws_mgr.config
        ok, err = self.is_api_configured(cfg)
        if not ok:
            raise RuntimeError(err)
        url = normalize_chat_completions_url(str(cfg.get("ai_api_base_url", "")))
        api_key = str(cfg.get("ai_api_key", "") or "").strip()
        fast_model = str(cfg.get("ai_api_fast_model", "") or "").strip() or str(cfg.get("ai_api_model", "") or "").strip()
        get_linked = getattr(self._ws_mgr, "get_linked_repos", None)
        linked_repos = get_linked(ws) if callable(get_linked) else []
        messages = build_fast_api_messages(
            ws,
            my_profile,
            all_entries,
            new_entries,
            existing,
            reason,
            repo_map=repo_map,
            hotwords_info=hotwords_info,
            linked_repos=linked_repos,
            history_context=history_context,
        )
        payload: Dict[str, Any] = {
            "model": fast_model,
            "messages": messages,
            "temperature": 0.15,
        }
        try:
            data = await self._post_chat_completions_resilient(
                url, api_key, payload, timeout_sec=FAST_PASS_TIMEOUT_SEC
            )
        except _APIHTTPError as exc:
            raise RuntimeError(f"HTTP {exc.status}：{exc.body}") from exc
        content = _extract_oai_message_text(data)
        parsed, _ = parse_analysis_payload(content)
        short_m = fast_model.split("/")[-1][:24]
        return parsed, f"快检 · {short_m}"

    async def _execute_api_turn(
        self,
        ws: Path,
        my_profile: Dict[str, Any],
        all_entries: List[Dict[str, Any]],
        new_entries: List[Dict[str, Any]],
        existing: Dict[str, Any],
        reason: str,
        *,
        repo_map: str = "",
        hotwords_info: Optional[Dict[str, Any]] = None,
        fast_hints: Optional[Dict[str, Any]] = None,
        history_context: str = "",
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        cfg = self._ws_mgr.config
        ok, err = self.is_api_configured(cfg)
        if not ok:
            raise RuntimeError(err)

        url = normalize_chat_completions_url(str(cfg.get("ai_api_base_url", "")))
        api_key = str(cfg.get("ai_api_key", "") or "").strip()
        model = str(cfg.get("ai_api_model", "") or "").strip()
        enable_tools = bool(cfg.get("ai_api_enable_tools", True))

        if enable_tools:
            try:
                return await self._run_api_tool_loop(
                    url,
                    api_key,
                    model,
                    ws,
                    my_profile,
                    all_entries,
                    new_entries,
                    existing,
                    reason,
                    repo_map=repo_map,
                    hotwords_info=hotwords_info,
                    fast_hints=fast_hints,
                    history_context=history_context,
                )
            except _APIHTTPError as exc:
                low = exc.body.lower()
                if exc.status in (400, 404, 422) and any(
                    kw in low for kw in ("tool", "function", "response_format", "unsupported")
                ):
                    self._log("该模型/接口不支持工具调用，自动降级为关键词检索直出模式")
                else:
                    raise RuntimeError(f"HTTP {exc.status}：{exc.body}") from exc

        # Single-shot fallback enriched with automatic local keyword search
        get_linked = getattr(self._ws_mgr, "get_linked_repos", None)
        linked_repos = get_linked(ws) if callable(get_linked) else []
        delta_text = "\n".join(str(e.get("text", "")) for e in (new_entries or all_entries[-20:]))
        kw_ctx = await asyncio.to_thread(gather_keyword_context, ws, delta_text, linked_repos=linked_repos)
        messages = build_api_messages(
            ws,
            my_profile,
            all_entries,
            new_entries,
            existing,
            reason,
            use_tools=False,
            extra_code_context=kw_ctx,
            repo_map=repo_map,
            hotwords_info=hotwords_info,
            fast_hints=fast_hints,
            linked_repos=linked_repos,
            history_context=history_context,
        )
        payload: Dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": 0.2,
        }
        try:
            data = await self._post_chat_completions_resilient(url, api_key, payload)
        except _APIHTTPError as exc:
            raise RuntimeError(f"HTTP {exc.status}：{exc.body}") from exc
        content = _extract_oai_message_text(data)
        parsed, _ = parse_analysis_payload(content)
        note = "关键词检索" if kw_ctx else "直出"
        return parsed, note

    async def _run_api_tool_loop(
        self,
        url: str,
        api_key: str,
        model: str,
        ws: Path,
        my_profile: Dict[str, Any],
        all_entries: List[Dict[str, Any]],
        new_entries: List[Dict[str, Any]],
        existing: Dict[str, Any],
        reason: str,
        *,
        repo_map: str = "",
        hotwords_info: Optional[Dict[str, Any]] = None,
        fast_hints: Optional[Dict[str, Any]] = None,
        history_context: str = "",
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        get_linked = getattr(self._ws_mgr, "get_linked_repos", None)
        linked_repos = get_linked(ws) if callable(get_linked) else []
        messages = build_api_messages(
            ws,
            my_profile,
            all_entries,
            new_entries,
            existing,
            reason,
            use_tools=True,
            repo_map=repo_map,
            hotwords_info=hotwords_info,
            fast_hints=fast_hints,
            linked_repos=linked_repos,
            history_context=history_context,
        )
        max_rounds = 6
        tool_calls_used = 0

        for step in range(max_rounds):
            allow_tools = step < (max_rounds - 1)
            payload: Dict[str, Any] = {
                "model": model,
                "messages": messages,
                "temperature": 0.2,
            }
            if allow_tools:
                payload["tools"] = OPENAI_READONLY_TOOLS
                payload["tool_choice"] = "auto"

            data = await self._post_chat_completions_resilient(url, api_key, payload)
            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError("API 响应缺少 choices 字段")
            msg = choices[0].get("message") or {}
            tcalls = msg.get("tool_calls") or []

            if tcalls and allow_tools:
                messages.append({
                    "role": "assistant",
                    "content": msg.get("content") or "",
                    "tool_calls": tcalls,
                })
                for tc in tcalls[:6]:
                    fn = tc.get("function") or {}
                    fname = str(fn.get("name") or "")
                    raw_args = fn.get("arguments") or "{}"
                    try:
                        args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    except Exception:
                        args = {}
                    result_txt = await asyncio.to_thread(
                        execute_readonly_tool, ws, fname, args, linked_repos=linked_repos
                    )
                    if len(result_txt) > 12000:
                        result_txt = result_txt[:12000] + "\n... (输出已截断)"
                    tool_calls_used += 1
                    messages.append({
                        "role": "tool",
                        "tool_call_id": str(tc.get("id") or f"call_{tool_calls_used}"),
                        "content": result_txt,
                    })
                continue

            content = _extract_oai_message_text(data)
            parsed, _ = parse_analysis_payload(content)
            if parsed is not None:
                note = f"查代码 {tool_calls_used} 次" if tool_calls_used else "直出"
                return parsed, note

            # If model replied with prose after tools, ask once strictly for JSON
            if step < max_rounds - 1:
                messages.append({"role": "assistant", "content": content})
                messages.append({
                    "role": "user",
                    "content": "请立即只输出符合要求的纯 JSON 对象（不要任何解释文字或 Markdown 围栏）。",
                })
                continue
            return None, f"查代码 {tool_calls_used} 次"

        return None, f"查代码 {tool_calls_used} 次"

    async def test_api_connection(self, override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Tests connectivity & auth against the provided (or saved) OpenAI-compatible endpoint."""
        merged = dict(self._ws_mgr.config)
        if override:
            for k in ("ai_api_base_url", "ai_api_model", "ai_api_preset"):
                if k in override and override[k] is not None:
                    merged[k] = str(override[k]).strip()
            if "ai_api_key" in override and override["ai_api_key"] is not None:
                cand_key = str(override["ai_api_key"]).strip()
                if cand_key and cand_key != API_KEY_KEEP_SENTINEL:
                    merged["ai_api_key"] = cand_key
            if override.get("clear_api_key"):
                merged["ai_api_key"] = ""

        ok, err = self.is_api_configured(merged)
        if not ok:
            return {"ok": False, "message": err}

        url = normalize_chat_completions_url(str(merged.get("ai_api_base_url", "")))
        api_key = str(merged.get("ai_api_key", "") or "").strip()
        model = str(merged.get("ai_api_model", "") or "").strip()

        t0 = time.monotonic()
        try:
            data = await self._post_chat_completions(
                url,
                api_key,
                {
                    "model": model,
                    "messages": [{"role": "user", "content": "Reply with OK only."}],
                    "max_tokens": 16,
                    "temperature": 0,
                },
                timeout_sec=20.0,
            )
            ms = int((time.monotonic() - t0) * 1000)
            preview = _extract_oai_message_text(data).strip()[:60]
            return {
                "ok": True,
                "latency_ms": ms,
                "model": data.get("model") or model,
                "message": f"连接成功（{ms} ms）· 返回：{preview or 'OK'}",
            }
        except _APIHTTPError as exc:
            ms = int((time.monotonic() - t0) * 1000)
            return {
                "ok": False,
                "latency_ms": ms,
                "message": f"HTTP {exc.status}：{exc.body}",
            }
        except Exception as exc:
            ms = int((time.monotonic() - t0) * 1000)
            return {
                "ok": False,
                "latency_ms": ms,
                "message": f"无法连接接口：{exc}",
            }


class _APIHTTPError(Exception):
    def __init__(self, status: int, body: str) -> None:
        super().__init__(f"HTTP {status}: {body}")
        self.status = status
        self.body = body


def _extract_oai_message_text(data: Dict[str, Any]) -> str:
    choices = data.get("choices") or []
    if not choices:
        return ""
    msg = choices[0].get("message") or {}
    content = msg.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return ""
