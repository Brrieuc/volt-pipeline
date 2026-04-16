"""
Job model — represents one video generation campaign.
Persists its state step-by-step in SQLite so the pipeline is resumable.
"""
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


# ─── States ───────────────────────────────────────────────────────────────────

class JobStatus(str, Enum):
    PENDING   = "pending"
    RUNNING   = "running"
    DONE      = "done"
    FAILED    = "failed"
    CANCELLED = "cancelled"


class PipelineStep(str, Enum):
    """Ordered pipeline steps — used for --from-step resumability."""
    INIT          = "init"
    CREATIVE_PLAN = "creative_plan"
    IMAGE_GEN     = "image_gen"
    VIDEO_GEN     = "video_gen"
    VOICE_GEN     = "voice_gen"
    ASSEMBLE      = "assemble"
    BRAND         = "brand"
    SCORE         = "score"
    DONE          = "done"

    @classmethod
    def ordered(cls) -> list["PipelineStep"]:
        return [
            cls.INIT,
            cls.CREATIVE_PLAN,
            cls.IMAGE_GEN,
            cls.VIDEO_GEN,
            cls.VOICE_GEN,
            cls.ASSEMBLE,
            cls.BRAND,
            cls.SCORE,
            cls.DONE,
        ]

    def index(self) -> int:
        return self.ordered().index(self)

    def next(self) -> "PipelineStep | None":
        steps = self.ordered()
        idx = steps.index(self)
        return steps[idx + 1] if idx + 1 < len(steps) else None


# ─── Job ──────────────────────────────────────────────────────────────────────

@dataclass
class Job:
    campaign: str
    mode: str                                         # dev | prod | dry-run
    policy: str = "cheap"
    job_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    status: JobStatus = JobStatus.PENDING
    current_step: PipelineStep = PipelineStep.INIT
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    artifacts: dict[str, str] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    # ── Budget & cost tracking (populated progressively by providers) ──────────
    budget_usd: float | None = None
    cost_actual_usd: float = 0.0
    cost_by_provider: dict[str, float] = field(default_factory=dict)

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def start(self) -> None:
        self.status = JobStatus.RUNNING
        self._touch()

    def advance_to(self, step: PipelineStep) -> None:
        self.current_step = step
        self._touch()

    def complete_step(self, step: PipelineStep, artifact_path: str | None = None) -> None:
        if artifact_path:
            self.artifacts[step.value] = artifact_path
        nxt = step.next()
        if nxt:
            self.current_step = nxt
        self._touch()

    def finish(self) -> None:
        self.status = JobStatus.DONE
        self.current_step = PipelineStep.DONE
        self._touch()

    def fail(self, error: str) -> None:
        self.status = JobStatus.FAILED
        self.error = error
        self._touch()

    def cancel(self) -> None:
        self.status = JobStatus.CANCELLED
        self._touch()

    # ── Resumability ──────────────────────────────────────────────────────────

    def resume_from(self, step_name: str) -> None:
        try:
            self.current_step = PipelineStep(step_name)
            self.status = JobStatus.RUNNING
            self._touch()
        except ValueError as e:
            valid = [s.value for s in PipelineStep]
            raise ValueError(
                f"Unknown step '{step_name}'. Valid steps: {valid}"
            ) from e

    def is_step_done(self, step: PipelineStep) -> bool:
        return step.index() < self.current_step.index()

    # ── Cost tracking ─────────────────────────────────────────────────────────

    def record_cost(self, provider_name: str, amount_usd: float) -> None:
        self.cost_actual_usd += amount_usd
        self.cost_by_provider[provider_name] = (
            self.cost_by_provider.get(provider_name, 0.0) + amount_usd
        )
        self._touch()

    # ── Serialization ─────────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        return {
            "job_id": self.job_id,
            "campaign": self.campaign,
            "mode": self.mode,
            "policy": self.policy,
            "status": self.status.value,
            "current_step": self.current_step.value,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "artifacts": self.artifacts,
            "metadata": self.metadata,
            "error": self.error,
            "budget_usd": self.budget_usd,
            "cost_actual_usd": self.cost_actual_usd,
            "cost_by_provider": self.cost_by_provider,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Job":
        return cls(
            job_id=data["job_id"],
            campaign=data["campaign"],
            mode=data["mode"],
            policy=data.get("policy", "cheap"),
            status=JobStatus(data["status"]),
            current_step=PipelineStep(data["current_step"]),
            created_at=datetime.fromisoformat(data["created_at"]),
            updated_at=datetime.fromisoformat(data["updated_at"]),
            artifacts=data.get("artifacts", {}),
            metadata=data.get("metadata", {}),
            error=data.get("error"),
            budget_usd=data.get("budget_usd"),
            cost_actual_usd=data.get("cost_actual_usd", 0.0),
            cost_by_provider=data.get("cost_by_provider", {}),
        )

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2)

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _touch(self) -> None:
        self.updated_at = datetime.now(timezone.utc)

    def __repr__(self) -> str:
        return (
            f"Job(id={self.job_id[:8]}…, campaign={self.campaign!r}, "
            f"status={self.status.value}, step={self.current_step.value})"
        )
