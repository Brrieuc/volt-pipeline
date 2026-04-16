"""
Unit tests for PipelineService and runtime policy helpers.
"""
import os
import pytest
from pathlib import Path

from api.service import (
    PipelineService,
    get_runtime_policy,
    set_runtime_policy,
    _compute_steps_view,
)
from pipeline.job import Job, JobStatus, PipelineStep


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
def tmp_db(tmp_path):
    return str(tmp_path / "test.db")


@pytest.fixture
def svc(tmp_db):
    return PipelineService(db_path=tmp_db)


# ── Runtime policy ────────────────────────────────────────────────────────────

class TestRuntimePolicy:
    def test_get_policy_defaults_to_cheap(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.delenv("ACTIVE_POLICY", raising=False)
        assert get_runtime_policy() == "cheap"

    def test_set_and_get_policy(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "config").mkdir()
        set_runtime_policy("premium")
        assert get_runtime_policy() == "premium"

    def test_set_policy_creates_runtime_yaml(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "config").mkdir()
        set_runtime_policy("custom")
        assert (tmp_path / "config" / "runtime.yaml").exists()

    def test_set_policy_updates_existing_file(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "config").mkdir()
        set_runtime_policy("cheap")
        set_runtime_policy("premium")
        assert get_runtime_policy() == "premium"

    def test_env_var_fallback(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("ACTIVE_POLICY", "premium")
        # No runtime.yaml → fall back to env
        assert get_runtime_policy() == "premium"


# ── PipelineService.launch ────────────────────────────────────────────────────

class TestLaunch:
    def test_launch_returns_job(self, svc):
        job = svc.launch("test", mode="dry-run", policy="cheap")
        assert isinstance(job, Job)
        assert job.campaign == "test"

    def test_launch_persists_job(self, svc, tmp_db):
        from storage.db import JobRepository
        job = svc.launch("persist", mode="dry-run", policy="cheap")
        repo = JobRepository(tmp_db)
        loaded = repo.get(job.job_id)
        assert loaded is not None
        assert loaded.campaign == "persist"

    def test_launch_uses_provided_policy(self, svc):
        job = svc.launch("t", mode="dry-run", policy="premium")
        assert job.policy == "premium"

    def test_launch_uses_runtime_policy_when_none_given(self, svc, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "config").mkdir()
        set_runtime_policy("custom")
        job = svc.launch("t", mode="dry-run")
        assert job.policy == "custom"


# ── PipelineService.get_status ────────────────────────────────────────────────

class TestGetStatus:
    def test_returns_none_for_unknown(self, svc):
        assert svc.get_status("no-such-id") is None

    def test_returns_dict_for_known_job(self, svc):
        job = svc.launch("t", mode="dry-run")
        status = svc.get_status(job.job_id)
        assert isinstance(status, dict)

    def test_status_has_steps_view(self, svc):
        job = svc.launch("t", mode="dry-run")
        status = svc.get_status(job.job_id)
        assert "steps" in status
        assert "creative_plan" in status["steps"]

    def test_status_matches_job_state(self, svc):
        job = svc.launch("t", mode="dry-run")
        status = svc.get_status(job.job_id)
        assert status["job_id"] == job.job_id
        assert status["campaign"] == job.campaign


# ── PipelineService.list_jobs ─────────────────────────────────────────────────

class TestListJobs:
    def test_empty_initially(self, svc):
        assert svc.list_jobs() == []

    def test_lists_created_jobs(self, svc):
        svc.launch("a", mode="dry-run")
        svc.launch("b", mode="dry-run")
        jobs = svc.list_jobs()
        assert len(jobs) == 2

    def test_limit_respected(self, svc):
        for i in range(5):
            svc.launch(f"camp-{i}", mode="dry-run")
        jobs = svc.list_jobs(limit=3)
        assert len(jobs) == 3

    def test_filter_by_campaign(self, svc):
        svc.launch("alpha", mode="dry-run")
        svc.launch("beta",  mode="dry-run")
        jobs = svc.list_jobs(campaign="alpha")
        assert all(j["campaign"] == "alpha" for j in jobs)


# ── PipelineService.run_job (dry-run) ─────────────────────────────────────────

class TestRunJob:
    def test_run_completes_dry_run(self, svc):
        job = svc.launch("run-test", mode="dry-run")
        result = svc.run_job(job)
        assert result.status == JobStatus.DONE

    def test_run_updates_db(self, svc, tmp_db):
        from storage.db import JobRepository
        job = svc.launch("db-sync", mode="dry-run")
        svc.run_job(job)
        repo = JobRepository(tmp_db)
        loaded = repo.get(job.job_id)
        assert loaded.status == JobStatus.DONE


# ── _compute_steps_view ───────────────────────────────────────────────────────

class TestStepsView:
    def test_all_pending_on_new_job(self):
        job = Job(campaign="t", mode="dry-run")
        view = _compute_steps_view(job)
        assert all(v == "pending" for v in view.values())

    def test_done_steps_marked_done(self):
        job = Job(campaign="t", mode="dry-run")
        job.complete_step(PipelineStep.CREATIVE_PLAN)
        job.complete_step(PipelineStep.IMAGE_GEN)
        view = _compute_steps_view(job)
        assert view["creative_plan"] == "done"
        assert view["image_gen"] == "done"
        assert view["video_gen"] == "pending"

    def test_all_done_after_finish(self):
        job = Job(campaign="t", mode="dry-run")
        for step in [PipelineStep.CREATIVE_PLAN, PipelineStep.IMAGE_GEN,
                     PipelineStep.VIDEO_GEN, PipelineStep.VOICE_GEN,
                     PipelineStep.ASSEMBLE, PipelineStep.BRAND, PipelineStep.SCORE]:
            job.complete_step(step)
        job.finish()
        view = _compute_steps_view(job)
        assert all(v == "done" for v in view.values())


# ── PipelineService.health ────────────────────────────────────────────────────

class TestHealth:
    def test_health_returns_dict(self, svc):
        h = svc.health()
        assert isinstance(h, dict)

    def test_health_has_required_keys(self, svc):
        h = svc.health()
        for key in ("status", "mode", "active_policy", "providers",
                    "jobs_total", "jobs_running", "uptime_s"):
            assert key in h

    def test_health_status_ok(self, svc):
        assert svc.health()["status"] == "ok"

    def test_health_uptime_positive(self, svc):
        assert svc.health()["uptime_s"] >= 0

    def test_health_providers_four_types(self, svc):
        providers = svc.health()["providers"]
        types = {p["type"] for p in providers}
        assert types == {"llm", "image", "video", "voice"}
