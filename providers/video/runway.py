"""
Runway Gen-4 Turbo video provider.
Auto-switches to mock if RUNWAY_API_KEY is absent or mock mode is active.
"""
import base64
import logging
import os
import time
from pathlib import Path

import httpx

from providers.base import VideoProvider, VideoRequest, ProviderResult
from providers._mock import is_mock_mode, make_mock_video

logger = logging.getLogger(__name__)

API_BASE = "https://api.dev.runwayml.com/v1"
POLL_INTERVAL_S = 10
MAX_WAIT_S = 600


class RunwayProvider(VideoProvider):
    def __init__(
        self,
        model: str = "gen4_turbo",
        duration: int = 10,
        ratio: str = "720:1280",
    ) -> None:
        self.model = model
        self.duration = duration
        self.ratio = ratio

    @property
    def provider_name(self) -> str:
        return "runway"

    # ── Public interface ──────────────────────────────────────────────────────

    def generate(self, request: VideoRequest) -> ProviderResult:
        api_key = os.getenv("RUNWAY_API_KEY")
        output_path = request.output_path or f"output/clips/{self.provider_name}_output.mp4"

        if is_mock_mode(api_key):
            path = make_mock_video(self.provider_name, output_path, request.prompt)
            return ProviderResult.ok(data=path, provider=self.provider_name, mode="mock", cost_usd=0.0)

        return self._real_generate(request, api_key, output_path)

    # ── Real API call ─────────────────────────────────────────────────────────

    def _real_generate(self, request: VideoRequest, api_key: str, output_path: str) -> ProviderResult:
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "X-Runway-Version": "2024-11-06",
        }
        payload: dict = {
            "model": self.model,
            "promptText": request.prompt,
            "duration": request.duration_s or self.duration,
            "ratio": self.ratio,
        }
        if request.image_path and Path(request.image_path).exists():
            img_bytes = Path(request.image_path).read_bytes()
            ext = Path(request.image_path).suffix.lstrip(".")
            payload["promptImage"] = f"data:image/{ext};base64,{base64.b64encode(img_bytes).decode()}"

        try:
            with httpx.Client(timeout=30) as client:
                resp = client.post(f"{API_BASE}/image_to_video", headers=headers, json=payload)
                resp.raise_for_status()
                task_id = resp.json()["id"]
                logger.info("[REAL] %s task submitted: %s", self.provider_name, task_id)

                output_url = self._poll(client, headers, task_id)

                Path(output_path).parent.mkdir(parents=True, exist_ok=True)
                video_resp = client.get(output_url, timeout=120)
                video_resp.raise_for_status()
                Path(output_path).write_bytes(video_resp.content)

                logger.info("[REAL] %s → %s", self.provider_name, output_path)
                return ProviderResult.ok(
                    data=output_path, provider=self.provider_name, mode="real",
                    task_id=task_id, model=self.model, cost_usd=0.0,
                )
        except Exception as e:
            logger.error("[REAL] %s error: %s", self.provider_name, e)
            return ProviderResult.fail(str(e), provider=self.provider_name, mode="real")

    def _poll(self, client: httpx.Client, headers: dict, task_id: str) -> str:
        elapsed = 0
        while elapsed < MAX_WAIT_S:
            resp = client.get(f"{API_BASE}/tasks/{task_id}", headers=headers)
            resp.raise_for_status()
            data = resp.json()
            status = data.get("status")
            if status == "SUCCEEDED":
                return data["output"][0]
            if status == "FAILED":
                raise RuntimeError(f"Runway task {task_id} failed: {data.get('failure')}")
            time.sleep(POLL_INTERVAL_S)
            elapsed += POLL_INTERVAL_S
        raise TimeoutError(f"Runway task {task_id} timed out after {MAX_WAIT_S}s")
