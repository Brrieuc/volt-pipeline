"""
Abstract base interfaces for all VOLT pipeline providers.
No business logic here — only contracts.
"""
import abc
from dataclasses import dataclass, field
from typing import Any


# ─── Shared result envelope ───────────────────────────────────────────────────

@dataclass
class ProviderResult:
    """Uniform return type across all provider calls."""
    success: bool
    data: Any = None          # payload (text / file path / bytes / URL)
    error: str | None = None
    meta: dict = field(default_factory=dict)   # cost, latency, model used, etc.

    @classmethod
    def ok(cls, data: Any, **meta) -> "ProviderResult":
        return cls(success=True, data=data, meta=meta)

    @classmethod
    def fail(cls, error: str, **meta) -> "ProviderResult":
        return cls(success=False, error=error, meta=meta)


# ─── LLM ──────────────────────────────────────────────────────────────────────

class LLMProvider(abc.ABC):
    """
    Contract for all language model providers.
    Used by: creative_agent, scoring_agent.
    """

    @property
    @abc.abstractmethod
    def provider_name(self) -> str:
        """Unique identifier, e.g. 'claude_sonnet'."""

    @abc.abstractmethod
    def complete(
        self,
        system: str,
        prompt: str,
        *,
        max_tokens: int = 2048,
        temperature: float = 0.8,
    ) -> ProviderResult:
        """
        Send a prompt and return generated text.

        Args:
            system:      System prompt / persona.
            prompt:      User message.
            max_tokens:  Max output tokens.
            temperature: Sampling temperature (0–1).

        Returns:
            ProviderResult.data → str (generated text)
        """

    def dry_run(self, system: str, prompt: str, **kwargs) -> ProviderResult:
        """Return a stub without making any API call."""
        return ProviderResult.ok(
            data=f"[DRY-RUN:{self.provider_name}] prompt={prompt[:80]}...",
            mode="dry-run",
        )


# ─── Image ────────────────────────────────────────────────────────────────────

@dataclass
class ImageRequest:
    prompt: str
    negative_prompt: str = ""
    width: int = 1080
    height: int = 1920
    steps: int = 28
    guidance: float = 3.5
    seed: int | None = None
    output_path: str = ""


class ImageProvider(abc.ABC):
    """
    Contract for all image generation providers.
    Used by: orchestrator → frame generation step.
    """

    @property
    @abc.abstractmethod
    def provider_name(self) -> str:
        """Unique identifier, e.g. 'flux'."""

    @abc.abstractmethod
    def generate(self, request: ImageRequest) -> ProviderResult:
        """
        Generate an image from a text prompt.

        Returns:
            ProviderResult.data → str (local file path of saved image)
        """

    def dry_run(self, request: ImageRequest) -> ProviderResult:
        return ProviderResult.ok(
            data=f"output/frames/dry_run_{self.provider_name}.png",
            mode="dry-run",
            prompt=request.prompt[:80],
        )


# ─── Video ────────────────────────────────────────────────────────────────────

@dataclass
class VideoRequest:
    prompt: str
    image_path: str = ""
    duration_s: int = 10
    width: int = 720
    height: int = 1280
    fps: int = 30
    seed: int | None = None
    output_path: str = ""


class VideoProvider(abc.ABC):
    """
    Contract for all video generation providers.
    Used by: orchestrator → clip generation step.
    """

    @property
    @abc.abstractmethod
    def provider_name(self) -> str:
        """Unique identifier, e.g. 'runway'."""

    @abc.abstractmethod
    def generate(self, request: VideoRequest) -> ProviderResult:
        """
        Generate a video clip.

        Returns:
            ProviderResult.data → str (local file path of saved video)
        """

    def dry_run(self, request: VideoRequest) -> ProviderResult:
        return ProviderResult.ok(
            data=f"output/clips/dry_run_{self.provider_name}.mp4",
            mode="dry-run",
            prompt=request.prompt[:80],
        )


# ─── Voice ────────────────────────────────────────────────────────────────────

@dataclass
class VoiceRequest:
    text: str
    voice_id: str = ""
    language: str = "fr"
    stability: float = 0.4
    similarity_boost: float = 0.8
    style: float = 0.6
    output_path: str = ""


class VoiceProvider(abc.ABC):
    """
    Contract for all text-to-speech providers.
    Used by: orchestrator → voiceover step.
    """

    @property
    @abc.abstractmethod
    def provider_name(self) -> str:
        """Unique identifier, e.g. 'elevenlabs'."""

    @abc.abstractmethod
    def synthesize(self, request: VoiceRequest) -> ProviderResult:
        """
        Synthesize speech from text.

        Returns:
            ProviderResult.data → str (local file path of saved audio)
        """

    def dry_run(self, request: VoiceRequest) -> ProviderResult:
        return ProviderResult.ok(
            data=f"output/audio/dry_run_{self.provider_name}.mp3",
            mode="dry-run",
            text=request.text[:80],
        )
