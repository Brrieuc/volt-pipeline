"""
Orchestrator — chef d'orchestre principal du pipeline VOLT.
Coordonne agents, providers et post-prod pour un Job donné.
"""
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

import yaml

from pipeline.job import Job, PipelineStep
from providers.base import ProviderResult
from providers.registry import ProviderRegistry
from storage.db import JobRepository

logger = logging.getLogger(__name__)


class Orchestrator:
    """
    Runs the full pipeline for a given Job.
    Each step is idempotent: if the job already has an artifact for a step,
    that step is skipped (supports --from-step resumability).
    """

    def __init__(
        self,
        registry: ProviderRegistry,
        repo: JobRepository,
        brand_kit: dict,
        mode: str = "dev",
    ) -> None:
        self.registry  = registry
        self.repo      = repo
        self.brand_kit = brand_kit
        self.mode      = mode

    # ── Factory ───────────────────────────────────────────────────────────────

    @classmethod
    def from_config(
        cls,
        providers_yaml: str = "config/providers.yaml",
        brand_kit_yaml: str = "config/brand_kit.yaml",
        db_path: str | None = None,
        policy: str | None = None,
        mode: str = "dev",
    ) -> "Orchestrator":
        registry = ProviderRegistry.from_yaml(providers_yaml, policy=policy)

        with open(brand_kit_yaml) as f:
            brand_kit = yaml.safe_load(f)

        db_path = db_path or os.getenv("DB_PATH", "storage/volt.db")
        repo = JobRepository(db_path)

        return cls(registry=registry, repo=repo, brand_kit=brand_kit, mode=mode)

    # ── Main entry point ──────────────────────────────────────────────────────

    def run(self, job: Job, from_step: str | None = None) -> Job:
        if from_step:
            job.resume_from(from_step)

        job.start()
        self.repo.save(job)
        logger.info(
            "Starting pipeline for %s (mode=%s, policy=%s)", job, self.mode, self.registry.policy
        )
        self.repo.log(job.job_id, "INFO", None,
                      f"Pipeline started — mode={self.mode} policy={self.registry.policy}")

        steps = {
            PipelineStep.CREATIVE_PLAN: self._step_creative_plan,
            PipelineStep.IMAGE_GEN:     self._step_image_gen,
            PipelineStep.VIDEO_GEN:     self._step_video_gen,
            PipelineStep.VOICE_GEN:     self._step_voice_gen,
            PipelineStep.ASSEMBLE:      self._step_assemble,
            PipelineStep.BRAND:         self._step_brand,
            PipelineStep.SCORE:         self._step_score,
        }

        try:
            for step, fn in steps.items():
                if job.is_step_done(step):
                    logger.debug("Skipping completed step: %s", step.value)
                    continue

                logger.info("▶ Step: %s", step.value)
                self.repo.log(job.job_id, "INFO", step.value, f"Step started: {step.value}")

                artifact = fn(job)
                job.complete_step(step, artifact)
                self.repo.save(job)

                self.repo.log(job.job_id, "INFO", step.value, f"Step completed: {step.value}")
                logger.info("✓ Step done: %s", step.value)

            job.finish()
            self._write_manifest(job)
            self.repo.save(job)
            self.repo.log(job.job_id, "INFO", None,
                          f"Pipeline completed — cost=${job.cost_actual_usd:.4f}")
            logger.info("Pipeline completed: %s", job)

        except Exception as exc:
            job.fail(str(exc))
            self.repo.save(job)
            self.repo.log(job.job_id, "ERROR", job.current_step.value,
                          f"Pipeline failed: {exc}")
            logger.error("Pipeline failed at step %s: %s", job.current_step.value, exc)
            raise

        return job

    # ── Steps ─────────────────────────────────────────────────────────────────

    def _step_creative_plan(self, job: Job) -> None:
        from pipeline.agents.creative_agent import CreativeAgent

        agent = CreativeAgent(llm=self.registry.get("llm"), brand_kit=self.brand_kit, mode=self.mode)
        prompt_text = f'Génère un plan créatif complet pour la campagne : "{job.campaign}"'

        plan = agent.generate_plan(campaign=job.campaign)
        job.metadata["creative_plan"] = plan

        self.repo.record_prompt(
            job_id=job.job_id,
            step=PipelineStep.CREATIVE_PLAN.value,
            provider=self.registry.get("llm").provider_name,
            prompt=prompt_text,
            system="Tu es le directeur créatif de VOLT…",
            response=str(plan.get("concept", "")),
        )
        self.repo.log(job.job_id, "INFO", PipelineStep.CREATIVE_PLAN.value,
                      f"Plan: {plan.get('concept', '—')}")
        return None

    def _step_image_gen(self, job: Job) -> str:
        from providers.base import ImageRequest

        provider = self.registry.get("image")
        plan = job.metadata.get("creative_plan", {})
        prompt = plan.get("image_prompt", f"VOLT sport energy — {job.campaign}")
        output_path = f"output/frames/{job.job_id}_frame.png"

        req = ImageRequest(prompt=prompt, output_path=output_path)
        result: ProviderResult = (
            provider.dry_run(req) if self.mode == "dry-run" else provider.generate(req)
        )

        if not result.success:
            raise RuntimeError(f"Image generation failed: {result.error}")

        self._record_cost(job, PipelineStep.IMAGE_GEN.value, provider.provider_name, result)
        self.repo.record_output(job.job_id, PipelineStep.IMAGE_GEN.value, result.data, "image")
        self.repo.record_prompt(
            job_id=job.job_id,
            step=PipelineStep.IMAGE_GEN.value,
            provider=provider.provider_name,
            prompt=prompt,
        )
        return result.data

    def _step_video_gen(self, job: Job) -> str:
        from providers.base import VideoRequest

        self._require_artifact(job, PipelineStep.IMAGE_GEN)

        provider = self.registry.get("video")
        plan = job.metadata.get("creative_plan", {})
        prompt = plan.get("video_prompt", f"VOLT sport energy — {job.campaign}")
        image_path = job.artifacts.get(PipelineStep.IMAGE_GEN.value, "")
        output_path = f"output/clips/{job.job_id}_clip.mp4"

        req = VideoRequest(prompt=prompt, image_path=image_path, output_path=output_path)
        result: ProviderResult = (
            provider.dry_run(req) if self.mode == "dry-run" else provider.generate(req)
        )

        if not result.success:
            raise RuntimeError(f"Video generation failed: {result.error}")

        self._record_cost(job, PipelineStep.VIDEO_GEN.value, provider.provider_name, result)
        self.repo.record_output(job.job_id, PipelineStep.VIDEO_GEN.value, result.data, "video")
        self.repo.record_prompt(
            job_id=job.job_id,
            step=PipelineStep.VIDEO_GEN.value,
            provider=provider.provider_name,
            prompt=prompt,
        )
        return result.data

    def _step_voice_gen(self, job: Job) -> str:
        from providers.base import VoiceRequest

        provider = self.registry.get("voice")
        plan = job.metadata.get("creative_plan", {})
        voiceover_text = plan.get("voiceover", self.brand_kit["messaging"]["cta_default"])
        output_path = f"output/audio/{job.job_id}_voice.mp3"
        voice_id = os.getenv("ELEVENLABS_VOICE_ID", "")

        req = VoiceRequest(text=voiceover_text, voice_id=voice_id, output_path=output_path)
        result: ProviderResult = (
            provider.dry_run(req) if self.mode == "dry-run" else provider.synthesize(req)
        )

        if not result.success:
            raise RuntimeError(f"Voice synthesis failed: {result.error}")

        self._record_cost(job, PipelineStep.VOICE_GEN.value, provider.provider_name, result)
        self.repo.record_output(job.job_id, PipelineStep.VOICE_GEN.value, result.data, "audio")
        self.repo.record_prompt(
            job_id=job.job_id,
            step=PipelineStep.VOICE_GEN.value,
            provider=provider.provider_name,
            prompt=voiceover_text,
        )
        return result.data

    def _step_assemble(self, job: Job) -> str:
        from postprod.assembler import Assembler

        self._require_artifact(job, PipelineStep.VIDEO_GEN)
        self._require_artifact(job, PipelineStep.VOICE_GEN)

        assembler = Assembler(mode=self.mode)
        output_path = f"output/clips/{job.job_id}_assembled.mp4"
        result_path = assembler.assemble(
            video_path=job.artifacts.get(PipelineStep.VIDEO_GEN.value, ""),
            voice_path=job.artifacts.get(PipelineStep.VOICE_GEN.value, ""),
            output_path=output_path,
            job_metadata=job.metadata,
        )
        self.repo.record_output(job.job_id, PipelineStep.ASSEMBLE.value, result_path, "video")
        return result_path

    def _step_brand(self, job: Job) -> str:
        from postprod.branding import BrandingProcessor

        self._require_artifact(job, PipelineStep.ASSEMBLE)

        processor = BrandingProcessor(brand_kit=self.brand_kit, mode=self.mode)
        output_path = f"output/final/{job.job_id}_final.mp4"

        # Pass full job metadata so branding can extract voiceover/campaign info
        meta = {**job.metadata, "job_id": job.job_id, "campaign": job.campaign}

        result_path = processor.apply(
            video_path=job.artifacts.get(PipelineStep.ASSEMBLE.value, ""),
            output_path=output_path,
            job_metadata=meta,
        )

        # Also register the preview PNG as an output if it was generated
        preview_path = Path("output/final") / f"preview_{job.job_id}.png"
        if preview_path.exists():
            self.repo.record_output(
                job.job_id, PipelineStep.BRAND.value, str(preview_path), "preview"
            )

        self.repo.record_output(job.job_id, PipelineStep.BRAND.value, result_path, "final")
        return result_path

    def _step_score(self, job: Job) -> None:
        from pipeline.agents.scoring_agent import ScoringAgent

        agent = ScoringAgent(mode=self.mode)
        score = agent.score(job)
        job.metadata["score"] = score
        self.repo.log(job.job_id, "INFO", PipelineStep.SCORE.value,
                      f"Score: {score.get('score_total', 'n/a')} "
                      f"(overall={score.get('overall', 'n/a')})")
        return None

    # ── Manifest export (4E) ──────────────────────────────────────────────────

    def _write_manifest(self, job: Job) -> None:
        """Write output/final/manifest_{job_id}.json and record it as an artifact."""
        manifest_path = Path("output/final") / f"manifest_{job.job_id}.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)

        manifest = {
            "job_id":          job.job_id,
            "campaign":        job.campaign,
            "mode":            job.mode,
            "policy":          job.policy,
            "status":          job.status.value,
            "created_at":      job.created_at.isoformat(),
            "completed_at":    datetime.now(timezone.utc).isoformat(),
            "artifacts":       job.artifacts,
            "creative_plan":   job.metadata.get("creative_plan", {}),
            "score":           job.metadata.get("score", {}),
            "cost_actual_usd": job.cost_actual_usd,
            "cost_by_provider": job.cost_by_provider,
        }

        manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False))
        job.artifacts["manifest"] = str(manifest_path)
        self.repo.record_output(job.job_id, "manifest", str(manifest_path), "manifest")
        logger.info("Manifest → %s", manifest_path)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _require_artifact(self, job: Job, step: PipelineStep) -> str:
        """
        Raise RuntimeError with an actionable message if a required upstream
        artifact is missing from the job. Prevents silent failures on resume.
        """
        artifact = job.artifacts.get(step.value)
        if not artifact:
            raise RuntimeError(
                f"Required artifact '{step.value}' not found in job {job.job_id[:8]}. "
                f"Re-run the pipeline from step '{step.value}' or from the beginning."
            )
        return artifact

    def _record_cost(
        self, job: Job, step: str, provider_name: str, result: ProviderResult
    ) -> None:
        """Record cost to both the Job object and the cost_logs table."""
        cost = result.meta.get("cost_usd", 0.0) or 0.0
        if cost > 0:
            job.record_cost(provider_name, cost)
            self.repo.record_cost(
                job_id=job.job_id,
                step=step,
                provider=provider_name,
                amount_usd=cost,
                meta={
                    "mode":       result.meta.get("mode"),
                    "model":      result.meta.get("model"),
                    "tokens_in":  result.meta.get("tokens_in"),
                    "tokens_out": result.meta.get("tokens_out"),
                },
            )
