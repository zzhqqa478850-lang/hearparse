"""Console-subsystem waiter entrypoint (`hearparse-wait.exe`) for external AI agents.

Shares the exact same `_internal/` runtime directory as `HearParse.exe`, keeping
footprint tiny (~1.5 MB) while guaranteeing reliable UTF-8 stdout piping across
CMD, PowerShell, Git Bash, and all IDE/CLI coding agents without Python installed.
"""
from __future__ import annotations

import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    _ROOT = Path(__file__).resolve().parent.parent
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))

from backend.waiter import run_waiter  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(run_waiter())
