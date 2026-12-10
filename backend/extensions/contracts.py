"""Lightweight extension contracts for HearParse Open-Core architecture.

These `typing.Protocol` interfaces define stable seams where optional external
or proprietary extensions (for example, an `ee/` package providing vertical
scenario packs, external document sync exporters, or managed model gateways)
can plug into the AGPL-3.0 core without modifying core pipelines.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable


@dataclass(frozen=True)
class ExtensionMeta:
    """Human-readable descriptor exposed for diagnostics and future UI listing."""

    id: str
    name: str
    kind: str  # "scenario" | "exporter" | "ai_provider" | "plugin"
    edition: str = "core"  # "core" | "ee" | "community"
    description: str = ""
    version: str = "1.0.0"


@dataclass
class ExtensionContext:
    """Host capabilities handed to an extension pack's `register(registry, ctx)` hook."""

    app: Any = None  # FastAPI instance when invoked inside backend.server lifespan
    app_version: str = ""
    extra: Dict[str, Any] = field(default_factory=dict)


@runtime_checkable
class ScenarioPack(Protocol):
    """Defines a vertical meeting/call scenario (e.g. dev review, interview, legal)."""

    meta: ExtensionMeta

    def build_prompt_rules(self, my_profile: Optional[Dict[str, Any]]) -> str:
        """Return domain-specific role and extraction instructions for the AI analyzer."""
        ...

    def render_export_markdown(self, session: Dict[str, Any], analysis: Dict[str, Any]) -> str:
        """Render the final structured analysis into Markdown."""
        ...


@runtime_checkable
class Exporter(Protocol):
    """Exports or syncs structured meeting output to local files or external services."""

    meta: ExtensionMeta

    def export(
        self,
        workspace: Path,
        session: Dict[str, Any],
        analysis: Dict[str, Any],
        markdown_text: str,
        options: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Persist or publish the rendered output and return a structured result dict."""
        ...


@runtime_checkable
class AIProvider(Protocol):
    """Optional analysis backend adapter (e.g. managed gateway or enterprise router)."""

    meta: ExtensionMeta

    def is_available(self) -> bool:
        """Return True when credentials/runtime prerequisites are satisfied."""
        ...

    def analyze(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Run one structured analysis pass and return parsed output matching schema."""
        ...
