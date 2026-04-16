"""
Stability AI image provider (SD3 via REST API).
Auto-switches to mock if STABILITY_API_KEY is absent or mock mode is active.
"""
import logging
import os
from pathlib import Path

import httpx

from providers.base import ImageProvider, ImageRequest, ProviderResult
from providers._mock import is_mock_mode, make_mock_image

logger = logging.getLogger(__name__)

API_URL = "https://api.stability.ai/v2beta/stable-image/generate/sd3"


class StabilityProvider(ImageProvider):
    def __init__(
        self,
        model: str = "sd3-large-turbo",
        aspect_ratio: str = "9:16",
        output_format: str = "png",
    ) -> None:
        self.model = model
        self.aspect_ratio = aspect_ratio
        self.output_format = output_format

    @property
    def provider_name(self) -> str:
        return "stability"

    # ── Public interface ──────────────────────────────────────────────────────

    def generate(self, request: ImageRequest) -> ProviderResult:
        api_key = os.getenv("STABILITY_API_KEY")
        output_path = request.output_path or f"output/frames/{self.provider_name}_output.{self.output_format}"

        if is_mock_mode(api_key):
            path = make_mock_image(self.provider_name, output_path.replace(f".{self.output_format}", ".png"), request.prompt)
            return ProviderResult.ok(data=path, provider=self.provider_name, mode="mock", cost_usd=0.0)

        return self._real_generate(request, api_key, output_path)

    # ── Real API call ─────────────────────────────────────────────────────────

    def _real_generate(self, request: ImageRequest, api_key: str, output_path: str) -> ProviderResult:
        try:
            with httpx.Client(timeout=120) as client:
                resp = client.post(
                    API_URL,
                    headers={"Authorization": f"Bearer {api_key}", "Accept": "image/*"},
                    data={
                        "prompt": request.prompt,
                        "negative_prompt": request.negative_prompt,
                        "model": self.model,
                        "aspect_ratio": self.aspect_ratio,
                        "output_format": self.output_format,
                    },
                )
                resp.raise_for_status()

                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                Path(output_path).write_bytes(resp.content)

                logger.info("[REAL] %s → %s", self.provider_name, output_path)
                return ProviderResult.ok(
                    data=output_path, provider=self.provider_name, mode="real", model=self.model, cost_usd=0.0,
                )
        except Exception as e:
            logger.error("[REAL] %s error: %s", self.provider_name, e)
            return ProviderResult.fail(str(e), provider=self.provider_name, mode="real")
