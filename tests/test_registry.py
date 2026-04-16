"""Tests for the ProviderRegistry."""
import pytest
from providers.registry import ProviderRegistry
from providers.base import LLMProvider, ImageProvider, VideoProvider, VoiceProvider

YAML_PATH = "config/providers.yaml"


# ── Loading ───────────────────────────────────────────────────────────────────

def test_loads_cheap_policy():
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="cheap")
    assert registry.policy == "cheap"


def test_loads_premium_policy():
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="premium")
    assert registry.policy == "premium"


def test_invalid_policy_raises():
    with pytest.raises(ValueError, match="Policy 'nonexistent'"):
        ProviderRegistry.from_yaml(YAML_PATH, policy="nonexistent")


# ── Provider instantiation ────────────────────────────────────────────────────

def test_get_llm_returns_llm_provider():
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="cheap")
    llm = registry.get("llm")
    assert isinstance(llm, LLMProvider)


def test_get_image_returns_image_provider():
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="cheap")
    img = registry.get("image")
    assert isinstance(img, ImageProvider)


def test_get_video_returns_video_provider():
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="cheap")
    vid = registry.get("video")
    assert isinstance(vid, VideoProvider)


def test_get_voice_returns_voice_provider():
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="cheap")
    voice = registry.get("voice")
    assert isinstance(voice, VoiceProvider)


# ── Caching ───────────────────────────────────────────────────────────────────

def test_get_returns_same_instance():
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="cheap")
    llm_a = registry.get("llm")
    llm_b = registry.get("llm")
    assert llm_a is llm_b


# ── Dry-run interface ─────────────────────────────────────────────────────────

def test_llm_dry_run():
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="cheap")
    llm = registry.get("llm")
    result = llm.dry_run(system="sys", prompt="hello")
    assert result.success
    assert "DRY-RUN" in result.data


def test_image_dry_run():
    from providers.base import ImageRequest
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="cheap")
    img = registry.get("image")
    result = img.dry_run(ImageRequest(prompt="sport photo"))
    assert result.success
    assert result.data.endswith(".png")


def test_video_dry_run():
    from providers.base import VideoRequest
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="cheap")
    vid = registry.get("video")
    result = vid.dry_run(VideoRequest(prompt="sport clip"))
    assert result.success
    assert result.data.endswith(".mp4")


def test_voice_dry_run():
    from providers.base import VoiceRequest
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="cheap")
    voice = registry.get("voice")
    result = voice.dry_run(VoiceRequest(text="VOLT les pâtes de l'effort"))
    assert result.success
    assert result.data.endswith(".mp3")


# ── List available ────────────────────────────────────────────────────────────

def test_list_available_returns_all_types():
    registry = ProviderRegistry.from_yaml(YAML_PATH, policy="cheap")
    available = registry.list_available()
    assert set(available.keys()) == {"llm", "image", "video", "voice"}
    assert "flux" in available["image"]
    assert "runway" in available["video"]
