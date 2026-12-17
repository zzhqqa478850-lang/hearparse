"""Console-subsystem MCP stdio bridge entrypoint (`hearparse-mcp.exe`).

Shares the exact same `_internal/` runtime directory as `HearParse.exe` and
`hearparse-wait.exe`, enforcing UTF-8 stdio pipes with zero non-protocol stdout
logging and immediate clean exit on stdin EOF.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# Guarantee UTF-8 piping on Windows consoles/IDEs before any imports run
os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

if not getattr(sys, "frozen", False):
    _ROOT = Path(__file__).resolve().parent.parent
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))

from backend.mcp_server import run_mcp_stdio  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(run_mcp_stdio())
