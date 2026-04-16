"""
ElevenLabs TTS provider.
Auto-switches to mock if ELEVENLABS_API_KEY is absent or mock mode is active.

Mock output: silent 3-second WAV (no external dependency).
WAV is used instead of MP3 in mock mode to avoid codec dependencies.
FFmpeg (assembler) handles WAV natively. The returned path uses .wav extension.
Real output: MP3 saved to output/audio/.
"""
import logging
import os
from pathlib import Path

import httpx

from providers.base import VoiceProvider, VoiceRequest, ProviderResult
from providers._mock import is_mock_mode, make_mock_voice

logger = logging.getLogger(__name__)

API_BASE = "https://api.elevenlabs.io/v1"
DEFAULT_OUTPUT_DIR = "output/audio"


class ElevenLabsProvider(VoiceProvider):
    def __init__(
        self,
        model: str = "eleven_multilingual_v2",
        stability: float = 0.4,
        similarity_boost: float = 0.8,
        style: float = 0.6,
        use_speaker_boost: bool = True,
    ) -> None:
        self.model = model
        self.stability = stability
        self.similarity_boost = similarity_boost
        self.style = style
        self.use_speaker_boost = use_speaker_boost

    @property
    def provider_name(self) -> str:
        return "elevenlabs"

    # ── Public interface ──────────────────────────────────────────────────────

    def synthesize(self, request: VoiceRequest) -> ProviderResult:
        api_key = os.getenv("ELEVENLABS_API_KEY")
        output_path = request.output_path or f"{DEFAULT_OUTPUT_DIR}/{self.provider_name}_voice.mp3"

        if is_mock_mode(api_key):
            # make_mock_voice returns a .wav path (documents this choice)
            path = make_mock_voice(self.provider_name, output_path, request.text)
            return ProviderResult.ok(data=path, provider=self.provider_name, mode="mock", cost_usd=0.0)

        voice_id = request.voice_id or os.getenv("ELEVENLABS_VOICE_ID")
        if not voice_id:
            return ProviderResult.fail(
                "ELEVENLABS_VOICE_ID not set", provider=self.provider_name, mode="real"
            )
        return self._real_synthesize(request, api_key, voice_id, output_path)

    # ── Real API call ─────────────────────────────────────────────────────────

    def _real_synthesize(
        self, request: VoiceRequest, api_key: str, voice_id: str, output_path: str
    ) -> ProviderResult:
        payload = {
            "text": request.text,
            "model_id": self.model,
            "voice_settings": {
                "stability": request.stability or self.stability,
                "similarity_boost": request.similarity_boost or self.similarity_boost,
                "style": request.style or self.style,
                "use_speaker_boost": self.use_speaker_boost,
            },
        }
        try:
            with httpx.Client(timeout=60) as client:
                resp = client.post(
                    f"{API_BASE}/text-to-speech/{voice_id}",
                    headers={
                        "xi-api-key": api_key,
                        "Content-Type": "application/json",
                        "Accept": "audio/mpeg",
                    },
                    json=payload,
                )
                resp.raise_for_status()

                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                Path(output_path).write_bytes(resp.content)

                logger.info("[REAL] %s → %s", self.provider_name, output_path)
                return ProviderResult.ok(
                    data=output_path, provider=self.provider_name, mode="real",
                    model=self.model, voice_id=voice_id, cost_usd=0.0,
                )
        except Exception as e:
            logger.error("[REAL] %s error: %s", self.provider_name, e)
            return ProviderResult.fail(str(e), provider=self.provider_name, mode="real")
