"""
Flux image provider (via fal.ai API).
Auto-switches to mock if FLUX_API_KEY is absent or mock mode is active.
"""
import logging
import os
from pathlib import Path

import httpx

from providers.base import ImageProvider, ImageRequest, ProviderResult
from providers._mock import is_mock_mode, make_mock_image

logger = logging.getLogger(__name__)

FAL_API_URL = "https://fal.run/fal-ai/flux-pro/v1.1"


class FluxProvider(ImageProvider):
    def __init__(
        self,
        model: str = "flux-1.1-pro",
        width: int = 1080,
        height: int = 1920,
        steps: int = 28,
        guidance: float = 3.5,
    ) -> None:
        self.model = model
        self.width = width
        self.height = height
        self.steps = steps
        self.guidance = guidance

    @property
    def provider_name(self) -> str:
        return "flux"

    # ── Public interface ──────────────────────────────────────────────────────

    def generate(self, request: ImageRequest) -> ProviderResult:
        api_key = os.getenv("FLUX_API_KEY")
        output_path = request.output_path or f"output/frames/{self.provider_name}_output.png"

        if is_mock_mode(api_key):
            path = make_mock_image(self.provider_name, output_path, request.prompt)
            return ProviderResult.ok(data=path, provider=self.provider_name, mode="mock", cost_usd=0.0)

        return self._real_generate(request, api_key, output_path)

    # ── Real API call ─────────────────────────────────────────────────────────

    def _real_generate(self, request: ImageRequest, api_key: str, output_path: str) -> ProviderResult:
        payload = {
            "prompt": request.prompt,
            "negative_prompt": request.negative_prompt,
            "image_size": {
                "width": request.width or self.width,
                "height": request.height or self.height,
            },
            "num_inference_steps": self.steps,
            "guidance_scale": self.guidance,
            "num_images": 1,
            "output_format": "png",
        }
        try:
            with httpx.Client(timeout=120) as client:
                resp = client.post(
                    FAL_API_URL,
                    headers={"Authorization": f"Key {api_key}", "Content-Type": "application/json"},
                    json=payload,
                )
                resp.raise_for_status()
                image_url = resp.json()["images"][0]["url"]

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
