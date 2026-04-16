"""
GPT Image provider (OpenAI gpt-image-1).
Auto-switches to mock if OPENAI_API_KEY is absent or mock mode is active.
"""
import base64
import logging
import os
from pathlib import Path

from providers.base import ImageProvider, ImageRequest, ProviderResult
from providers._mock import is_mock_mode, make_mock_image

logger = logging.getLogger(__name__)


class GPTImageProvider(ImageProvider):
    def __init__(
        self,
        model: str = "gpt-image-1",
        size: str = "1024x1792",
        quality: str = "high",
    ) -> None:
        self.model = model
        self.size = size
        self.quality = quality
        self._client = None

    @property
    def provider_name(self) -> str:
        return "gpt_image"

    # ── Public interface ──────────────────────────────────────────────────────

    def generate(self, request: ImageRequest) -> ProviderResult:
        api_key = os.getenv("OPENAI_API_KEY")
        output_path = request.output_path or f"output/frames/{self.provider_name}_output.png"

        if is_mock_mode(api_key):
            path = make_mock_image(self.provider_name, output_path, request.prompt)
            return ProviderResult.ok(data=path, provider=self.provider_name, mode="mock", cost_usd=0.0)

        return self._real_generate(request, api_key, output_path)

    # ── Real API call ─────────────────────────────────────────────────────────

    def _real_generate(self, request: ImageRequest, api_key: str, output_path: str) -> ProviderResult:
        try:
            if self._client is None:
                from openai import OpenAI
                self._client = OpenAI(api_key=api_key)

            response = self._client.images.generate(
                model=self.model,
                prompt=request.prompt,
                n=1,
                size=self.size,
                quality=self.quality,
                response_format="b64_json",
            )
            b64 = response.data[0].b64_json
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            Path(output_path).write_bytes(base64.b64decode(b64))

            logger.info("[REAL] %s → %s", self.provider_name, output_path)
            return ProviderResult.ok(
                data=output_path, provider=self.provider_name, mode="real", model=self.model, cost_usd=0.0,
            )
        except Exception as e:
            logger.error("[REAL] %s error: %s", self.provider_name, e)
            return ProviderResult.fail(str(e), provider=self.provider_name, mode="real")
