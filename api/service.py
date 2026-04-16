"""
PipelineService — shared logic layer consumed by both the API and the CLI.

Neither api/server.py nor main.py contains business logic.
Both surfaces call this service and handle I/O (HTTP / rich console) themselves.
"""
import logging
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from pipeline.job import Job, JobStatus, PipelineStep
from pipeline.orchestrator import Orchestrator
from storage.db import JobRepository

logger = logging.getLogger(__name__)

_RUNTIME_YAML = Path("config/runtime.yaml")
_PROVIDERS_YAML = "config/providers.yaml"
_BRAND_KIT_YAML = "config/brand_kit.yaml"

# Process start time — used by health endpoint
_PROCESS_START = time.monotonic()


# ── Runtime policy helpers ────────────────────────────────────────────────────

def get_runtime_policy() -> str:
    """Read active policy from runtime.yaml → env → default."""
    if _RUNTIME_YAML.exists():
        try:
            cfg = yaml.safe_load(_RUNTIME_YAML.read_text()) or {}
            return cfg.get("active_policy") or _env_policy()
        except Exception:
            pass
    return _env_policy()


def set_runtime_policy(policy: str) -> None:
    """Persist active policy to config/runtime.yaml."""
    _RUNTIME_YAML.parent.mkdir(parents=True, exist_ok=True)
    cfg = {}
    if _RUNTIME_YAML.exists():
        try:
            cfg = yaml.safe_load(_RUNTIME_YAML.read_text()) or {}
        except Exception:
            pass
    cfg["active_policy"] = policy
    cfg["updated_at"] = datetime.now(timezone.utc).isoformat()
    _RUNTIME_YAML.write_text(yaml.dump(cfg, allow_unicode=True))
    logger.info("Runtime policy set to '%s'", policy)


def _env_policy() -> str:
    return os.getenv("ACTIVE_POLICY", "cheap")


# ── PipelineService ───────────────────────────────────────────────────────────

class PipelineService:
    """
    Exposes all pipeline operations as plain Python methods.
    No HTTP, no console — pure logic.

    Usage:
        svc = PipelineService()
        job = svc.launch("Football Saison", mode="dry-run", policy="cheap")
        svc.run_job(job)                   # blocking — for CLI
        # OR: thread/background task for API
    """

    def __init__(
        self,
        db_path: str | None = None,
        providers_yaml: str = _PROVIDERS_YAML,
        brand_kit_yaml: str = _BRAND_KIT_YAML,
    ) -> None:
        self.db_path = db_path or os.getenv("DB_PATH", "storage/volt.db")
        self.providers_yaml = providers_yaml
        self.brand_kit_yaml = brand_kit_yaml
        self.repo = JobRepository(self.db_path)

    # ── Job lifecycle ─────────────────────────────────────────────────────────

    def launch(
        self,
        campaign: str,
        mode: str,
        policy: str | None = None,
        budget_usd: float | None = None,
    ) -> Job:
        """
        Create a new Job, persist it, and return it.
        The caller decides whether to run it synchronously or in a background task.
        """
        policy = policy or get_runtime_policy()
        job = Job(campaign=campaign, mode=mode, policy=policy, budget_usd=budget_usd)
        self.repo.save(job)
        logger.info("Job created: %s (campaign=%r mode=%s policy=%s)", job.job_id[:8], campaign, mode, policy)
        return job

    def run_job(self, job: Job, from_step: str | None = None) -> Job:
        """Execute the pipeline synchronously. Raises on failure."""
        orch = self._make_orchestrator(job.mode, job.policy)
        return orch.run(job, from_step=from_step)

    def retry(
        self,
        job_id: str,
        from_step: str | None = None,
    ) -> Job:
        """
        Load a job from DB and re-run it from the given step (or from where it failed).
        Raises ValueError if job not found or currently running.
        """
        job = self.repo.get(job_id)
        if job is None:
            raise ValueError(f"Job '{job_id}' not found")
        if job.status == JobStatus.RUNNING:
            raise ValueError(f"Job '{job_id}' is already running")

        # Default: retry from the step that failed
        step = from_step or job.current_step.value
        orch = self._make_orchestrator(job.mode, job.policy)
        return orch.run(job, from_step=step)

    # ── Queries ───────────────────────────────────────────────────────────────

    def get_status(self, job_id: str) -> dict | None:
        """Return a structured status dict for a job, or None if not found."""
        job = self.repo.get(job_id)
        if job is None:
            return None
        return self._job_to_status(job)

    def list_jobs(
        self,
        campaign: str | None = None,
        status: str | None = None,
        limit: int | None = None,
    ) -> list[dict]:
        jobs = self.repo.list(campaign=campaign, status=status)
        if limit:
            jobs = jobs[:limit]
        return [self._job_to_status(j) for j in jobs]

    # ── Health ────────────────────────────────────────────────────────────────

    def health(self) -> dict[str, Any]:
        """Return a comprehensive health snapshot."""
        active_policy = get_runtime_policy()
        mode = os.getenv("MODE", "dev")

        # Provider status — check API keys without instantiating providers
        providers = self._provider_status(active_policy)

        # Job counts
        all_jobs     = self.repo.list()
        running_jobs = [j for j in all_jobs if j.status == JobStatus.RUNNING]

        return {
            "status":          "ok",
            "mode":            mode,
            "active_policy":   active_policy,
            "providers":       providers,
            "jobs_total":      len(all_jobs),
            "jobs_running":    len(running_jobs),
            "uptime_s":        round(time.monotonic() - _PROCESS_START, 1),
            "timestamp":       datetime.now(timezone.utc).isoformat(),
        }

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _make_orchestrator(self, mode: str, policy: str) -> Orchestrator:
        return Orchestrator.from_config(
            providers_yaml=self.providers_yaml,
            brand_kit_yaml=self.brand_kit_yaml,
            db_path=self.db_path,
            policy=policy,
            mode=mode,
        )

    def _job_to_status(self, job: Job) -> dict:
        score = job.metadata.get("score", {})
        final = (
            job.artifacts.get("brand")
            or job.artifacts.get("assemble")
            or None
        )
        return {
            "job_id":           job.job_id,
            "campaign":         job.campaign,
            "mode":             job.mode,
            "policy":           job.policy,
            "status":           job.status.value,
            "current_step":     job.current_step.value,
            "steps":            _compute_steps_view(job),
            "score":            {
                "score_total": score.get("score_total"),
                "overall":     score.get("overall"),
            } if score else None,
            "output_path":      final,
            "manifest_path":    job.artifacts.get("manifest"),
            "cost_actual_usd":  job.cost_actual_usd,
            "error":            job.error,
            "created_at":       job.created_at.isoformat(),
            "updated_at":       job.updated_at.isoformat(),
        }

    def _provider_status(self, policy: str) -> list[dict]:
        """Return provider names + mock/real status without instantiating them."""
        from providers._mock import is_mock_mode

        try:
            with open(self.providers_yaml) as f:
                cfg = yaml.safe_load(f)
        except Exception:
            return []

        policy_cfg = cfg.get("policies", {}).get(policy, {})
        key_map = {
            "llm":   "ANTHROPIC_API_KEY",
            "image": _image_key(policy_cfg.get("image", "")),
            "video": _video_key(policy_cfg.get("video", "")),
            "voice": "ELEVENLABS_API_KEY",
        }
        result = []
        for ptype in ("llm", "image", "video", "voice"):
            name = policy_cfg.get(ptype, "—")
            env_key = key_map.get(ptype, "")
            api_key = os.getenv(env_key) if env_key else None
            result.append({
                "type":     ptype,
                "provider": name,
                "mode":     "mock" if is_mock_mode(api_key) else "real",
            })
        return result


# ── Shared utilities ──────────────────────────────────────────────────────────

def _compute_steps_view(job: Job) -> dict:
    pipeline_steps = [
        PipelineStep.CREATIVE_PLAN,
        PipelineStep.IMAGE_GEN,
        PipelineStep.VIDEO_GEN,
        PipelineStep.VOICE_GEN,
        PipelineStep.ASSEMBLE,
        PipelineStep.BRAND,
        PipelineStep.SCORE,
    ]
    result = {}
    for step in pipeline_steps:
        if job.is_step_done(step):
            result[step.value] = "done"
        elif step.value == job.current_step.value and job.status == JobStatus.RUNNING:
            result[step.value] = "running"
        else:
            result[step.value] = "pending"
    return result


def _image_key(name: str) -> str:
    return {"flux": "FLUX_API_KEY", "gpt_image": "OPENAI_API_KEY",
            "ideogram": "IDEOGRAM_API_KEY", "stability": "STABILITY_API_KEY"}.get(name, "")


def _video_key(name: str) -> str:
    return {"runway": "RUNWAY_API_KEY", "kling": "KLING_API_KEY"}.get(name, "")


# ── Module-level singleton (for API use) ──────────────────────────────────────

_service: PipelineService | None = None


def get_service() -> PipelineService:
    """Return the shared singleton PipelineService (lazy init)."""
    global _service
    if _service is None:
        _service = PipelineService()
    return _service
