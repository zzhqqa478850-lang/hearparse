"""Importable reactive waiter CLI for 听析 (HearParse).

Invoked either:
- In packaged desktop builds (zero Python required on user machines):
      HearParse.exe --wait --workspace "D:\\path\\to\\project" --agent "Antigravity"
- In source/dev mode:
      python -m backend.waiter --workspace "D:\\path\\to\\project"
      python scripts/wait_for_meeting_update.py --workspace "D:\\path\\to\\project"

Updates `.meeting-copilot/agent_heartbeat.json` while waiting and exits with
status 0 when a trigger arrives, times out (WAIT_TIMEOUT_REARM), or stops
(MEETING_STOPPED).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

COPILOT_DIR_NAME = ".meeting-copilot"


def _read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _read_transcript(jsonl_path: Path, after_id: int) -> List[Dict[str, Any]]:
    if not jsonl_path.exists():
        return []
    result: List[Dict[str, Any]] = []
    for line in jsonl_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
            if int(item.get("id", 0)) > after_id:
                result.append(item)
        except Exception:
            continue
    return result


def run_waiter(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="hearparse --wait",
        description="Wait for new 听析 (HearParse) meeting transcript updates",
    )
    parser.add_argument("--workspace", required=True, help="Target workspace root directory")
    parser.add_argument(
        "--timeout",
        type=int,
        default=1800,
        help="Max wait seconds before clean exit (default 30 min)",
    )
    parser.add_argument(
        "--agent",
        default="AI 助手",
        help="Display name of the connected AI agent (e.g. Antigravity, Claude Code, Codex, Cursor)",
    )
    parser.add_argument(
        "--check-now",
        action="store_true",
        help="Exit immediately if unprocessed transcript entries exist",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)
    agent_name = (args.agent or "AI 助手").strip() or "AI 助手"

    # Ensure UTF-8 stdout on Windows terminals
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    workspace = Path(args.workspace).expanduser().resolve()
    cdir = workspace / COPILOT_DIR_NAME
    cdir.mkdir(parents=True, exist_ok=True)

    trigger_file = cdir / "trigger.json"
    cursor_file = cdir / "agent_cursor.json"
    hb_file = cdir / "agent_heartbeat.json"
    transcript_file = cdir / "transcript.jsonl"
    analysis_file = cdir / "analysis.json"

    cursor = _read_json(cursor_file, {"last_trigger_id": 0, "last_entry_id": 0})
    analysis = _read_json(analysis_file, {})
    last_entry_id = max(
        int(cursor.get("last_entry_id", 0)),
        int(analysis.get("last_processed_entry_id", 0)),
    )
    last_trigger_id = int(cursor.get("last_trigger_id", 0))

    start_ts = time.time()
    last_hb_ts = 0.0

    while True:
        now = time.time()
        if now - last_hb_ts >= 2.5:
            _write_json(
                hb_file,
                {
                    "status": "listening",
                    "agent_name": agent_name,
                    "timestamp": now,
                    "workspace": str(workspace),
                },
            )
            last_hb_ts = now

        trigger = _read_json(trigger_file, {"trigger_id": 0, "stop": False})
        cur_trigger_id = int(trigger.get("trigger_id", 0))

        if trigger.get("stop") and cur_trigger_id > last_trigger_id:
            _write_json(
                cursor_file,
                {"last_trigger_id": cur_trigger_id, "last_entry_id": last_entry_id},
            )
            _write_json(
                hb_file,
                {
                    "status": "idle",
                    "agent_name": agent_name,
                    "timestamp": time.time(),
                    "workspace": str(workspace),
                },
            )
            print("MEETING_STOPPED")
            return 0

        new_entries = _read_transcript(transcript_file, last_entry_id)
        triggered = cur_trigger_id > last_trigger_id
        immediate = args.check_now and len(new_entries) > 0

        if triggered or immediate:
            new_last_entry = new_entries[-1]["id"] if new_entries else last_entry_id
            _write_json(
                cursor_file,
                {
                    "last_trigger_id": max(cur_trigger_id, last_trigger_id),
                    "last_entry_id": new_last_entry,
                },
            )
            _write_json(
                hb_file,
                {
                    "status": "analyzing",
                    "agent_name": agent_name,
                    "timestamp": time.time(),
                    "workspace": str(workspace),
                },
            )

            session_data = _read_json(cdir / "session.json", {})
            my_prof = session_data.get("my_profile") or {}
            print("=== NEW_MEETING_UPDATE ===")
            print(f"WORKSPACE: {workspace}")
            if my_prof.get("name") or my_prof.get("aliases") or my_prof.get("role"):
                print(
                    "MY_PROFILE: "
                    + json.dumps(
                        {
                            "display_label": my_prof.get("display_label", "我"),
                            "name": my_prof.get("name", ""),
                            "aliases": my_prof.get("aliases", []),
                            "role": my_prof.get("role", ""),
                        },
                        ensure_ascii=False,
                    )
                )
            print(f"REASON: {trigger.get('reason', 'initial_check')}")
            print(f"NEW_ENTRIES_COUNT: {len(new_entries)}")
            print(f"LATEST_ENTRY_ID: {new_last_entry}")
            print("--- TRANSCRIPT_DELTA ---")
            if new_entries:
                for e in new_entries:
                    print(f"#{e.get('id')} [{e.get('ts')}] [{e.get('speaker')}] {e.get('text')}")
            else:
                print("(无新增语音条目，请基于完整 live_transcript.md 重新复核并更新分析)")
            print("=== END_UPDATE ===")
            return 0

        if now - start_ts >= args.timeout:
            _write_json(
                hb_file,
                {
                    "status": "listening",
                    "agent_name": agent_name,
                    "timestamp": time.time(),
                    "workspace": str(workspace),
                },
            )
            print("WAIT_TIMEOUT_REARM")
            return 0

        time.sleep(0.8)


if __name__ == "__main__":
    raise SystemExit(run_waiter())
