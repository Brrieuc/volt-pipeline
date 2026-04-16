"""
Integration test: full dry-run pipeline via CLI.
No API calls are made. Verifies end-to-end flow and final job state.
"""
import pytest
from click.testing import CliRunner
from main import main


@pytest.fixture
def tmp_db(tmp_path):
    return str(tmp_path / "test.db")


def invoke(campaign: str, tmp_db: str, extra_args: list[str] | None = None) -> object:
    runner = CliRunner()
    args = ["--mode", "dry-run", "--campaign", campaign, "--policy", "cheap"]
    args += extra_args or []
    env = {"DB_PATH": tmp_db, "MODE": "dry-run"}
    return runner.invoke(main, args, env=env, catch_exceptions=False)


# ── Basic dry-run ─────────────────────────────────────────────────────────────

def test_dry_run_exits_zero(tmp_db):
    result = invoke("unit-test-campaign", tmp_db)
    assert result.exit_code == 0, result.output


def test_dry_run_prints_done(tmp_db):
    result = invoke("unit-test-campaign", tmp_db)
    assert "done" in result.output.lower()


def test_dry_run_shows_concept(tmp_db):
    result = invoke("unit-test-campaign", tmp_db)
    assert "DRY-RUN" in result.output or "Concept" in result.output


def test_dry_run_shows_score(tmp_db):
    result = invoke("unit-test-campaign", tmp_db)
    assert "Score" in result.output or "score" in result.output or "placeholder" in result.output.lower()


# ── Job persistence ───────────────────────────────────────────────────────────

def test_dry_run_persists_job(tmp_db):
    from storage.db import JobRepository
    from pipeline.job import JobStatus

    invoke("persist-test", tmp_db)

    repo = JobRepository(tmp_db)
    jobs = repo.list(campaign="persist-test")
    assert len(jobs) == 1
    assert jobs[0].status == JobStatus.DONE


def test_dry_run_persists_artifacts(tmp_db):
    from storage.db import JobRepository

    invoke("artifact-test", tmp_db)

    repo = JobRepository(tmp_db)
    jobs = repo.list(campaign="artifact-test")
    assert len(jobs[0].artifacts) > 0


# ── Resumability ─────────────────────────────────────────────────────────────

def test_resume_from_step(tmp_db):
    invoke("resume-test", tmp_db)

    from storage.db import JobRepository
    repo = JobRepository(tmp_db)
    jobs = repo.list(campaign="resume-test")
    job_id = jobs[0].job_id

    result2 = invoke("resume-test", tmp_db, extra_args=["--job-id", job_id, "--from-step", "score"])
    assert result2.exit_code == 0
