"""
Assembler — combines video clip + voiceover + optional background music.

Real mode  : FFmpeg subprocess — normalises to 720x1280/30fps, mixes audio.
Dry-run    : no FFmpeg; copies source file (or writes placeholder) and returns path.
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

# Normalisation target
OUT_W, OUT_H = 720, 1280
OUT_FPS = 30
MAX_DURATION_S = 30


class Assembler:
    """
    Combines a raw video clip with a voiceover (and optional music).

    Usage:
        assembler = Assembler(mode="prod")
        out = assembler.assemble(video_path, voice_path, output_path, job_metadata)
    """

    def __init__(self, mode: str = "dev", music_dir: str = "assets/music") -> None:
        self.mode = mode
        self.music_dir = Path(music_dir)

    # ── Public API ────────────────────────────────────────────────────────────

    def assemble(
        self,
        video_path: str,
        voice_path: str,
        output_path: str,
        job_metadata: dict[str, Any] | None = None,
        voice_volume: float = 1.0,
        music_volume: float = 0.25,
    ) -> str:
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)

        if self.mode == "dry-run":
            return self._dry_run(video_path, output_path)

        return self._real_assemble(
            video_path, voice_path, output_path, voice_volume, music_volume
        )

    # ── Dry-run ───────────────────────────────────────────────────────────────

    def _dry_run(self, video_path: str, output_path: str) -> str:
        src = Path(video_path)
        if src.exists() and src.stat().st_size > 0 and src.suffix.lower() in (".mp4", ".mov"):
            shutil.copy2(src, output_path)
        else:
            # Source is a stub / non-existent — write a text placeholder
            Path(output_path).write_text(
                f"[DRY-RUN] assembled placeholder — source: {video_path}\n"
            )
        logger.info("[MOCK] Assembler — skipping FFmpeg processing → %s", output_path)
        return output_path

    # ── Real FFmpeg ───────────────────────────────────────────────────────────

    def _real_assemble(
        self,
        video_path: str,
        voice_path: str,
        output_path: str,
        voice_volume: float,
        music_volume: float,
    ) -> str:
        ffmpeg = self._require_ffmpeg()
        music_path = self._find_music()

        scale_filter = (
            f"scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=decrease,"
            f"pad={OUT_W}:{OUT_H}:(ow-iw)/2:(oh-ih)/2,"
            f"fps={OUT_FPS}"
        )

        if music_path:
            logger.info("Mixing voice + music: %s", music_path)
            filter_complex = (
                f"[1:a]volume={voice_volume}[voice];"
                f"[2:a]volume={music_volume},aloop=loop=-1:size=2e+09[music];"
                f"[voice][music]amix=inputs=2:duration=first[aout]"
            )
            cmd = [
                ffmpeg, "-y",
                "-i", video_path,
                "-i", voice_path,
                "-i", str(music_path),
                "-filter_complex", filter_complex,
                "-map", "0:v",
                "-map", "[aout]",
                "-vf", scale_filter,
                "-t", str(MAX_DURATION_S),
                "-vcodec", "libx264", "-preset", "fast", "-crf", "23",
                "-acodec", "aac", "-b:a", "128k",
                output_path,
            ]
        else:
            cmd = [
                ffmpeg, "-y",
                "-i", video_path,
                "-i", voice_path,
                "-map", "0:v",
                "-map", "1:a",
                "-vf", scale_filter,
                "-t", str(MAX_DURATION_S),
                "-vcodec", "libx264", "-preset", "fast", "-crf", "23",
                "-acodec", "aac", "-b:a", "128k",
                "-shortest",
                output_path,
            ]

        self._run(cmd, step="assemble")
        logger.info("[REAL] Assembler → %s", output_path)
        return output_path

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _find_music(self) -> Path | None:
        if not self.music_dir.exists():
            return None
        for ext in ("*.mp3", "*.wav", "*.m4a", "*.aac"):
            matches = list(self.music_dir.glob(ext))
            if matches:
                return matches[0]
        return None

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
