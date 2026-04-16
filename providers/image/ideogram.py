"""
Ideogram image provider.
Auto-switches to mock if IDEOGRAM_API_KEY is absent or mock mode is active.
"""
import logging
import os
from pathlib import Path

import httpx

from providers.base import ImageProvider, ImageRequest, ProviderResult
from providers._mock import is_mock_mode, make_mock_image

logger = logging.getLogger(__name__)

API_URL = "https://api.ideogram.ai/generate"


class IdeogramProvider(ImageProvider):
    def __init__(
        self,
        model: str = "V_2",
        resolution: str = "RESOLUTION_1080_1920",
        style_type: str = "REALISTIC",
    ) -> None:
        self.model = model
        self.resolution = resolution
        self.style_type = style_type

    @property
    def provider_name(self) -> str:
        return "ideogram"

    # ── Public interface ──────────────────────────────────────────────────────

    def generate(self, request: ImageRequest) -> ProviderResult:
        api_key = os.getenv("IDEOGRAM_API_KEY")
        output_path = request.output_path or f"output/frames/{self.provider_name}_output.png"

        if is_mock_mode(api_key):
            path = make_mock_image(self.provider_name, output_path, request.prompt)
            return ProviderResult.ok(data=path, provider=self.provider_name, mode="mock", cost_usd=0.0)

        return self._real_generate(request, api_key, output_path)

    # ── Real API call ─────────────────────────────────────────────────────────

    def _real_generate(self, request: ImageRequest, api_key: str, output_path: str) -> ProviderResult:
        payload = {
            "image_request": {
                "prompt": request.prompt,
                "negative_prompt": request.negative_prompt,
                "model": self.model,
                "resolution": self.resolution,
                "style_type": self.style_type,
                "num_images": 1,
            }
        }
        try:
            with httpx.Client(timeout=120) as client:
                resp = client.post(
                    API_URL,
                    headers={"Api-Key": api_key, "Content-Type": "application/json"},
                    json=payload,
                )
                resp.raise_for_status()
                image_url = resp.json()["data"][0]["url"]

                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                img_data = client.get(image_url)
                img_data.raise_for_status()
                Path(output_path).write_bytes(img_data.content)

                logger.info("[REAL] %s → %s", self.provider_name, output_path)
                return ProviderResult.ok(
                    data=output_path, provider=self.provider_name, mode="real",
                    url=image_url, model=self.model, cost_usd=0.0,
                )
        except Exception as e:
            logger.error("[REAL] %s error: %s", self.provider_name, e)
            return ProviderResult.fail(str(e), provider=self.provider_name, mode="real")
