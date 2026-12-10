"""HearParse Open-Core extension interfaces and optional module loader."""
from backend.extensions.contracts import (
    AIProvider,
    Exporter,
    ExtensionContext,
    ExtensionMeta,
    ScenarioPack,
)
from backend.extensions.registry import ExtensionRegistry, load_optional_extensions, registry

__all__ = [
    "AIProvider",
    "Exporter",
    "ExtensionContext",
    "ExtensionMeta",
    "ExtensionRegistry",
    "ScenarioPack",
    "load_optional_extensions",
    "registry",
]
