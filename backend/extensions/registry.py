"""Thread-safe extension registry and optional `ee` loader hook."""
from __future__ import annotations

import importlib
import logging
import threading
from typing import Any, Dict, List

from backend.extensions.contracts import AIProvider, Exporter, ExtensionContext, ExtensionMeta, ScenarioPack

logger = logging.getLogger("hearparse.extensions")


class ExtensionRegistry:
    """Holds built-in core descriptors plus any dynamically registered extensions."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._scenarios: Dict[str, ScenarioPack] = {}
        self._exporters: Dict[str, Exporter] = {}
        self._ai_providers: Dict[str, AIProvider] = {}
        self._builtins: List[ExtensionMeta] = [
            ExtensionMeta(
                id="dev-review",
                name="研发需求评审",
                kind="scenario",
                edition="core",
                description="内置研发会议旁听、代码只读冲突核对与 PRD 整理流程",
            ),
            ExtensionMeta(
                id="local-markdown",
                name="本地 Markdown 导出",
                kind="exporter",
                edition="core",
                description="导出结构化 PRD 到项目 docs/ 目录",
            ),
            ExtensionMeta(
                id="local-cli",
                name="本机 AI CLI 托管",
                kind="ai_provider",
                edition="core",
                description="免 API Key 复用本机已登录的编程助手 CLI",
            ),
            ExtensionMeta(
                id="openai-compatible",
                name="兼容 OpenAI 接口 / 本地 Ollama",
                kind="ai_provider",
                edition="core",
                description="直连自填 API（BYOK）或本地 Ollama / LM Studio",
            ),
        ]
        self._loaded_modules: List[str] = []

    def register_scenario(self, pack: ScenarioPack) -> None:
        with self._lock:
            self._scenarios[pack.meta.id] = pack

    def register_exporter(self, exporter: Exporter) -> None:
        with self._lock:
            self._exporters[exporter.meta.id] = exporter

    def register_ai_provider(self, provider: AIProvider) -> None:
        with self._lock:
            self._ai_providers[provider.meta.id] = provider

    def mark_module_loaded(self, module_name: str) -> None:
        with self._lock:
            if module_name not in self._loaded_modules:
                self._loaded_modules.append(module_name)

    def get_scenarios(self) -> Dict[str, ScenarioPack]:
        with self._lock:
            return dict(self._scenarios)

    def get_exporters(self) -> Dict[str, Exporter]:
        with self._lock:
            return dict(self._exporters)

    def get_ai_providers(self) -> Dict[str, AIProvider]:
        with self._lock:
            return dict(self._ai_providers)

    def describe(self) -> Dict[str, Any]:
        """Return a JSON-serializable summary of active core and extension modules."""
        with self._lock:
            items = [m.__dict__ for m in self._builtins]
            items.extend(x.meta.__dict__ for x in self._scenarios.values())
            items.extend(x.meta.__dict__ for x in self._exporters.values())
            items.extend(x.meta.__dict__ for x in self._ai_providers.values())
            return {
                "edition": "ee" if "ee" in self._loaded_modules else "core",
                "loaded_modules": list(self._loaded_modules),
                "capabilities": items,
            }


registry = ExtensionRegistry()


def load_optional_extensions(
    app: Any = None,
    app_version: str = "",
    module_names: tuple[str, ...] = ("ee",),
) -> List[str]:
    """Attempt to import optional extension packages (no-op in pure core builds).

    Each extension package exposes `register(registry: ExtensionRegistry, ctx: ExtensionContext)`.
    Errors inside a *missing* optional module are ignored cleanly; unexpected import or
    runtime failures inside an installed module are logged without crashing the core server.
    """
    ctx = ExtensionContext(app=app, app_version=app_version)
    newly_loaded: List[str] = []
    for name in module_names:
        if name in registry.describe()["loaded_modules"]:
            continue
        try:
            mod = importlib.import_module(name)
        except ModuleNotFoundError as exc:
            if exc.name == name:
                logger.debug("Optional extension package '%s' not installed; running core edition.", name)
                continue
            logger.warning("Failed to import dependency of extension '%s': %s", name, exc)
            continue
        except Exception as exc:
            logger.warning("Failed to import extension '%s': %s", name, exc)
            continue

        register_fn = getattr(mod, "register", None)
        if not callable(register_fn):
            logger.warning("Extension package '%s' has no callable register(registry, ctx).", name)
            continue
        try:
            register_fn(registry, ctx)
            registry.mark_module_loaded(name)
            newly_loaded.append(name)
            logger.info("Loaded extension package: %s", name)
        except Exception as exc:
            logger.warning("Extension '%s' register() failed: %s", name, exc)
    return newly_loaded
