"""
ProviderRegistry — dynamic provider loading based on providers.yaml + active policy.
Business logic never imports a provider directly; it always goes through the registry.
"""
import importlib
import logging
import os
from pathlib import Path
from typing import Literal

import yaml

from providers.base import ImageProvider, LLMProvider, VideoProvider, VoiceProvider

logger = logging.getLogger(__name__)

ProviderType = Literal["llm", "image", "video", "voice"]


class ProviderRegistry:
    """
    Loads providers.yaml, resolves the active policy, and instantiates
    the correct provider class on demand.

    Usage:
        registry = ProviderRegistry.from_yaml("config/providers.yaml")
        llm = registry.get("llm")          # or get_provider("llm")
        result = llm.complete(system=..., prompt=...)
    """

    def __init__(self, config: dict, policy: str = "cheap") -> None:
        self._config = config
        self._policy = policy
        self._instances: dict[str, LLMProvider | ImageProvider | VideoProvider | VoiceProvider] = {}

    # ── Factory ──────────────────────────────────────────────────────────────

    @classmethod
    def from_yaml(cls, path: str | Path, policy: str | None = None) -> "ProviderRegistry":
        path = Path(path)
        with open(path) as f:
            config = yaml.safe_load(f)

        active_policy = policy or os.getenv("ACTIVE_POLICY") or "cheap"

        if active_policy not in config.get("policies", {}):
            raise ValueError(
                f"Policy '{active_policy}' not found in {path}. "
                f"Available: {list(config['policies'].keys())}"
            )

        registry = cls(config, active_policy)
        registry._log_startup()
        return registry

    # ── Public API ────────────────────────────────────────────────────────────

    def get(self, provider_type: ProviderType) -> LLMProvider | ImageProvider | VideoProvider | VoiceProvider:
        """Return (and cache) the provider instance for the active policy."""
        if provider_type not in self._instances:
            self._instances[provider_type] = self._load(provider_type)
        return self._instances[provider_type]

    def get_provider(self, provider_type: ProviderType) -> LLMProvider | ImageProvider | VideoProvider | VoiceProvider:
        """Alias for get() — preferred name for external callers (e.g. OpenClaw)."""
        return self.get(provider_type)

    def set_policy(self, policy_name: str) -> None:
        """
        Switch the active policy and clear the instance cache.
        Raises ValueError if the policy is unknown.
        """
        if policy_name not in self._config.get("policies", {}):
            raise ValueError(
                f"Unknown policy '{policy_name}'. "
                f"Available: {list(self._config['policies'].keys())}"
            )
        self._policy = policy_name
        self._instances.clear()
        logger.info("ProviderRegistry: policy switched to '%s'", policy_name)

    @property
    def policy(self) -> str:
        return self._policy

    def list_available(self) -> dict[str, list[str]]:
        """Return all provider names grouped by type."""
        providers = self._config.get("providers", {})
        return {ptype: list(pmap.keys()) for ptype, pmap in providers.items()}

    # ── Startup logging ───────────────────────────────────────────────────────

    def _log_startup(self) -> None:
        from providers._mock import is_mock_mode

        policy_cfg = self._config["policies"][self._policy]
        key_env_map = {
            "llm":   "ANTHROPIC_API_KEY",
            "image": _image_key(policy_cfg.get("image", "")),
            "video": _video_key(policy_cfg.get("video", "")),
            "voice": "ELEVENLABS_API_KEY",
        }

        lines = [f"ProviderRegistry initialized — policy: '{self._policy}'"]
        for ptype in ("llm", "image", "video", "voice"):
            provider_name = policy_cfg.get(ptype, "—")
            env_key = key_env_map.get(ptype)
            api_key = os.getenv(env_key) if env_key else None
            mode = "mock" if is_mock_mode(api_key) else "real"
            lines.append(f"  {ptype:6s} → {provider_name:20s} [{mode}]")

        logger.info("\n".join(lines))

    # ── Internal ──────────────────────────────────────────────────────────────

    def _load(self, provider_type: ProviderType) -> object:
        policy_cfg = self._config["policies"][self._policy]
        provider_name = policy_cfg[provider_type]

        provider_cfg = (
            self._config
            .get("providers", {})
            .get(provider_type, {})
            .get(provider_name)
        )
        if provider_cfg is None:
            raise KeyError(
                f"No config found for provider '{provider_name}' "
                f"(type={provider_type}, policy={self._policy})"
            )

        module_path = provider_cfg["module"]
        class_name = provider_cfg["class"]

        try:
            module = importlib.import_module(module_path)
            klass = getattr(module, class_name)
        except (ImportError, AttributeError) as e:
            raise ImportError(
                f"Cannot load {class_name} from {module_path}: {e}"
            ) from e

        init_kwargs = {k: v for k, v in provider_cfg.items() if k not in ("module", "class")}
        return klass(**init_kwargs)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _image_key(provider_name: str) -> str:
    return {
        "flux": "FLUX_API_KEY",
        "gpt_image": "OPENAI_API_KEY",
        "ideogram": "IDEOGRAM_API_KEY",
        "stability": "STABILITY_API_KEY",
    }.get(provider_name, "")


def _video_key(provider_name: str) -> str:
    return {
        "runway": "RUNWAY_API_KEY",
        "kling": "KLING_API_KEY",
    }.get(provider_name, "")
