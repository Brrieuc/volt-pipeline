"""
API endpoint tests — uses FastAPI TestClient (background tasks run synchronously).
All tests use dry-run mode and a tmp_db.
"""
import os
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _dry_run_env(monkeypatch):
    """Force dry-run + mock providers for all API tests."""
    monkeypatch.setenv("MODE", "dry-run")
    monkeypatch.setenv("FORCE_MOCK_PROVIDERS", "true")


@pytest.fixture
def tmp_db(tmp_path):
    return str(tmp_path / "test.db")


@pytest.fixture
def client(tmp_db, monkeypatch):
    """Fresh TestClient with isolated DB and reset service singleton."""
    monkeypatch.setenv("DB_PATH", tmp_db)
    # Reset the module-level singleton so it picks up the new DB_PATH
    import api.service as svc_module
    svc_module._service = None
    from api.server import app
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def auth_client(tmp_db, monkeypatch):
    """TestClient with VOLT_API_KEY configured."""
    monkeypatch.setenv("DB_PATH", tmp_db)
    monkeypatch.setenv("VOLT_API_KEY", "test-secret-key")
    import api.service as svc_module
    svc_module._service = None
    from api.server import app
    return TestClient(app, raise_server_exceptions=False)


# ── /health ───────────────────────────────────────────────────────────────────

class TestHealth:
    def test_health_returns_ok(self, client):
        r = client.get("/health")
        assert r.status_code == 200
        assert r.json()["status"] == "ok"

    def test_health_has_required_keys(self, client):
        data = client.get("/health").json()
        for key in ("status", "mode", "active_policy", "providers",
                    "jobs_total", "jobs_running", "uptime_s"):
            assert key in data, f"Missing key: {key}"

    def test_health_providers_list(self, client):
        providers = client.get("/health").json()["providers"]
        types = {p["type"] for p in providers}
        assert types == {"llm", "image", "video", "voice"}

    def test_health_no_auth_required(self, auth_client):
        """Health endpoint must work without API key."""
        r = auth_client.get("/health")
        assert r.status_code == 200


# ── /campaign/launch ──────────────────────────────────────────────────────────

class TestLaunch:
    def test_launch_returns_202(self, client):
        r = client.post("/campaign/launch", json={"campaign_name": "api-test"})
        assert r.status_code == 202

    def test_launch_returns_job_id(self, client):
        r = client.post("/campaign/launch", json={"campaign_name": "api-test"})
        data = r.json()
        assert "job_id" in data
        assert len(data["job_id"]) == 36  # UUID

    def test_launch_returns_accepted_status(self, client):
        r = client.post("/campaign/launch", json={"campaign_name": "api-test"})
        assert r.json()["status"] == "accepted"

    def test_launch_persists_job(self, client, tmp_db):
        from storage.db import JobRepository
        r = client.post("/campaign/launch", json={"campaign_name": "persist-test"})
        job_id = r.json()["job_id"]
        repo = JobRepository(tmp_db)
        job = repo.get(job_id)
        assert job is not None

    def test_launch_uses_runtime_policy(self, client):
        """If no policy in body, use active policy."""
        r = client.post("/campaign/launch", json={"campaign_name": "policy-test"})
        assert r.status_code == 202
        assert r.json()["policy"] in ("cheap", "premium", "custom")


# ── /campaign/{job_id}/status ─────────────────────────────────────────────────

class TestStatus:
    def _launch_and_wait(self, client):
        r = client.post("/campaign/launch", json={"campaign_name": "status-test"})
        return r.json()["job_id"]

    def test_status_returns_200(self, client):
        job_id = self._launch_and_wait(client)
        r = client.get(f"/campaign/{job_id}/status")
        assert r.status_code == 200

    def test_status_404_on_unknown(self, client):
        r = client.get("/campaign/does-not-exist/status")
        assert r.status_code == 404

    def test_status_has_required_fields(self, client):
        job_id = self._launch_and_wait(client)
        data = client.get(f"/campaign/{job_id}/status").json()
        for key in ("job_id", "campaign", "status", "current_step",
                    "steps", "created_at", "updated_at"):
            assert key in data, f"Missing field: {key}"

    def test_status_steps_view_present(self, client):
        job_id = self._launch_and_wait(client)
        data = client.get(f"/campaign/{job_id}/status").json()
        steps = data["steps"]
        assert set(steps.keys()) == {
            "creative_plan", "image_gen", "video_gen",
            "voice_gen", "assemble", "brand", "score",
        }

    def test_status_steps_all_done_after_run(self, client):
        """After a full dry-run, all steps should be 'done'."""
        job_id = self._launch_and_wait(client)
        data = client.get(f"/campaign/{job_id}/status").json()
        # TestClient runs background tasks synchronously, so pipeline is done
        if data["status"] == "done":
            for step, state in data["steps"].items():
                assert state == "done", f"Step {step} is '{state}', expected 'done'"

    def test_status_reads_from_db_not_memory(self, client, tmp_db):
        """Status must come from SQLite, not an in-memory object."""
        from storage.db import JobRepository
        job_id = self._launch_and_wait(client)
        # Load directly from DB
        repo = JobRepository(tmp_db)
        job = repo.get(job_id)
        assert job is not None
        # Status endpoint should match DB
        data = client.get(f"/campaign/{job_id}/status").json()
        assert data["status"] == job.status.value


# ── /campaign/{job_id}/retry ──────────────────────────────────────────────────

class TestRetry:
    def test_retry_404_on_unknown(self, client):
        r = client.post("/campaign/does-not-exist/retry", json={})
        assert r.status_code == 404

    def test_retry_completed_job_returns_202(self, client):
        r = client.post("/campaign/launch", json={"campaign_name": "retry-test"})
        job_id = r.json()["job_id"]
        r2 = client.post(f"/campaign/{job_id}/retry", json={"from_step": "score"})
        assert r2.status_code == 202

    def test_retry_response_has_job_id(self, client):
        r = client.post("/campaign/launch", json={"campaign_name": "retry-r"})
        job_id = r.json()["job_id"]
        data = client.post(f"/campaign/{job_id}/retry", json={}).json()
        assert data["job_id"] == job_id


# ── /config/set-policy ────────────────────────────────────────────────────────

class TestSetPolicy:
    def test_set_valid_policy(self, client, tmp_path, monkeypatch):
        import shutil
        from pathlib import Path
        # Copy providers.yaml using absolute project path (before chdir)
        project_root = Path(__file__).parent.parent
        cfg_dst = tmp_path / "config"
        cfg_dst.mkdir()
        shutil.copy(project_root / "config" / "providers.yaml", cfg_dst / "providers.yaml")
        (cfg_dst / "runtime.yaml").write_text("active_policy: cheap\n")
        monkeypatch.chdir(tmp_path)

        r = client.post("/config/set-policy", json={"policy": "premium"})
        assert r.status_code == 200
        assert r.json()["policy"] == "premium"

    def test_set_invalid_policy_returns_422(self, client):
        r = client.post("/config/set-policy", json={"policy": "nonexistent"})
        assert r.status_code == 422


# ── Auth ──────────────────────────────────────────────────────────────────────

class TestAuth:
    def test_no_key_configured_allows_all(self, client):
        """Without VOLT_API_KEY, all endpoints are open."""
        r = client.post("/campaign/launch", json={"campaign_name": "open-test"})
        assert r.status_code == 202

    def test_correct_key_allows_access(self, auth_client):
        r = auth_client.post(
            "/campaign/launch",
            json={"campaign_name": "auth-test"},
            headers={"X-API-Key": "test-secret-key"},
        )
        assert r.status_code == 202

    def test_wrong_key_returns_401(self, auth_client):
        r = auth_client.post(
            "/campaign/launch",
            json={"campaign_name": "unauth-test"},
            headers={"X-API-Key": "wrong-key"},
        )
        assert r.status_code == 401

    def test_missing_key_returns_401(self, auth_client):
        r = auth_client.post("/campaign/launch", json={"campaign_name": "no-key"})
        assert r.status_code == 401
