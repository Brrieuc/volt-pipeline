#!/usr/bin/env python3
"""
VOLT AI Video Pipeline — CLI entry point.

Legacy usage (still works):
    python main.py --campaign "Summer Push" --mode dry-run
    python main.py --campaign "Football Saison" --policy premium
    python main.py --job-id <uuid> --from-step video_gen

New usage (Étape 5):
    python main.py --launch "volt_test" --mode dry-run
    python main.py --status <job_id>
    python main.py --retry <job_id> --from-step video_gen
    python main.py --set-policy premium
    python main.py --serve
    python main.py --jobs --limit 10

Other:
    python main.py --test-providers
"""
import logging
import os
import sys
from pathlib import Path

import click
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box

load_dotenv()

console = Console()


def setup_logging(mode: str) -> None:
    level = logging.DEBUG if mode == "dev" else logging.INFO
    log_level_env = os.getenv("LOG_LEVEL", "").upper()
    if log_level_env:
        level = getattr(logging, log_level_env, level)

    logs_dir = Path("logs")
    logs_dir.mkdir(exist_ok=True)

    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s — %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(logs_dir / "pipeline.log"),
        ],
    )


# ── CLI ───────────────────────────────────────────────────────────────────────

@click.command()
# ── Legacy options (backward-compatible) ──────────────────────────────────────
@click.option("--campaign",   default="", help="Campaign name (legacy — prefer --launch)")
@click.option("--mode",
    default=lambda: os.getenv("MODE", "dry-run"),
    show_default=True,
    type=click.Choice(["dev", "prod", "dry-run"]),
    help="Execution mode",
)
@click.option("--policy",
    default=lambda: os.getenv("ACTIVE_POLICY", "cheap"),
    show_default=True,
    type=click.Choice(["cheap", "premium", "custom"]),
    help="Provider policy for this run",
)
@click.option("--from-step", default=None, help="Resume pipeline from this step")
@click.option("--job-id",    default=None, help="Resume an existing job by ID")
@click.option("--api",       is_flag=True, default=False, help="Start API server (legacy — prefer --serve)")
@click.option("--test-providers", is_flag=True, default=False,
    help="Test all providers in mock mode")
# ── New options (Étape 5) ──────────────────────────────────────────────────────
@click.option("--launch",     default=None, help="Launch a new campaign (alias for --campaign)")
@click.option("--status",     default=None, help="Show status of a job by ID")
@click.option("--retry",      default=None, help="Retry a job by ID")
@click.option("--set-policy", default=None,
    type=click.Choice(["cheap", "premium", "custom"]),
    help="Persist active policy to config/runtime.yaml")
@click.option("--serve",      is_flag=True, default=False, help="Start the FastAPI server")
@click.option("--jobs",       is_flag=True, default=False, help="List recent jobs")
@click.option("--limit",      default=10,  show_default=True, help="Max rows for --jobs")
def main(
    campaign: str,
    mode: str,
    policy: str,
    from_step: str | None,
    job_id: str | None,
    api: bool,
    test_providers: bool,
    launch: str | None,
    status: str | None,
    retry: str | None,
    set_policy: str | None,
    serve: bool,
    jobs: bool,
    limit: int,
) -> None:
    setup_logging(mode)

    # ── Routing ────────────────────────────────────────────────────────────────

    if serve or api:
        _start_api()
        return

    if test_providers:
        _run_provider_tests(policy)
        return

    if set_policy:
        _cmd_set_policy(set_policy)
        return

    if status:
        _cmd_status(status)
        return

    if retry:
        _cmd_retry(retry, from_step, mode)
        return

    if jobs:
        _cmd_list_jobs(limit)
        return

    # --launch is an alias for --campaign
    campaign_name = launch or campaign
    if not campaign_name:
        console.print(
            "[red]Provide a campaign via --launch <name> or --campaign <name>.[/red]\n"
            "[dim]Run python main.py --help for usage.[/dim]"
        )
        sys.exit(1)

    _cmd_run_campaign(campaign_name, mode, policy, from_step, job_id)


# ── Command implementations ────────────────────────────────────────────────────

def _cmd_run_campaign(
    campaign: str,
    mode: str,
    policy: str,
    from_step: str | None,
    job_id: str | None,
) -> None:
    from api.service import PipelineService
    from storage.db import JobRepository

    _print_header(campaign, mode, policy)

    svc = PipelineService(db_path=os.getenv("DB_PATH", "storage/volt.db"))

    if job_id:
        job = svc.repo.get(job_id)
        if job is None:
            console.print(f"[red]Job {job_id} not found in DB.[/red]")
            sys.exit(1)
        console.print(f"[yellow]Resuming job {job_id[:8]}…[/yellow]")
    else:
        job = svc.launch(campaign=campaign, mode=mode, policy=policy)
        console.print(f"[green]Created job {job.job_id[:8]}[/green]")

    try:
        job = svc.run_job(job, from_step=from_step)
        _print_result(job)
    except Exception as e:
        console.print(f"\n[bold red]Pipeline failed:[/bold red] {e}")
        console.print(
            f"Job status: [red]{job.status.value}[/red] | "
            f"Step: [yellow]{job.current_step.value}[/yellow] | "
            f"Cost so far: [cyan]${job.cost_actual_usd:.4f}[/cyan]"
        )
        console.print(
            f"Resume with: [dim]python main.py --launch \"{campaign}\" "
            f"--mode {mode} --job-id {job.job_id} "
            f"--from-step {job.current_step.value}[/dim]"
        )
        sys.exit(1)


def _cmd_status(job_id: str) -> None:
    from api.service import PipelineService

    svc = PipelineService(db_path=os.getenv("DB_PATH", "storage/volt.db"))
    status = svc.get_status(job_id)
    if status is None:
        console.print(f"[red]Job '{job_id}' not found.[/red]")
        sys.exit(1)

    t = Table(title=f"Job Status — {job_id[:8]}…", box=box.ROUNDED, border_style="yellow")
    t.add_column("Field", style="dim")
    t.add_column("Value")

    status_color = "green" if status["status"] == "done" else (
        "red" if status["status"] == "failed" else "yellow"
    )
    t.add_row("Job ID",   status["job_id"])
    t.add_row("Campaign", status["campaign"])
    t.add_row("Status",   f"[{status_color}]{status['status']}[/{status_color}]")
    t.add_row("Step",     status["current_step"])
    t.add_row("Mode",     status["mode"])
    t.add_row("Policy",   status["policy"])

    if status.get("score"):
        score = status["score"]
        overall = score.get("overall")
        total   = score.get("score_total")
        if total is not None:
            pct   = int(total * 100)
            color = "green" if pct >= 70 else "yellow" if pct >= 40 else "red"
            t.add_row("Score", f"[{color}]{pct}/100[/{color}]")
        elif overall is not None:
            t.add_row("Score", f"{overall}/100")

    if status.get("output_path"):
        t.add_row("Output", status["output_path"])
    if status.get("manifest_path"):
        t.add_row("Manifest", status["manifest_path"])
    if status.get("error"):
        t.add_row("Error", f"[red]{status['error']}[/red]")

    t.add_row("Cost", f"${status['cost_actual_usd']:.4f}")
    t.add_row("Created", status["created_at"][:19].replace("T", " "))
    t.add_row("Updated", status["updated_at"][:19].replace("T", " "))

    # Steps view
    steps = status.get("steps", {})
    if steps:
        t.add_row("", "")
        for step_name, step_state in steps.items():
            color = "green" if step_state == "done" else (
                "yellow" if step_state == "running" else "dim"
            )
            t.add_row(f"  {step_name}", f"[{color}]{step_state}[/{color}]")

    console.print(t)


def _cmd_retry(job_id: str, from_step: str | None, mode: str) -> None:
    from api.service import PipelineService

    setup_logging(mode)
    svc = PipelineService(db_path=os.getenv("DB_PATH", "storage/volt.db"))
    status = svc.get_status(job_id)
    if status is None:
        console.print(f"[red]Job '{job_id}' not found.[/red]")
        sys.exit(1)
    if status["status"] == "running":
        console.print(f"[red]Job '{job_id[:8]}' is already running.[/red]")
        sys.exit(1)

    step = from_step or status["current_step"]
    console.print(f"[yellow]Retrying job {job_id[:8]}… from step '{step}'[/yellow]")
    try:
        job = svc.retry(job_id, from_step=step)
        _print_result(job)
    except Exception as e:
        console.print(f"[bold red]Retry failed:[/bold red] {e}")
        sys.exit(1)


def _cmd_set_policy(policy: str) -> None:
    from api.service import set_runtime_policy, get_runtime_policy

    prev = get_runtime_policy()
    set_runtime_policy(policy)
    console.print(
        f"[green]Policy updated:[/green] {prev} → [bold magenta]{policy}[/bold magenta]\n"
        f"[dim]Persisted to config/runtime.yaml[/dim]"
    )


def _cmd_list_jobs(limit: int) -> None:
    from api.service import PipelineService

    svc = PipelineService(db_path=os.getenv("DB_PATH", "storage/volt.db"))
    jobs = svc.list_jobs(limit=limit)

    if not jobs:
        console.print("[dim]No jobs found.[/dim]")
        return

    t = Table(title=f"Recent Jobs (last {len(jobs)})", box=box.ROUNDED, border_style="yellow")
    t.add_column("Job ID",   min_width=10)
    t.add_column("Campaign", min_width=16)
    t.add_column("Status",   min_width=10)
    t.add_column("Step",     min_width=14)
    t.add_column("Score",    min_width=8)
    t.add_column("Created",  min_width=16)

    for j in jobs:
        status_color = "green" if j["status"] == "done" else (
            "red" if j["status"] == "failed" else "yellow"
        )
        score_str = "—"
        if j.get("score") and j["score"].get("overall") is not None:
            score_str = f"{j['score']['overall']}/100"
        t.add_row(
            j["job_id"][:8] + "…",
            j["campaign"],
            f"[{status_color}]{j['status']}[/{status_color}]",
            j["current_step"],
            score_str,
            j["created_at"][:16].replace("T", " "),
        )

    console.print(t)


# ── Provider test suite ────────────────────────────────────────────────────────

def _run_provider_tests(policy: str = "cheap") -> None:
    import json
    os.environ["FORCE_MOCK_PROVIDERS"] = "true"

    from providers.registry import ProviderRegistry
    from providers.base import ImageRequest, VideoRequest, VoiceRequest

    console.print(Panel.fit(
        "[bold yellow]VOLT[/bold yellow] — Provider Test Suite\n"
        f"Policy : [magenta]{policy}[/magenta]   "
        f"Mode   : [cyan]mock (forced)[/cyan]",
        border_style="yellow",
        title="⚡ VOLT --test-providers",
    ))

    registry = ProviderRegistry.from_yaml("config/providers.yaml", policy=policy)

    table = Table(box=box.ROUNDED, border_style="yellow", show_lines=True)
    table.add_column("Type",     style="bold", min_width=8)
    table.add_column("Provider", min_width=16)
    table.add_column("Mode",     min_width=6)
    table.add_column("Status",   min_width=8)
    table.add_column("Output",   no_wrap=False)

    results: list[bool] = []

    for ptype, provider_getter, test_call in [
        ("llm",   lambda: registry.get("llm"),
            lambda p: p.complete(system="Tu es directeur créatif VOLT.",
                prompt='Génère un plan créatif pour la campagne "Test Provider".')),
        ("image", lambda: registry.get("image"),
            lambda p: p.generate(ImageRequest(
                prompt="VOLT athlete running, black background, yellow #F5E642 accent",
                output_path="output/frames/test_provider_mock.png"))),
        ("video", lambda: registry.get("video"),
            lambda p: p.generate(VideoRequest(
                prompt="VOLT athlete slow-motion sprint, electric yellow highlights",
                output_path="output/clips/test_provider_mock.mp4"))),
        ("voice", lambda: registry.get("voice"),
            lambda p: p.synthesize(VoiceRequest(
                text="T'as tout donné. Maintenant recharge. VOLT — les pâtes de l'effort.",
                output_path="output/audio/test_provider_mock.mp3"))),
    ]:
        try:
            provider = provider_getter()
            result = test_call(provider)
            if result.success:
                if ptype == "llm":
                    try:
                        preview = json.loads(result.data).get("concept", result.data[:80])
                    except Exception:
                        preview = str(result.data)[:80]
                else:
                    preview = str(result.data)
                note = " [dim](WAV mock)[/dim]" if preview.endswith(".wav") else ""
                table.add_row(ptype, provider.provider_name,
                              result.meta.get("mode", "mock"), "[green]✓ ok[/green]",
                              preview + note)
                results.append(True)
            else:
                table.add_row(ptype, provider.provider_name, "mock",
                              "[red]✗ fail[/red]", result.error or "")
                results.append(False)
        except Exception as e:
            table.add_row(ptype, "—", "mock", "[red]✗ error[/red]", str(e))
            results.append(False)

    console.print(table)
    passed, total = sum(results), len(results)
    if passed == total:
        console.print(f"\n[bold green]✓ All {total} providers validated in mock mode.[/bold green]")
    else:
        console.print(f"\n[bold red]✗ {total - passed}/{total} providers failed.[/bold red]")
        sys.exit(1)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _print_header(campaign: str, mode: str, policy: str) -> None:
    mode_color = {"dry-run": "cyan", "dev": "yellow", "prod": "green"}.get(mode, "white")
    console.print(Panel.fit(
        f"[bold yellow]VOLT[/bold yellow] AI Video Pipeline\n"
        f"Campaign : [bold]{campaign}[/bold]\n"
        f"Mode     : [{mode_color}]{mode}[/{mode_color}]\n"
        f"Policy   : [magenta]{policy}[/magenta]",
        border_style="yellow",
        title="⚡ VOLT",
    ))


def _print_result(job) -> None:
    table = Table(title="Pipeline Result", box=box.ROUNDED, border_style="yellow")
    table.add_column("Field", style="dim")
    table.add_column("Value")

    table.add_row("Job ID", job.job_id)
    table.add_row(
        "Status",
        f"[green]{job.status.value}[/green]" if job.status.value == "done"
        else f"[red]{job.status.value}[/red]"
    )
    table.add_row("Campaign", job.campaign)
    table.add_row("Policy",   job.policy)
    table.add_row("Step",     job.current_step.value)

    if job.metadata.get("creative_plan"):
        plan = job.metadata["creative_plan"]
        table.add_row("Concept",   plan.get("concept", "—"))
        table.add_row("Sport",     plan.get("sport", "—"))
        table.add_row("Voiceover", plan.get("voiceover", "—"))

    if job.metadata.get("score"):
        score = job.metadata["score"]
        total   = score.get("score_total")
        overall = score.get("overall")
        if total is not None:
            pct   = int(total * 100)
            color = "green" if pct >= 70 else "yellow" if pct >= 40 else "red"
            table.add_row("Score", f"[{color}]{pct}/100[/{color}] (total={total:.3f})")
        elif overall is not None:
            table.add_row("Score", f"[bold]{overall}/100[/bold]")
        else:
            table.add_row("Score", "[dim]n/a[/dim]")

    if job.cost_actual_usd > 0:
        table.add_row("Cost", f"[cyan]${job.cost_actual_usd:.4f}[/cyan]")
    else:
        table.add_row("Cost", "[dim]$0.0000 (mock)[/dim]")

    if job.artifacts:
        for step, path in job.artifacts.items():
            table.add_row(f"↳ {step}", str(path))

    console.print(table)

    if job.status.value == "done":
        final = job.artifacts.get("brand", job.artifacts.get("assemble", ""))
        if final:
            console.print(f"\n[bold green]Final output:[/bold green] {final}")


def _start_api() -> None:
    import uvicorn
    console.print("[bold yellow]Starting VOLT API server…[/bold yellow]")
    uvicorn.run("api.server:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    main()
