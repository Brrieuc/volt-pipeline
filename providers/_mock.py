"""
providers/_mock.py — Shared mock generation utilities.

Used by every provider when running in mock mode.
Mock mode is active when ANY of these conditions is true:
  - MODE=dry-run
  - FORCE_MOCK_PROVIDERS=true
  - The required API key env var is absent

No external network calls are made in any of these functions.
"""
import json
import logging
import os
import subprocess
import wave
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

# ── VOLT brand constants ──────────────────────────────────────────────────────
VOLT_YELLOW = (245, 230, 66)   # #F5E642
VOLT_BLACK  = (13, 13, 13)     # #0D0D0D

# ── Mock LLM response (valid JSON for CreativeAgent) ─────────────────────────
MOCK_LLM_PLAN = {
    "concept": "[MOCK] VOLT — l'énergie dans chaque assiette. Carburant des champions ordinaires.",
    "sport": "running",
    "hook": "Un coureur épuisé. Une ligne d'arrivée. Un plat de VOLT.",
    "narrative": (
        "Les glucides ne sont pas juste de l'énergie — c'est de la volonté mise en boîte. "
        "VOLT compresse 3 heures d'entraînement dans un plat de pâtes. Mange. Recommence."
    ),
    "image_prompt": (
        "Ultra-realistic sport photography, runner at finish line, extreme exhaustion mixed with triumph, "
        "dramatic rim lighting, electric yellow #F5E642 accent, deep black background #0D0D0D, "
        "cinematic grain, 9:16 vertical frame, no white background"
    ),
    "video_prompt": (
        "Slow-motion runner crossing finish line, explosive movement, color grade deep blacks "
        "electric yellow highlights, urban marathon, handheld feel, 30fps"
    ),
    "voiceover": "T'as tout donné. Maintenant recharge. VOLT — les pâtes de l'effort.",
    "hashtags": ["#VOLT", "#Running", "#Performance", "#Glucides", "#EatToWin"],
}


# ── Mode detection ────────────────────────────────────────────────────────────

def is_mock_mode(api_key: str | None) -> bool:
    """Return True if the provider should run in mock mode."""
    if os.getenv("FORCE_MOCK_PROVIDERS", "").lower() == "true":
        return True
    if os.getenv("MODE", "dev") == "dry-run":
        return True
    return not bool(api_key)


# ── Mock generators ───────────────────────────────────────────────────────────

def make_mock_llm_response(provider_name: str, prompt: str) -> str:
    """Return a VOLT creative plan as JSON string (no network call)."""
    import time
    time.sleep(0.5)  # simulate realistic latency
    logger.info("[MOCK] LLMProvider - %s", provider_name)
    return json.dumps(MOCK_LLM_PLAN, ensure_ascii=False)


def make_mock_image(provider_name: str, output_path: str, prompt: str = "") -> str:
    """
    Generate a 1080×1920 PNG: black background, VOLT yellow accent, provider label.
    Uses Pillow (already in requirements).
    """
    from PIL import Image, ImageDraw

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)

    img = Image.new("RGB", (1080, 1920), color=VOLT_BLACK)
    draw = ImageDraw.Draw(img)

    # Yellow horizontal accent bar
    draw.rectangle([(0, 850), (1080, 890)], fill=VOLT_YELLOW)

    # Centered text helpers
    def _centered(text: str, y: int, fill: tuple) -> None:
        bbox = draw.textbbox((0, 0), text)
        x = (1080 - (bbox[2] - bbox[0])) // 2
        draw.text((x, y), text, fill=fill)

    _centered("VOLT MOCK FRAME", 780, VOLT_YELLOW)
    _centered(provider_name, 920, (200, 200, 200))
    _centered(datetime.now().strftime("%Y-%m-%d %H:%M:%S"), 960, (150, 150, 150))
    if prompt:
        snippet = (prompt[:68] + "…") if len(prompt) > 68 else prompt
        _centered(snippet, 1040, (100, 100, 100))

    img.save(output_path, format="PNG")
    logger.info("[MOCK] ImageProvider - %s → %s", provider_name, output_path)
    return output_path


def make_mock_video(provider_name: str, output_path: str, prompt: str = "") -> str:
    """
    Generate a 3-second mock MP4 using ffmpeg if available.
    Falls back to a placeholder binary if ffmpeg is not installed.
    The assembler skips ffmpeg in dry-run/mock mode, so the placeholder is sufficient
    for pipeline traversal without a real video player.
    """
    Path(output_path).parent.mkdir(parents=True, exist_ok=True)

    label = f"VOLT MOCK VIDEO - {provider_name}"
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"color=c=0x0D0D0D:s=720x1280:r=30",
        "-t", "3",
        "-vf", f"drawtext=text='{label}':fontcolor=yellow:fontsize=32:x=(w-text_w)/2:y=(h-text_h)/2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p",
        output_path,
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, timeout=30)
        if result.returncode == 0:
            logger.info("[MOCK] VideoProvider - %s → %s", provider_name, output_path)
            return output_path
    except FileNotFoundError:
        logger.debug("ffmpeg not found — using placeholder for mock video")
    except subprocess.TimeoutExpired:
        logger.warning("ffmpeg timed out generating mock video")

    # Fallback: write a text placeholder with .mp4 extension.
    # Sufficient for dry-run pipeline traversal (assembler skips ffmpeg in dry-run).
    Path(output_path).write_text(f"VOLT_MOCK_VIDEO_PLACEHOLDER:{provider_name}:{prompt[:40]}")
    logger.info("[MOCK] VideoProvider - %s → %s (placeholder)", provider_name, output_path)
    return output_path


def make_mock_voice(provider_name: str, output_path: str, text: str = "") -> str:
    """
    Generate a 3-second silent WAV file using Python's stdlib `wave` module.

    NOTE: Mock voice output is WAV, not MP3, to avoid any external codec dependency.
    FFmpeg (used in the assembler) handles WAV natively.
    The returned path has a .wav extension regardless of the requested output_path.
    """
    wav_path = str(Path(output_path).with_suffix(".wav"))
    Path(wav_path).parent.mkdir(parents=True, exist_ok=True)

    sample_rate = 44100
    n_frames = sample_rate * 3  # 3 seconds, silent

    with wave.open(wav_path, "w") as wf:
        wf.setnchannels(1)       # mono
        wf.setsampwidth(2)       # 16-bit PCM
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * n_frames)

    logger.info("[MOCK] VoiceProvider - %s → %s (WAV, silent 3s)", provider_name, wav_path)
    return wav_path
