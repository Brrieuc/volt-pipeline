"""
SQLite initialization and Job repository.
All DB interactions are centralized here.
"""
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from storage.models import SCHEMA

logger = logging.getLogger(__name__)


def get_connection(db_path: str) -> sqlite3.Connection:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: str) -> sqlite3.Connection:
    conn = get_connection(db_path)
    conn.executescript(SCHEMA)
    conn.commit()
    logger.debug("SQLite initialized at %s", db_path)
    return conn


class JobRepository:
    """CRUD operations for Job objects."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self.conn = init_db(db_path)

    def save(self, job) -> None:
        """Insert or update a job (upsert)."""
        d = job.to_dict()
        self.conn.execute(
            """
            INSERT INTO jobs (
                job_id, campaign, mode, policy, status, current_step,
                artifacts, metadata, error,
                budget_usd, cost_actual_usd, cost_by_provider,
                created_at, updated_at
            )
            VALUES (
                :job_id, :campaign, :mode, :policy, :status, :current_step,
                :artifacts, :metadata, :error,
                :budget_usd, :cost_actual_usd, :cost_by_provider,
                :created_at, :updated_at
            )
            ON CONFLICT(job_id) DO UPDATE SET
                status            = excluded.status,
                current_step      = excluded.current_step,
                artifacts         = excluded.artifacts,
                metadata          = excluded.metadata,
                error             = excluded.error,
                budget_usd        = excluded.budget_usd,
                cost_actual_usd   = excluded.cost_actual_usd,
                cost_by_provider  = excluded.cost_by_provider,
                updated_at        = excluded.updated_at
            """,
            {
                **d,
                "artifacts":        json.dumps(d["artifacts"]),
                "metadata":         json.dumps(d["metadata"]),
                "cost_by_provider": json.dumps(d["cost_by_provider"]),
            },
        )
        self.conn.commit()

    def get(self, job_id: str) -> object | None:
        row = self.conn.execute(
            "SELECT * FROM jobs WHERE job_id = ?", (job_id,)
        ).fetchone()
        if row is None:
            return None
        return self._row_to_job(row)

    def list(self, campaign: str | None = None, status: str | None = None) -> list:
        query = "SELECT * FROM jobs WHERE 1=1"
        params: list = []
        if campaign:
            query += " AND campaign = ?"
            params.append(campaign)
        if status:
            query += " AND status = ?"
            params.append(status)
        query += " ORDER BY created_at DESC"
        rows = self.conn.execute(query, params).fetchall()
        return [self._row_to_job(r) for r in rows]

    def record_prompt(
        self,
        job_id: str,
        step: str,
        provider: str,
        prompt: str,
        system: str | None = None,
        response: str | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
    ) -> None:
        self.conn.execute(
            """INSERT INTO prompts
               (job_id, step, provider, system, prompt, response, tokens_in, tokens_out, created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                job_id, step, provider, system, prompt, response,
                tokens_in, tokens_out,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        self.conn.commit()

    def record_cost(self, job_id: str, step: str, provider: str,
                    amount_usd: float, meta: dict | None = None) -> None:
        self.conn.execute(
            "INSERT INTO cost_logs (job_id, step, provider, amount_usd, meta, created_at) VALUES (?,?,?,?,?,?)",
            (job_id, step, provider, amount_usd,
             json.dumps(meta or {}), datetime.now(timezone.utc).isoformat()),
        )
        self.conn.commit()

    def log(self, job_id: str | None, level: str, step: str | None, message: str) -> None:
        self.conn.execute(
            "INSERT INTO logs (job_id, level, step, message, created_at) VALUES (?,?,?,?,?)",
            (job_id, level, step, message, datetime.now(timezone.utc).isoformat()),
        )
        self.conn.commit()

    def record_output(self, job_id: str, step: str, file_path: str,
                      file_type: str | None = None) -> None:
        size = Path(file_path).stat().st_size if Path(file_path).exists() else None
        self.conn.execute(
            "INSERT INTO outputs (job_id, step, file_path, file_type, size_bytes, created_at) VALUES (?,?,?,?,?,?)",
            (job_id, step, file_path, file_type, size, datetime.now(timezone.utc).isoformat()),
        )
        self.conn.commit()

    def _row_to_job(self, row: sqlite3.Row) -> object:
        from pipeline.job import Job
        data = dict(row)
        data["artifacts"]        = json.loads(data["artifacts"])
        data["metadata"]         = json.loads(data["metadata"])
        data["cost_by_provider"] = json.loads(data.get("cost_by_provider", "{}"))
        return Job.from_dict(data)
