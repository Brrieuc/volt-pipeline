"""Tests for the Job model."""
import pytest
from pipeline.job import Job, JobStatus, PipelineStep


def make_job(**kwargs) -> Job:
    return Job(campaign="test-campaign", mode="dry-run", **kwargs)


# ── Status transitions ────────────────────────────────────────────────────────

def test_initial_state():
    job = make_job()
    assert job.status == JobStatus.PENDING
    assert job.current_step == PipelineStep.INIT
    assert job.cost_actual_usd == 0.0
    assert job.cost_by_provider == {}
    assert job.budget_usd is None


def test_start():
    job = make_job()
    job.start()
    assert job.status == JobStatus.RUNNING


def test_finish():
    job = make_job()
    job.start()
    job.finish()
    assert job.status == JobStatus.DONE
    assert job.current_step == PipelineStep.DONE


def test_fail():
    job = make_job()
    job.start()
    job.fail("something broke")
    assert job.status == JobStatus.FAILED
    assert job.error == "something broke"


# ── Step progression ──────────────────────────────────────────────────────────

def test_complete_step_advances():
    job = make_job()
    job.start()
    job.complete_step(PipelineStep.CREATIVE_PLAN)
    assert job.current_step == PipelineStep.IMAGE_GEN


def test_complete_step_records_artifact():
    job = make_job()
    job.start()
    job.complete_step(PipelineStep.IMAGE_GEN, artifact_path="output/frames/test.png")
    assert job.artifacts["image_gen"] == "output/frames/test.png"


def test_is_step_done():
    job = make_job()
    job.start()
    job.complete_step(PipelineStep.CREATIVE_PLAN)
    assert job.is_step_done(PipelineStep.CREATIVE_PLAN)
    assert not job.is_step_done(PipelineStep.IMAGE_GEN)


# ── Resumability ──────────────────────────────────────────────────────────────

def test_resume_from_valid_step():
    job = make_job()
    job.fail("network error")
    job.resume_from("video_gen")
    assert job.current_step == PipelineStep.VIDEO_GEN
    assert job.status == JobStatus.RUNNING


def test_resume_from_invalid_step():
    job = make_job()
    with pytest.raises(ValueError, match="Unknown step"):
        job.resume_from("nonexistent_step")


# ── Cost tracking ─────────────────────────────────────────────────────────────

def test_record_cost_accumulates():
    job = make_job()
    job.record_cost("flux", 0.05)
    job.record_cost("flux", 0.03)
    job.record_cost("runway", 0.50)
    assert abs(job.cost_actual_usd - 0.58) < 1e-9
    assert abs(job.cost_by_provider["flux"] - 0.08) < 1e-9
    assert job.cost_by_provider["runway"] == 0.50


def test_budget_field():
    job = make_job(budget_usd=2.00)
    assert job.budget_usd == 2.00


# ── Serialization ─────────────────────────────────────────────────────────────

def test_roundtrip_serialization():
    job = make_job(budget_usd=1.50)
    job.start()
    job.record_cost("kling", 0.20)
    job.complete_step(PipelineStep.CREATIVE_PLAN, None)

    restored = Job.from_dict(job.to_dict())
    assert restored.job_id == job.job_id
    assert restored.status == job.status
    assert restored.current_step == job.current_step
    assert restored.cost_actual_usd == job.cost_actual_usd
    assert restored.cost_by_provider == job.cost_by_provider
    assert restored.budget_usd == job.budget_usd
