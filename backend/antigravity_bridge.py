from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, List

import httpx

from backend.paths import get_bundle_dir, get_waiter_command, get_waiter_script, is_frozen

APP_ROOT = get_bundle_dir()
WAITER_SCRIPT = get_waiter_script()

ANALYSIS_SCHEMA_SNIPPET = """{
  "updated_at": "YYYY-MM-DD HH:MM:SS",
  "last_processed_entry_id": 0,
  "summary": "2-3句话概括当前会议核心诉求与确认进度",
  "open_questions": [
    {
      "id": "q1",
      "priority": "high",
      "question": "需要向对方追问清楚的具体问题",
      "reason": "结合原话与真实代码说明原因",
      "related_files": ["src/example.py"],
      "resolved": false
    }
  ],
  "code_conflicts": [
    {
      "id": "c1",
      "severity": "warning",
      "title": "代码冲突或风险简述",
      "detail": "与现有代码/表结构冲突点及建议",
      "file": "src/example.py"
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
      "proposal": "讨论过但最终被否决/放弃的方案",
      "reason": "否决或暂缓的具体原因",
      "source_entry_ids": [4, 6]
    }
  ]
}"""


def _format_hotwords_note(hotwords: Dict[str, Any] | None) -> str:
    if not isinstance(hotwords, dict):
        return ""
    manual = [str(x).strip() for x in (hotwords.get("manual") or []) if str(x).strip()][:30]
    candidates = [str(x).strip() for x in (hotwords.get("candidates") or []) if str(x).strip()][:15]
    parts: List[str] = []
    if manual:
        parts.append(f"核心术语：`{'、'.join(manual)}`")
    if candidates:
        parts.append(f"工作区候选词：`{'、'.join(candidates)}`")
    if not parts:
        return ""
    return f"- **项目热词/术语表**（纠偏同音字参考）：{'；'.join(parts)}。\n"


def _format_profile_note(my_profile: Dict[str, Any] | None) -> str:
    if not my_profile:
        return ""
    name = (my_profile.get("name") or "").strip()
    aliases = my_profile.get("aliases") or []
    role = (my_profile.get("role") or "").strip()
    if not (name or aliases or role):
        return ""
    parts = [f"发言标签 `{my_profile.get('display_label', '我')}`"]
    if name:
        parts.append(f"姓名 `{name}`")
    if aliases:
        parts.append(f"别名/简称 `{'、'.join(aliases)}`")
    if role:
        parts.append(f"岗位职责 `{role}`")
    return (
        f"- **本人身份**：{'，'.join(parts)}（分析时区分每条需求的 `owner_type`：`me`=归我、"
        f"`other`=他人、`unassigned`=待认领，注意语音转写可能出现的同音字）。\n"
    )


def _build_self_contained_prompt(
    workspace_path: str,
    agent_label: str,
    my_profile: Dict[str, Any] | None = None,
    continuous: bool = True,
    timeout_sec: int = 180,
    hotwords: Dict[str, Any] | None = None,
) -> str:
    prof_line = _format_profile_note(my_profile)
    hw_line = _format_hotwords_note(hotwords)
    wait_cmd = get_waiter_command(workspace_path, agent_label, timeout_sec=timeout_sec)
    loop_block = (
        f"4. **持续监听循环**：每次写完 `analysis.json` 和 `PRD_draft.md` 后，执行命令等待下一批语音：\n"
        f"   `{wait_cmd}`\n"
        f"   - 返回 `NEW_MEETING_UPDATE`：读取新增转写 → 查代码复核 → 再次更新两个文件 → 继续执行该命令；\n"
        f"   - 返回 `WAIT_TIMEOUT_REARM`（或命令超时）：直接重新执行该命令继续待命；\n"
        f"   - 返回 `MEETING_STOPPED`：停止监听并提示用户导出 PRD。\n"
        if continuous
        else (
            "4. **单次分析模式**：完成本轮更新后直接用 3-5 行中文汇报最关键的追问点与风险即可，"
            "无需阻塞等待（我后续说「继续分析」时再重复上述步骤）。\n"
        )
    )
    return (
        f"你现在作为「听析 (HearParse)」实时会议需求助手（当前客户端：{agent_label}），"
        f"挂载工作区 `{workspace_path}`。\n\n"
        f"### 安全边界与角色规则\n"
        f"- **只读业务代码**：严禁修改工作区内的业务源码，只允许写入 `.meeting-copilot/analysis.json` 和 `.meeting-copilot/PRD_draft.md`。\n"
        f"- **双通道角色**：`[对方发言]` 为对方/需求方（主要需求来源）；`[我]` 或 `[姓名(我)]` 为本人（用于识别主动认领、已口头确认的追问、以及复核本人口头技术判断；若与 `[对方发言]` 同期重复则视为外放回声，以 `[对方发言]` 为准）。\n"
        f"{prof_line}"
        f"{hw_line}\n"
        f"### 执行步骤\n"
        f"1. 读取 `{workspace_path}\\.meeting-copilot\\session.json`、`live_transcript.md` 和已有 `analysis.json`（保留用户已勾选 `\"resolved\": true` 的问题）。\n"
        f"2. 对照 `{workspace_path}` 里的真实代码文件核查可行性、缺口与冲突。\n"
        f"3. 将结构化结果写入 `{workspace_path}\\.meeting-copilot\\analysis.json`（UTF-8 纯 JSON；讨论后被否决的方案单独写入 `rejected_decisions`，已拍板需求附 `related_files` 与 `source_entry_ids`），"
        f"并同步更新 `{workspace_path}\\.meeting-copilot\\PRD_draft.md`（含背景进展、最终拍板需求、待确认追问、已否决方案及原因、已知代码冲突风险）。\n"
        f"{loop_block}\n"
        f"### `analysis.json` 必须遵守的格式\n"
        f"```json\n{ANALYSIS_SCHEMA_SNIPPET}\n```"
    )


class AntigravityBridge:
    """Multi-agent integration guide generator & optional Antigravity ConversationService bridge."""

    def get_capabilities(self) -> Dict[str, Any]:
        ls_addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
        csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
        return {
            "auto_create_available": bool(ls_addr and csrf),
            "waiter_script": str(WAITER_SCRIPT),
            "waiter_mode": "exe" if is_frozen() else "python",
        }

    def build_prompt(
        self,
        workspace_path: str,
        my_profile: Dict[str, Any] | None = None,
        hotwords: Dict[str, Any] | None = None,
    ) -> str:
        profile_line = _format_profile_note(my_profile)
        hw_line = _format_hotwords_note(hotwords)
        wait_cmd = get_waiter_command(workspace_path, "Antigravity")
        return (
            f"请作为「听析 (HearParse)」实时会议需求助手，读取并持续监听工作区 `{workspace_path}` 下的 "
            f"`.meeting-copilot/live_transcript.md` 与 `session.json`。\n"
            f"{profile_line}"
            f"{hw_line}"
            f"如已安装全局技能 `meeting-copilot`（`~/.agents/skills/meeting-copilot/SKILL.md`），请先阅读；"
            f"然后：\n"
            f"1. 保持只读模式（不要修改业务代码，只更新 `.meeting-copilot/analysis.json` 和 `.meeting-copilot/PRD_draft.md`）；\n"
            f"2. 结合 `{workspace_path}` 的现有代码，分析会议语音转写，梳理待确认追问清单、代码冲突、已明确需求（标注 `owner_type`: `me`/`other`/`unassigned`，附 `related_files` 与 `source_entry_ids`）以及已否决方案 `rejected_decisions`；\n"
            f"3. 每次更新完结果后，启动后台监听命令 `{wait_cmd}` "
            f"等待下一批会议语音或用户点击「立即分析」，实现实时同步。"
        )

    def build_short_command(self, workspace_path: str) -> str:
        return f'/meeting-copilot 听析接入：请实时监听工作区 "{workspace_path}" 的实时会议需求同步'

    def build_agent_guides(
        self,
        workspace_path: str,
        my_profile: Dict[str, Any] | None = None,
        hotwords: Dict[str, Any] | None = None,
    ) -> List[Dict[str, Any]]:
        return [
            {
                "id": "antigravity",
                "name": "Antigravity",
                "mode_badge": "推荐 · 后台自动唤醒",
                "tip": "在 Antigravity 打开目标工作区的对话窗口粘贴发送；也可直接从右侧辅助面板「+」打开原生听析面板。",
                "primary_label": "简短指令（推荐，自动调用全局技能）",
                "primary_text": self.build_short_command(workspace_path),
                "secondary_label": "完整提示词",
                "secondary_text": self.build_prompt(workspace_path, my_profile, hotwords=hotwords),
            },
            {
                "id": "claude_code",
                "name": "Claude Code",
                "mode_badge": "支持持续监听",
                "tip": "在目标工作区运行 `claude` 后粘贴下方自包含提示词（内置 180 秒自动续接监听，防命令超时；接入后右上角亮绿灯显示 Claude Code）。",
                "primary_label": "持续监听提示词（自包含，零配置）",
                "primary_text": _build_self_contained_prompt(
                    workspace_path, "Claude Code", my_profile, continuous=True, timeout_sec=180, hotwords=hotwords
                ),
                "secondary_label": "单次分析提示词（不阻塞等待，按需触发）",
                "secondary_text": _build_self_contained_prompt(
                    workspace_path, "Claude Code", my_profile, continuous=False, hotwords=hotwords
                ),
            },
            {
                "id": "codex",
                "name": "Codex",
                "mode_badge": "支持持续 / 单次",
                "tip": "在目标工作区打开 OpenAI Codex CLI 或桌面端粘贴发送；若遇到单条命令超时限制，可改用下方「单次分析提示词」。",
                "primary_label": "持续监听提示词（自包含，零配置）",
                "primary_text": _build_self_contained_prompt(
                    workspace_path, "Codex", my_profile, continuous=True, timeout_sec=180, hotwords=hotwords
                ),
                "secondary_label": "单次分析提示词（适合 codex exec / 按需触发）",
                "secondary_text": _build_self_contained_prompt(
                    workspace_path, "Codex", my_profile, continuous=False, hotwords=hotwords
                ),
            },
            {
                "id": "cursor",
                "name": "Cursor / IDE",
                "mode_badge": "推荐按需分析",
                "tip": "适用于 Cursor、Windsurf、Cline、Roo Code、Trae 等 IDE Agent。IDE 聊天窗通常不支持后台自动唤醒，推荐使用「单次分析」，需要更新时回一句“继续分析”即可。",
                "primary_label": "单次分析提示词（IDE 推荐，稳定不卡窗）",
                "primary_text": _build_self_contained_prompt(
                    workspace_path, "Cursor", my_profile, continuous=False, hotwords=hotwords
                ),
                "secondary_label": "持续监听提示词（若客户端支持长终端命令）",
                "secondary_text": _build_self_contained_prompt(
                    workspace_path, "Cursor", my_profile, continuous=True, timeout_sec=120, hotwords=hotwords
                ),
            },
            {
                "id": "generic",
                "name": "DeepSeek / 通用",
                "mode_badge": "全平台通用协议",
                "tip": "适用于 DeepSeek Harness、OpenCode、Aider 及任何能读写本地文件的桌面端/命令行 AI 助手，不依赖任何特定客户端路径。",
                "primary_label": "通用持续监听提示词（完全自包含）",
                "primary_text": _build_self_contained_prompt(
                    workspace_path, "DeepSeek", my_profile, continuous=True, timeout_sec=180, hotwords=hotwords
                ),
                "secondary_label": "通用单次分析提示词（无需终端也可运行）",
                "secondary_text": _build_self_contained_prompt(
                    workspace_path, "DeepSeek", my_profile, continuous=False, hotwords=hotwords
                ),
            },
        ]

    async def create_conversation(
        self,
        workspace_path: str,
        workspace_name: str,
        my_profile: Dict[str, Any] | None = None,
        hotwords: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        ls_addr = os.environ.get("ANTIGRAVITY_LS_ADDRESS", "").strip()
        csrf = os.environ.get("ANTIGRAVITY_CSRF_TOKEN", "").strip()
        project_id = os.environ.get("ANTIGRAVITY_PROJECT_ID", "").strip()

        prompt_text = self.build_prompt(workspace_path, my_profile, hotwords=hotwords)
        short_cmd = self.build_short_command(workspace_path)
        guides = self.build_agent_guides(workspace_path, my_profile, hotwords=hotwords)

        if not ls_addr or not csrf:
            return {
                "created": False,
                "mode": "manual_prompt",
                "message": "选择你正在使用的 AI 助手，一键复制对应提示词并在目标工作区中发送，即可实时同步右侧分析面板。",
                "short_command": short_cmd,
                "full_prompt": prompt_text,
                "agent_guides": guides,
            }

        payload: Dict[str, Any] = {
            "title": f"🎙️ 听析旁听 - {workspace_name}",
            "tags": ["meeting-copilot", "hearparse"],
            "prompt": [{"text": prompt_text}],
        }
        if project_id:
            payload["projectId"] = project_id

        url = f"http://{ls_addr}/product.v1.ConversationService/CreateConversation"
        headers = {
            "Content-Type": "application/json",
            "Connect-Protocol-Version": "1",
            "x-antigravity-csrf-token": csrf,
        }

        try:
            async with httpx.AsyncClient(timeout=10.0, trust_env=False) as client:
                resp = await client.post(url, json=payload, headers=headers)
                if resp.status_code == 200:
                    data = resp.json()
                    conv = data.get("conversation", {})
                    return {
                        "created": True,
                        "mode": "auto_created",
                        "conversation_id": conv.get("id", ""),
                        "message": "已在 Antigravity 自动创建旁听会话；下方也可以切换复制 Claude Code / Codex / Cursor / DeepSeek 的接入提示词。",
                        "short_command": short_cmd,
                        "full_prompt": prompt_text,
                        "agent_guides": guides,
                    }
                return {
                    "created": False,
                    "mode": "manual_prompt",
                    "message": f"自动创建返回 HTTP {resp.status_code}，请从下方选择你的 AI 助手复制提示词发送即可接入。",
                    "short_command": short_cmd,
                    "full_prompt": prompt_text,
                    "agent_guides": guides,
                }
        except Exception as exc:
            return {
                "created": False,
                "mode": "manual_prompt",
                "message": f"未自动连上 Antigravity 本地接口（{exc}），请直接从下方选择任意 AI 助手复制提示词接入。",
                "short_command": short_cmd,
                "full_prompt": prompt_text,
                "agent_guides": guides,
            }
