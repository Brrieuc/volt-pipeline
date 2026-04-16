"""
Targeted tests for Orchestrator — persistence, cost recording, artifact checks, resume.
"""
import os
import pytest

from pipeline.job import Job, PipelineStep, JobStatus
from pipeline.orchestrator import Orchestrator
from storage.db import JobRepository


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def tmp_db(tmp_path):
    return str(tmp_path / "test.db")


@pytest.fixture
def dry_run_orchestrator(tmp_db):
    return Orchestrator.from_config(
        providers_yaml="config/providers.yaml",
        brand_kit_yaml="config/brand_kit.yaml",
        db_path=tmp_db,
        policy="cheap",
        mode="dry-run",
    )


@pytest.fixture
def dry_run_job():
    return Job(campaign="orch-test", mode="dry-run", policy="cheap")


# ── Full dry-run pipeline ─────────────────────────────────────────────────────

def test_full_dry_run_completes(dry_run_orchestrator, dry_run_job, tmp_db):
    repo = JobRepository(tmp_db)
    repo.save(dry_run_job)
    job = dry_run_orchestrator.run(dry_run_job)
    assert job.status == JobStatus.DONE


def test_full_dry_run_all_artifacts_present(dry_run_orchestrator, dry_run_job, tmp_db):
    repo = JobRepository(tmp_db)
    repo.save(dry_run_job)
    job = dry_run_orchestrator.run(dry_run_job)
    for step in (
        PipelineStep.IMAGE_GEN,
        PipelineStep.VIDEO_GEN,
        PipelineStep.VOICE_GEN,
        PipelineStep.ASSEMBLE,
        PipelineStep.BRAND,
    ):
        assert step.value in job.artifacts, f"Missing artifact for {step.value}"


# ── DB persistence ────────────────────────────────────────────────────────────

def test_dry_run_records_prompts(dry_run_orchestrator, dry_run_job, tmp_db):
    repo = JobRepository(tmp_db)
    repo.save(dry_run_job)
    dry_run_orchestrator.run(dry_run_job)

    rows = repo.conn.execute(
        "SELECT * FROM prompts WHERE job_id = ?", (dry_run_job.job_id,)
    ).fetchall()
    assert len(rows) >= 1  # at least the creative_plan prompt


def test_dry_run_records_outputs(dry_run_orchestrator, dry_run_job, tmp_db):
    repo = JobRepository(tmp_db)
    repo.save(dry_run_job)
    dry_run_orchestrator.run(dry_run_job)

    rows = repo.conn.execute(
        "SELECT * FROM outputs WHERE job_id = ?", (dry_run_job.job_id,)
    ).fetchall()
    assert len(rows) >= 3  # image, video, voice at minimum


def test_dry_run_records_logs(dry_run_orchestrator, dry_run_job, tmp_db):
    repo = JobRepository(tmp_db)
    repo.save(dry_run_job)
    dry_run_orchestrator.run(dry_run_job)

    rows = repo.conn.execute(
        "SELECT * FROM logs WHERE job_id = ?", (dry_run_job.job_id,)
    ).fetchall()
    assert len(rows) >= 2  # at least pipeline start + completed


def test_dry_run_persists_creative_plan(dry_run_orchestrator, dry_run_job, tmp_db):
    repo = JobRepository(tmp_db)
    repo.save(dry_run_job)
    dry_run_orchestrator.run(dry_run_job)

    loaded = repo.get(dry_run_job.job_id)
    assert "creative_plan" in loaded.metadata
    plan = loaded.metadata["creative_plan"]
    assert "concept" in plan
    assert "voiceover" in plan


# ── Artifact dependency checks (--from-step resumability) ────────────────────

def test_require_artifact_raises_if_missing(dry_run_orchestrator, dry_run_job):
    """_require_artifact must raise RuntimeError with actionable message."""
    with pytest.raises(RuntimeError, match="image_gen"):
        dry_run_orchestrator._require_artifact(dry_run_job, PipelineStep.IMAGE_GEN)


def test_require_artifact_passes_when_present(dry_run_orchestrator, dry_run_job):
    dry_run_job.artifacts[PipelineStep.IMAGE_GEN.value] = "output/frames/test.png"
    path = dry_run_orchestrator._require_artifact(dry_run_job, PipelineStep.IMAGE_GEN)
    assert path == "output/frames/test.png"


def test_resume_from_score_skips_earlier_steps(dry_run_orchestrator, tmp_db):
    """Resuming from 'score' on a completed job should succeed immediately."""
    repo = JobRepository(tmp_db)
    job = Job(campaign="resume-orch-test", mode="dry-run", policy="cheap")
    repo.save(job)

    # Run the full pipeline first
    dry_run_orchestrator.run(job)
    assert job.status == JobStatus.DONE

    # Resume from score — should be a no-op (step already done) and succeed
    job2 = repo.get(job.job_id)
    result = dry_run_orchestrator.run(job2, from_step="score")
    assert result.status == JobStatus.DONE


def test_resume_raises_on_missing_upstream_artifact(dry_run_orchestrator, tmp_db):
    """
    Resuming video_gen without image_gen artifact should raise RuntimeError,
    not silently produce a broken video.
    """
    repo = JobRepository(tmp_db)
    job = Job(campaign="resume-missing-test", mode="dry-run", policy="cheap")
    # Manually set current_step to video_gen but no image_gen artifact
    job.resume_from("video_gen")
    # Inject creative_plan so video_gen doesn't fail on missing metadata
    job.metadata["creative_plan"] = {
        "concept": "test", "sport": "running", "hook": "h", "narrative": "n",
        "image_prompt": "ip", "video_prompt": "vp",
        "voiceover": "vo", "hashtags": ["#X"],
    }
    repo.save(job)

    with pytest.raises(RuntimeError, match="image_gen"):
        dry_run_orchestrator._step_video_gen(job)
