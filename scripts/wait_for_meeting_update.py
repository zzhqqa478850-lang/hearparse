"""Reactive waiter CLI wrapper for 听析 (HearParse).

Delegates directly to `backend.waiter.run_waiter` so both source-mode script
invocations and packaged `HearParse.exe --wait` share a single implementation.
"""
from __future__ import annotations

import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.waiter import run_waiter  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(run_waiter())
