"""
CreativeAgent — generates creative plan, prompts and voiceover script for a campaign.
Calls the LLM provider through the registry (never directly).
"""
import json
import logging
from typing import Any

from providers.base import LLMProvider

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Tu es le directeur créatif de VOLT, une marque de pâtes haut de gamme
positionnée sur l'univers du sport et de l'énergie.
Ton job : concevoir des concepts vidéo percutants pour Reels/TikTok (format 9:16, 15-60s).

Règles créatives VOLT :
- Énergie brute, pas de bullshit, pas de stock photos fade
- Palette : jaune électrique #F5E642 sur noir #0D0D0D
- Athlètes ordinaires qui donnent tout — pas des pros poseurs
- Voix directe, française, incisive
- Toujours finir sur le product benefit + CTA

Output format : JSON strict, aucun texte en dehors du JSON."""

PLAN_PROMPT_TEMPLATE = """Génère un plan créatif complet pour la campagne : "{campaign}"

Retourne UNIQUEMENT ce JSON (pas de markdown, pas d'explication) :
{{
  "concept": "une phrase — l'idée centrale du contenu",
  "sport": "le sport mis en avant",
  "hook": "les 3 premières secondes — ce qui accroche",
  "narrative": "le fil narratif en 2-3 phrases",
  "image_prompt": "prompt anglais détaillé pour la génération d'image (style VOLT, 9:16, sport, dark)",
  "video_prompt": "prompt anglais détaillé pour la génération vidéo (mouvement, énergie, slow-mo)",
  "voiceover": "texte voix-off français, percutant, max 40 mots",
  "hashtags": ["hashtag1", "hashtag2", "hashtag3", "hashtag4", "hashtag5"]
}}"""

# All fields required in a valid creative plan.
REQUIRED_PLAN_FIELDS: dict[str, type] = {
    "concept":      str,
    "sport":        str,
    "hook":         str,
    "narrative":    str,
    "image_prompt": str,
    "video_prompt": str,
    "voiceover":    str,
    "hashtags":     list,
}


class CreativeAgent:
    def __init__(
        self,
        llm: LLMProvider,
        brand_kit: dict,
        mode: str = "dev",
    ) -> None:
        self.llm = llm
        self.brand_kit = brand_kit
        self.mode = mode

    # ── Public API ────────────────────────────────────────────────────────────

    def generate_plan(self, campaign: str) -> dict[str, Any]:
        """
        Generate a structured creative plan for the given campaign.

        Returns a validated dict with all required fields.
        Falls back to a local plan if the LLM call fails or returns invalid JSON.
        """
        prompt = PLAN_PROMPT_TEMPLATE.format(campaign=campaign)

        if self.mode == "dry-run":
            logger.info("[DRY-RUN] CreativeAgent — skipping LLM call, using local plan")
            return self._local_plan(campaign)

        result = self.llm.complete(system=SYSTEM_PROMPT, prompt=prompt, max_tokens=1024)

        if not result.success:
            logger.warning("[FALLBACK] LLM call failed: %s — using local plan", result.error)
            return self._local_plan(campaign)

        mode_tag = "[LLM-MOCK]" if result.meta.get("mode") == "mock" else "[LLM-REAL]"

        try:
            plan = json.loads(result.data)
        except json.JSONDecodeError as e:
            logger.warning(
                "[FALLBACK] %s returned invalid JSON (%s) — raw: %.200s",
                mode_tag, e, result.data,
            )
            return self._local_plan(campaign)

        errors = self._validate_plan(plan)
        if errors:
            logger.warning(
                "[FALLBACK] %s plan validation failed (%s) — using local plan",
                mode_tag, "; ".join(errors),
            )
            return self._local_plan(campaign)

        logger.info(
            "%s Creative plan generated for '%s': %s",
            mode_tag, campaign, plan.get("concept"),
        )
        return plan

    # ── Validation ────────────────────────────────────────────────────────────

    def _validate_plan(self, plan: dict) -> list[str]:
        """Return a list of validation errors. Empty list means the plan is valid."""
        errors: list[str] = []
        for field_name, expected_type in REQUIRED_PLAN_FIELDS.items():
            if field_name not in plan:
                errors.append(f"missing field '{field_name}'")
                continue
            value = plan[field_name]
            if not isinstance(value, expected_type):
                errors.append(
                    f"field '{field_name}': expected {expected_type.__name__}, "
                    f"got {type(value).__name__}"
                )
                continue
            if expected_type is str and not value.strip():
                errors.append(f"field '{field_name}': empty string")
            elif expected_type is list and len(value) == 0:
                errors.append(f"field 'hashtags': empty list")
        return errors

    # ── Fallback plan ─────────────────────────────────────────────────────────

    def _local_plan(self, campaign: str) -> dict[str, Any]:
        sport = self.brand_kit.get("creative", {}).get("sports_focus", {}).get("primary", ["running"])[0]
        return {
            "concept": f"[DRY-RUN] VOLT × {campaign} — énergie pure en action",
            "sport": sport,
            "hook": "Un athlète épuisé. Une assiette de VOLT. La seconde souffle.",
            "narrative": (
                "Le corps dit stop. La tête dit non. VOLT dit : recharge. "
                f"Campagne '{campaign}' — glucides de performance, format 9:16."
            ),
            "image_prompt": (
                f"Ultra-realistic sport photography, {sport} athlete in extreme effort, "
                "dramatic rim lighting, electric yellow #F5E642 accent, deep black background, "
                "cinematic grain, 9:16 vertical frame, no white background"
            ),
            "video_prompt": (
                f"Slow-motion {sport} athlete explosive movement, color grade deep blacks "
                "electric yellow highlights, urban stadium, handheld feel, 30fps"
            ),
            "voiceover": "T'as tout donné. Maintenant recharge. VOLT — les pâtes de l'effort.",
            "hashtags": ["#VOLT", f"#{sport.capitalize()}", "#Performance", "#Glucides", "#EatToWin"],
        }
