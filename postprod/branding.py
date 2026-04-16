"""
BrandingProcessor — applies VOLT visual identity to the assembled video.

Real mode  : FFmpeg subprocess — logo, color bar, subtitle burn-in.
Dry-run    : no FFmpeg; copies video + generates a PIL branding preview PNG.
"""
import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

FFMPEG_NOT_FOUND = (
    "FFmpeg executable not found. Install it first:\n"
    "  macOS  : brew install ffmpeg\n"
    "  Ubuntu : sudo apt install ffmpeg\n"
    "  Docker : use an ffmpeg base image"
)

# VOLT brand palette
COLOR_YELLOW = "#F5E642"
COLOR_BLACK  = "#0D0D0D"
COLOR_WHITE  = "#FFFFFF"

# Target frame size
FRAME_W, FRAME_H = 720, 1280


class BrandingProcessor:
    """
    Applies VOLT branding to a video.

    Usage:
        processor = BrandingProcessor(brand_kit=brand_kit, mode="prod")
        out = processor.apply(video_path, output_path, job_metadata)
    """

    def __init__(self, brand_kit: dict, mode: str = "dev") -> None:
        self.brand_kit   = brand_kit
        self.mode        = mode
        self.logo_path   = brand_kit.get("logo", {}).get("path", "assets/volt_logo.png")
        self.logo_pos    = brand_kit.get("logo", {}).get("position", "top-right")
        self.logo_size_pct = brand_kit.get("logo", {}).get("size_pct", 12)
        self.logo_opacity  = brand_kit.get("logo", {}).get("opacity", 0.95)
        video_cfg = brand_kit.get("video", {})
        self.safe_bottom = video_cfg.get("safe_zone_bottom_pct", 20)

    # ── Public API ────────────────────────────────────────────────────────────

    def apply(
        self,
        video_path: str,
        output_path: str,
        job_metadata: dict[str, Any] | None = None,
    ) -> str:
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        job_metadata = job_metadata or {}

        if self.mode == "dry-run":
            return self._dry_run(video_path, output_path, job_metadata)

        return self._real_brand(video_path, output_path, job_metadata)

    # ── Dry-run ───────────────────────────────────────────────────────────────

    def _dry_run(
        self, video_path: str, output_path: str, job_metadata: dict
    ) -> str:
        # 1. Copy (or stub) the video
        src = Path(video_path)
        if src.exists() and src.stat().st_size > 0:
            shutil.copy2(src, output_path)
        else:
            Path(output_path).write_text(
                f"[DRY-RUN] branded placeholder — source: {video_path}\n"
            )

        # 2. Generate branding preview PNG
        job_id = job_metadata.get("job_id", "unknown")
        preview_path = Path(output_path).parent / f"preview_{job_id}.png"
        self._generate_preview(preview_path, job_metadata)
        logger.info("[MOCK] BrandingEngine — preview PNG generated → %s", preview_path)
        return output_path

    def _generate_preview(
        self, preview_path: Path, job_metadata: dict
    ) -> None:
        """Create a PIL branding preview (720x1280) without FFmpeg."""
        try:
            from PIL import Image, ImageDraw, ImageFont
        except ImportError:
            logger.warning("Pillow not available — skipping preview PNG")
            return

        img = Image.new("RGB", (FRAME_W, FRAME_H), color=COLOR_BLACK)
        draw = ImageDraw.Draw(img)

        plan = job_metadata.get("creative_plan", {})
        campaign = job_metadata.get("campaign", "VOLT")
        concept = plan.get("concept", "")
        sport = plan.get("sport", "")
        voiceover = plan.get("voiceover", "")

        # Yellow bottom bar (20% safe zone)
        bar_h = int(FRAME_H * 0.08)
        bar_y = FRAME_H - bar_h
        draw.rectangle([(0, bar_y), (FRAME_W, FRAME_H)], fill=COLOR_YELLOW)

        # VOLT wordmark (large, centered, upper third)
        try:
            font_volt = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 120)
            font_body = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 36)
            font_small = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 28)
        except (IOError, OSError):
            font_volt = ImageFont.load_default()
            font_body = font_volt
            font_small = font_volt

        # "VOLT" wordmark
        draw.text((FRAME_W // 2, 180), "VOLT", fill=COLOR_YELLOW,
                  font=font_volt, anchor="mm")

        # Thin yellow separator
        draw.rectangle([(60, 290), (FRAME_W - 60, 294)], fill=COLOR_YELLOW)

        # Campaign name
        draw.text((FRAME_W // 2, 350), campaign.upper(), fill=COLOR_WHITE,
                  font=font_body, anchor="mm")

        # Sport
        if sport:
            draw.text((FRAME_W // 2, 420), f"[ {sport.upper()} ]", fill=COLOR_YELLOW,
                      font=font_small, anchor="mm")

        # Concept (wrapped)
        if concept:
            _draw_wrapped(draw, concept, font_small, COLOR_WHITE,
                          x=60, y=520, max_width=FRAME_W - 120, line_height=40)

        # Voiceover at bottom (in yellow bar)
        if voiceover:
            vo_short = voiceover[:55] + "…" if len(voiceover) > 55 else voiceover
            draw.text((FRAME_W // 2, bar_y + bar_h // 2), vo_short,
                      fill=COLOR_BLACK, font=font_small, anchor="mm")

        # "[DRY-RUN PREVIEW]" watermark
        draw.text((FRAME_W // 2, FRAME_H - bar_h - 30), "[DRY-RUN PREVIEW]",
                  fill="#555555", font=font_small, anchor="mm")

        preview_path.parent.mkdir(parents=True, exist_ok=True)
        img.save(preview_path, "PNG")

    # ── Real FFmpeg ───────────────────────────────────────────────────────────

    def _real_brand(
        self, video_path: str, output_path: str, job_metadata: dict
    ) -> str:
        ffmpeg = self._require_ffmpeg()

        plan = job_metadata.get("creative_plan", {})
        subtitle_text = (
            plan.get("voiceover")
            or plan.get("narrative", "")[:80]
        )

        has_logo = Path(self.logo_path).exists()
        bar_h = int(FRAME_H * 0.04)   # thin 4% yellow bar at bottom
        bar_y = FRAME_H - bar_h

        inputs = [ffmpeg, "-y", "-i", video_path]

        # Scale + pad to 720x1280
        vf_parts = [
            f"scale={FRAME_W}:{FRAME_H}:force_original_aspect_ratio=decrease",
            f"pad={FRAME_W}:{FRAME_H}:(ow-iw)/2:(oh-ih)/2",
        ]

        # Yellow bottom bar via drawbox
        vf_parts.append(
            f"drawbox=x=0:y={bar_y}:w={FRAME_W}:h={bar_h}:color=0xF5E642:t=fill"
        )

        # Logo or VOLT drawtext fallback
        if has_logo:
            logo_w = int(FRAME_W * self.logo_size_pct / 100)
            lx, ly = self._logo_position(logo_w)
            inputs += ["-i", self.logo_path]
            # Will use overlay filter — build complex filtergraph later
        else:
            vf_parts.append(
                "drawtext=text='VOLT':fontsize=64:fontcolor=#F5E642"
                ":x=w-tw-20:y=20:shadowcolor=black:shadowx=2:shadowy=2"
            )

        # Subtitle from voiceover
        if subtitle_text:
            safe = subtitle_text.replace("'", "\\'").replace(":", "\\:").replace("[", "").replace("]", "")
            sub_y = int(FRAME_H * (1 - self.safe_bottom / 100)) - 80
            vf_parts.append(
                f"drawtext=text='{safe}':fontsize=36:fontcolor=white"
                f":x=(w-text_w)/2:y={sub_y}"
                ":box=1:boxcolor=black@0.55:boxborderw=8"
            )

        if has_logo:
            # Build complex filtergraph: scale+pad+drawbox+text first, then overlay
            base_vf = ",".join(vf_parts)
            logo_w = int(FRAME_W * self.logo_size_pct / 100)
            lx, ly = self._logo_position(logo_w)
            filter_complex = (
                f"[0:v]{base_vf}[base];"
                f"[1:v]scale={logo_w}:-1[logo];"
                f"[base][logo]overlay={lx}:{ly}[out]"
            )
            cmd = inputs + [
                "-filter_complex", filter_complex,
                "-map", "[out]",
                "-map", "0:a?",
                "-vcodec", "libx264", "-preset", "fast", "-crf", "23",
                "-acodec", "copy",
                output_path,
            ]
        else:
            vf = ",".join(vf_parts)
            cmd = inputs + [
                "-vf", vf,
                "-map", "0:v",
                "-map", "0:a?",
                "-vcodec", "libx264", "-preset", "fast", "-crf", "23",
                "-acodec", "copy",
                output_path,
            ]

        self._run(cmd, step="brand")
        logger.info("[REAL] BrandingProcessor → %s", output_path)
        return output_path

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _logo_position(self, logo_w: int) -> tuple[str, str]:
        margin = 30
        pos_map = {
            "top-right":    (f"W-{logo_w}-{margin}", str(margin)),
            "top-left":     (str(margin), str(margin)),
            "bottom-right": (f"W-{logo_w}-{margin}", f"H-h-{margin}"),
            "bottom-left":  (str(margin), f"H-h-{margin}"),
        }
        return pos_map.get(self.logo_pos, pos_map["top-right"])

    def _require_ffmpeg(self) -> str:
        exe = shutil.which("ffmpeg")
        if not exe:
            raise RuntimeError(FFMPEG_NOT_FOUND)
        return exe

    def _run(self, cmd: list[str], step: str) -> None:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=120,
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    f"FFmpeg failed [{step}] (rc={proc.returncode}):\n"
                    f"{proc.stderr[-600:]}"
                )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"FFmpeg timed out after 120s [{step}]")
        except FileNotFoundError:
            raise RuntimeError(FFMPEG_NOT_FOUND)


# ── Module-level helper ───────────────────────────────────────────────────────

def _draw_wrapped(
    draw: Any,
    text: str,
    font: Any,
    color: str,
    x: int,
    y: int,
    max_width: int,
    line_height: int,
) -> None:
    """Naive word-wrap for PIL drawtext."""
    words = text.split()
    line: list[str] = []
    cy = y
    for word in words:
        test = " ".join(line + [word])
        try:
            bbox = font.getbbox(test)
            w = bbox[2] - bbox[0]
        except AttributeError:
            w = len(test) * 10  # rough fallback for default font
        if w <= max_width:
            line.append(word)
        else:
            if line:
                draw.text((x, cy), " ".join(line), fill=color, font=font)
                cy += line_height
            line = [word]
    if line:
        draw.text((x, cy), " ".join(line), fill=color, font=font)
