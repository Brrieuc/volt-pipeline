"""
VOLT Pipeline API — FastAPI server.

Consumed by OpenClaw (external tool) and any HTTP client.
No business logic here — all logic lives in api/service.py.

Endpoints:
    POST   /campaign/launch           — Launch a new job (202 Accepted)
    GET    /campaign/{job_id}/status  — Job status from SQLite
    POST   /campaign/{job_id}/retry   — Retry / resume a job (202 Accepted)
    POST   /config/set-policy         — Persist active policy to runtime.yaml
    GET    /health                    — Health check with provider status
"""
import logging
import os
from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from api.service import PipelineService, get_service, get_runtime_policy, set_runtime_policy

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    key  = os.getenv("VOLT_API_KEY")
    mode = os.getenv("MODE", "dev")
    if not key:
        if mode not in ("dev", "dry-run"):
            logger.warning(
                "⚠️  VOLT_API_KEY not set — API authentication is DISABLED "
                "(running in non-dev mode, this is a security risk)"
            )
        else:
            logger.info("VOLT_API_KEY not set — authentication disabled (dev/dry-run mode)")
    policy = get_runtime_policy()
    logger.info("VOLT API started — mode=%s active_policy=%s", mode, policy)
    yield


app = FastAPI(
    title="VOLT AI Video Pipeline",
    version="2.0.0",
    description="Internal pipeline API — consumed by OpenClaw (external).",
    lifespan=_lifespan,
)


# ── Auth ──────────────────────────────────────────────────────────────────────

def _check_api_key(x_api_key: str | None = Header(default=None)) -> None:
    """
    Validate X-API-Key header against VOLT_API_KEY env var.
    If VOLT_API_KEY is unset: skip auth (with a startup warning).
    """
    expected = os.getenv("VOLT_API_KEY")
    if not expected:
        return  # auth disabled — warning logged at startup
    if x_api_key != expected:
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


# ── Request / Response schemas ────────────────────────────────────────────────

class LaunchRequest(BaseModel):
    campaign_name: str
    mode: str | None = None
    policy: str | None = None
    options: dict | None = None


class RetryRequest(BaseModel):
    from_step: str | None = None


class SetPolicyRequest(BaseModel):
    policy: str


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.post("/campaign/launch", status_code=202, dependencies=[Depends(_check_api_key)])
def launch_campaign(body: LaunchRequest, background_tasks: BackgroundTasks):
    """
    Launch a new pipeline job asynchronously.
    Returns 202 immediately; poll /campaign/{job_id}/status for progress.
    """
    svc  = get_service()
    mode = body.mode   or os.getenv("MODE", "dev")
    policy = body.policy or get_runtime_policy()

    job = svc.launch(campaign=body.campaign_name, mode=mode, policy=policy)

    def _run():
        try:
            svc.run_job(job)
        except Exception as exc:
            logger.error("Background pipeline failed for job %s: %s", job.job_id[:8], exc)

    background_tasks.add_task(_run)
    return {
        "job_id":   job.job_id,
        "campaign": job.campaign,
        "mode":     mode,
        "policy":   policy,
        "status":   "accepted",
        "message":  f"Job created. Poll /campaign/{job.job_id}/status for progress.",
    }


@app.get("/campaign/{job_id}/status", dependencies=[Depends(_check_api_key)])
def campaign_status(job_id: str):
    """
    Return full job status from SQLite.
    Never depends on in-memory state — safe to call from any process.
    """
    status = get_service().get_status(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return status


@app.post("/campaign/{job_id}/retry", status_code=202, dependencies=[Depends(_check_api_key)])
def retry_campaign(job_id: str, body: RetryRequest, background_tasks: BackgroundTasks):
    """
    Retry or resume a job from a specific step.
    Returns 202 immediately.
    """
    svc = get_service()
    # Validate job exists and is not running before dispatching
    status = svc.get_status(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    if status["status"] == "running":
        raise HTTPException(status_code=409, detail="Job is already running")

    from_step = body.from_step

    def _run():
        try:
            svc.retry(job_id, from_step=from_step)
        except Exception as exc:
            logger.error("Background retry failed for job %s: %s", job_id[:8], exc)

    background_tasks.add_task(_run)
    return {
        "job_id":       job_id,
        "from_step":    from_step,
        "status":       "accepted",
        "message":      f"Retry queued. Poll /campaign/{job_id}/status for progress.",
    }


@app.post("/config/set-policy", dependencies=[Depends(_check_api_key)])
def config_set_policy(body: SetPolicyRequest):
    """
    Persist the active policy to config/runtime.yaml.
    Affects all subsequent jobs; does NOT change existing/running jobs.
    """
    import yaml
    # Validate against known policies
    try:
        with open("config/providers.yaml") as f:
            cfg = yaml.safe_load(f)
        valid = list(cfg.get("policies", {}).keys())
        if body.policy not in valid:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown policy '{body.policy}'. Valid: {valid}",
            )
    except FileNotFoundError:
        pass  # providers.yaml missing at test time — skip validation

    set_runtime_policy(body.policy)
    return {"policy": body.policy, "message": f"Policy set to '{body.policy}'"}


@app.get("/health")
def health():
    """
    Health check — returns status, active policy, provider modes, job counts, uptime.
    No auth required (safe to probe from load balancers).
    """
    return get_service().health()


# ── Legacy endpoints (backward compat with Étape 1 server) ───────────────────

@app.get("/jobs", dependencies=[Depends(_check_api_key)])
def list_jobs(campaign: str | None = None, status: str | None = None):
    """List jobs (legacy endpoint — kept for compatibility)."""
    return get_service().list_jobs(campaign=campaign, status=status)


@app.get("/jobs/{job_id}", dependencies=[Depends(_check_api_key)])
def get_job(job_id: str):
    """Get a job by ID (legacy endpoint — kept for compatibility)."""
    status = get_service().get_status(job_id)
    if status is None:
        raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found")
    return status
