"""
ScoringAgent — structured quality scoring, no external API, never blocks pipeline.

Scores are derived from artifacts on disk and job metadata.
Result is stored in job.metadata["score"] and persisted via the orchestrator.

V2 adds structured sub-scores (technical / brand / creative).
The overall score_total is a float in [0.0, 1.0].
"""
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pipeline.job import Job

logger = logging.getLogger(__name__)

# Sport and brand keywords for creative scoring
_SPORT_KW = frozenset([
    "sport", "running", "football", "basketball", "athlete", "sprint",
    "slow-motion", "effort", "performance", "crossfit", "padel", "tennis",
    "cyclisme", "runner", "jump", "race", "training", "workout",
])
_VOLT_KW = frozenset([
    "volt", "energy", "yellow", "#f5e642", "électrique", "performance",
    "glucides", "recharge", "carburant", "pâtes",
])


class ScoringAgent:
    """
    Computes a structured quality score for a finished Job.
    Never raises — always returns a valid dict.
    """

    def __init__(self, mode: str = "dev") -> None:
        self.mode = mode

    # ── Public API ────────────────────────────────────────────────────────────

    def score(self, job: "Job") -> dict[str, Any]:
        """Always return a valid dict. Failure yields a safe fallback."""
        try:
            return self._compute(job)
        except Exception as exc:
            logger.warning("ScoringAgent failed silently: %s", exc)
            return {
                "technical": {},
                "brand": {},
                "creative": {},
                "score_total": None,
                "overall": None,
                "notes": "scoring unavailable",
                "version": "v2-error",
            }

    # ── Internal ──────────────────────────────────────────────────────────────

    def _compute(self, job: "Job") -> dict[str, Any]:
        plan = job.metadata.get("creative_plan", {})
        artifacts = job.artifacts

        technical = self._score_technical(artifacts, job.job_id)
        brand     = self._score_brand(artifacts, plan, job.job_id)
        creative  = self._score_creative(plan)

        # Weighted average: technical 40%, brand 30%, creative 30%
        score_total = round(
            technical["_score"] * 0.40
            + brand["_score"]     * 0.30
            + creative["_score"]  * 0.30,
            3,
        )

        # Remove internal _score keys from the output
        t = {k: v for k, v in technical.items() if k != "_score"}
        b = {k: v for k, v in brand.items()     if k != "_score"}
        c = {k: v for k, v in creative.items()  if k != "_score"}

        return {
            "technical":   t,
            "brand":       b,
            "creative":    c,
            "score_total": score_total,
            "overall":     int(score_total * 100),   # 0-100 int, for CLI compat
            "version":     "v2",
        }

    def _score_technical(self, artifacts: dict, job_id: str) -> dict:
        final_path = artifacts.get("brand", "")
        voice_path = artifacts.get("voice_gen", "")
        video_path = artifacts.get("video_gen", "")

        final_exists = bool(final_path) and Path(final_path).exists()
        final_size   = Path(final_path).stat().st_size if final_exists else 0
        audio_present = bool(voice_path)
        video_present = bool(video_path)

        score = (
            (1.0 if final_exists  else 0.0) * 0.50
            + (1.0 if audio_present else 0.0) * 0.30
            + (1.0 if video_present else 0.0) * 0.20
        )
        return {
            "_score":          score,
            "final_exists":    final_exists,
            "final_size_bytes": final_size,
            "audio_present":   audio_present,
            "video_present":   video_present,
            "resolution_target": "720x1280",
        }

    def _score_brand(
        self, artifacts: dict, plan: dict, job_id: str
    ) -> dict:
        final_path   = artifacts.get("brand", "")
        preview_path = Path("output/final") / f"preview_{job_id}.png"

        branding_applied  = bool(final_path) and Path(final_path).exists()
        preview_generated = preview_path.exists()
        voiceover         = plan.get("voiceover", "")
        subtitles_present = bool(voiceover and voiceover.strip())

        score = (
            (1.0 if branding_applied  else 0.0) * 0.50
            + (1.0 if subtitles_present else 0.0) * 0.30
            + (1.0 if preview_generated else 0.0) * 0.20
        )
        return {
            "_score":           score,
            "branding_applied": branding_applied,
            "preview_generated": preview_generated,
            "subtitles_present": subtitles_present,
            "color_bar_applied": branding_applied,  # always done when brand step ran
        }

    def _score_creative(self, plan: dict) -> dict:
        video_prompt  = plan.get("video_prompt", "")
        image_prompt  = plan.get("image_prompt", "")
        voiceover     = plan.get("voiceover", "")
        concept       = plan.get("concept", "")

        vp_lower = video_prompt.lower()
        ip_lower = image_prompt.lower()
        vo_lower = voiceover.lower()

        sport_hits = sum(1 for kw in _SPORT_KW if kw in vp_lower or kw in ip_lower)
        volt_hits  = sum(1 for kw in _VOLT_KW  if kw in vp_lower or kw in vo_lower)

        prompt_len_score = min(len(video_prompt) / 120.0, 1.0)
        sport_score      = min(sport_hits / 3.0, 1.0)
        volt_score       = min(volt_hits  / 2.0, 1.0)
        concept_score    = 1.0 if concept.strip() else 0.0

        score = (
            prompt_len_score * 0.30
            + sport_score    * 0.25
            + volt_score     * 0.25
            + concept_score  * 0.20
        )
        return {
            "_score":              round(score, 3),
            "video_prompt_length": len(video_prompt),
            "sport_keyword_hits":  sport_hits,
            "volt_keyword_hits":   volt_hits,
            "concept_present":     bool(concept.strip()),
        }
