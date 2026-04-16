"""
Tests for post-production — Assembler, BrandingProcessor, ScoringAgent.
All tests run in dry-run mode; no FFmpeg subprocess is invoked.
"""
import json
from pathlib import Path

import pytest

from pipeline.job import Job, JobStatus, PipelineStep
from postprod.assembler import Assembler
from postprod.branding import BrandingProcessor
from pipeline.agents.scoring_agent import ScoringAgent


# ── Fixtures ──────────────────────────────────────────────────────────────────

BRAND_KIT = {
    "brand": {"name": "VOLT"},
    "colors": {"primary": "#F5E642", "background": "#0D0D0D"},
    "logo": {"path": "assets/volt_logo.png", "position": "top-right", "size_pct": 12, "opacity": 0.95},
    "video": {"safe_zone_bottom_pct": 20},
    "messaging": {"cta_default": "VOLT — les pâtes de l'effort."},
}

PLAN = {
    "concept": "VOLT × running — énergie pure",
    "sport": "running",
    "hook": "km 42, corps à plat",
    "narrative": "Le corps lâche. VOLT recharge.",
    "image_prompt": "Ultra-realistic runner, electric yellow, 9:16",
    "video_prompt": "Slow-motion runner crossing finish line, deep black, yellow highlights, sport energy",
    "voiceover": "T'as tout donné. Maintenant recharge.",
    "hashtags": ["#VOLT", "#Running"],
}


@pytest.fixture
def tmp_output(tmp_path):
    (tmp_path / "output" / "clips").mkdir(parents=True)
    (tmp_path / "output" / "final").mkdir(parents=True)
    return tmp_path


@pytest.fixture
def job_with_artifacts(tmp_output):
    job = Job(campaign="test-postprod", mode="dry-run")
    job.metadata["creative_plan"] = PLAN
    # Provide real artifact paths
    video_file = tmp_output / "output" / "clips" / "test_clip.mp4"
    voice_file = tmp_output / "output" / "clips" / "test_voice.wav"
    assembled  = tmp_output / "output" / "clips" / "test_assembled.mp4"
    final      = tmp_output / "output" / "final"  / f"{job.job_id}_final.mp4"

    video_file.write_text("fake mp4 content")
    voice_file.write_text("fake wav content")
    assembled.write_text("fake assembled content")
    final.write_text("fake final content")

    job.artifacts = {
        "video_gen": str(video_file),
        "voice_gen": str(voice_file),
        "assemble":  str(assembled),
        "brand":     str(final),
    }
    return job, tmp_output


# ── Assembler ─────────────────────────────────────────────────────────────────

class TestAssembler:
    def test_dry_run_returns_output_path(self, tmp_output):
        asm = Assembler(mode="dry-run")
        out = str(tmp_output / "output" / "clips" / "assembled.mp4")
        result = asm.assemble(
            video_path="output/clips/fake.mp4",
            voice_path="output/audio/fake.wav",
            output_path=out,
        )
        assert result == out

    def test_dry_run_creates_output_file(self, tmp_output):
        asm = Assembler(mode="dry-run")
        out = str(tmp_output / "output" / "clips" / "assembled.mp4")
        asm.assemble("output/clips/fake.mp4", "output/audio/fake.wav", out)
        assert Path(out).exists()

    def test_dry_run_copies_real_mp4(self, tmp_output):
        src = tmp_output / "source.mp4"
        src.write_bytes(b"\x00\x01\x02\x03" * 256)  # non-empty fake binary
        out = str(tmp_output / "output" / "clips" / "assembled.mp4")
        asm = Assembler(mode="dry-run")
        asm.assemble(str(src), "voice.wav", out)
        # File must be copied (same size, not just a placeholder text)
        # Note: src has ".mp4" extension but no real signature — Assembler
        # only copies if suffix is .mp4 and file is non-empty.
        # Since src exists and is non-empty .mp4, it should be copied.
        assert Path(out).read_bytes() == src.read_bytes()

    def test_dry_run_placeholder_when_source_missing(self, tmp_output):
        out = str(tmp_output / "output" / "clips" / "assembled.mp4")
        asm = Assembler(mode="dry-run")
        asm.assemble("nonexistent/source.mp4", "voice.wav", out)
        content = Path(out).read_text()
        assert "DRY-RUN" in content

    def test_dry_run_no_ffmpeg_called(self, tmp_output, monkeypatch):
        import subprocess
        called = []
        monkeypatch.setattr(subprocess, "run", lambda *a, **kw: called.append(a))
        asm = Assembler(mode="dry-run")
        out = str(tmp_output / "output" / "clips" / "assembled.mp4")
        asm.assemble("fake.mp4", "fake.wav", out)
        assert called == []

    def test_find_music_returns_none_when_no_dir(self, tmp_path):
        asm = Assembler(mode="dev", music_dir=str(tmp_path / "nonexistent"))
        assert asm._find_music() is None

    def test_find_music_returns_file_when_present(self, tmp_path):
        music_dir = tmp_path / "music"
        music_dir.mkdir()
        (music_dir / "track.mp3").write_bytes(b"\xff\xfb" * 100)
        asm = Assembler(mode="dev", music_dir=str(music_dir))
        assert asm._find_music() is not None


# ── BrandingProcessor ─────────────────────────────────────────────────────────

class TestBrandingProcessor:
    def test_dry_run_returns_output_path(self, tmp_output):
        proc = BrandingProcessor(brand_kit=BRAND_KIT, mode="dry-run")
        out = str(tmp_output / "output" / "final" / "final.mp4")
        result = proc.apply("assembled.mp4", out, job_metadata={"job_id": "test123"})
        assert result == out

    def test_dry_run_creates_output_file(self, tmp_output):
        proc = BrandingProcessor(brand_kit=BRAND_KIT, mode="dry-run")
        out = str(tmp_output / "output" / "final" / "final.mp4")
        proc.apply("assembled.mp4", out, job_metadata={"job_id": "test123"})
        assert Path(out).exists()

    def test_dry_run_generates_preview_png(self, tmp_output, monkeypatch):
        monkeypatch.chdir(tmp_output)
        (tmp_output / "output" / "final").mkdir(parents=True, exist_ok=True)
        proc = BrandingProcessor(brand_kit=BRAND_KIT, mode="dry-run")
        out = str(tmp_output / "output" / "final" / "final.mp4")
        meta = {
            "job_id": "abc123",
            "campaign": "Test Campaign",
            "creative_plan": PLAN,
        }
        proc.apply("assembled.mp4", out, job_metadata=meta)
        preview = tmp_output / "output" / "final" / "preview_abc123.png"
        assert preview.exists(), "Preview PNG was not created"

    def test_dry_run_no_ffmpeg_called(self, tmp_output, monkeypatch):
        import subprocess
        called = []
        monkeypatch.setattr(subprocess, "run", lambda *a, **kw: called.append(a))
        proc = BrandingProcessor(brand_kit=BRAND_KIT, mode="dry-run")
        out = str(tmp_output / "output" / "final" / "final.mp4")
        proc.apply("assembled.mp4", out, job_metadata={"job_id": "test123"})
        assert called == []


# ── ScoringAgent ──────────────────────────────────────────────────────────────

class TestScoringAgent:
    def test_score_never_raises(self):
        agent = ScoringAgent(mode="dry-run")
        job = Job(campaign="test", mode="dry-run")
        # Job with no artifacts, no metadata — should not raise
        result = agent.score(job)
        assert isinstance(result, dict)

    def test_score_has_required_keys(self, job_with_artifacts):
        job, _ = job_with_artifacts
        agent = ScoringAgent(mode="dry-run")
        result = agent.score(job)
        for key in ("technical", "brand", "creative", "score_total", "overall", "version"):
            assert key in result, f"Missing key: {key}"

    def test_score_total_in_range(self, job_with_artifacts):
        job, _ = job_with_artifacts
        agent = ScoringAgent(mode="dry-run")
        result = agent.score(job)
        assert 0.0 <= result["score_total"] <= 1.0

    def test_overall_matches_score_total(self, job_with_artifacts):
        job, _ = job_with_artifacts
        agent = ScoringAgent(mode="dry-run")
        result = agent.score(job)
        assert result["overall"] == int(result["score_total"] * 100)

    def test_technical_detects_existing_final(self, job_with_artifacts):
        job, _ = job_with_artifacts
        agent = ScoringAgent(mode="dry-run")
        result = agent.score(job)
        assert result["technical"]["final_exists"] is True

    def test_technical_detects_audio(self, job_with_artifacts):
        job, _ = job_with_artifacts
        agent = ScoringAgent(mode="dry-run")
        result = agent.score(job)
        assert result["technical"]["audio_present"] is True

    def test_creative_detects_sport_keywords(self, job_with_artifacts):
        job, _ = job_with_artifacts
        agent = ScoringAgent(mode="dry-run")
        result = agent.score(job)
        assert result["creative"]["sport_keyword_hits"] > 0

    def test_score_returns_v2(self, job_with_artifacts):
        job, _ = job_with_artifacts
        agent = ScoringAgent(mode="dry-run")
        result = agent.score(job)
        assert result["version"] == "v2"


# ── Full dry-run pipeline (integration) ───────────────────────────────────────

def test_full_dry_run_produces_manifest(tmp_path, monkeypatch):
    """End-to-end: full dry-run pipeline creates manifest, final video, preview PNG."""
    from pipeline.orchestrator import Orchestrator
    from storage.db import JobRepository

    db_path = str(tmp_path / "test.db")
    monkeypatch.chdir(Path(__file__).parent.parent)

    orchestrator = Orchestrator.from_config(
        providers_yaml="config/providers.yaml",
        brand_kit_yaml="config/brand_kit.yaml",
        db_path=db_path,
        policy="cheap",
        mode="dry-run",
    )
    job = Job(campaign="manifest-test", mode="dry-run")
    repo = JobRepository(db_path)
    repo.save(job)

    result = orchestrator.run(job)

    assert result.status == JobStatus.DONE
    assert "manifest" in result.artifacts

    manifest_path = Path(result.artifacts["manifest"])
    assert manifest_path.exists(), "Manifest file not created"

    manifest = json.loads(manifest_path.read_text())
    assert manifest["job_id"] == job.job_id
    assert manifest["campaign"] == "manifest-test"
    assert "creative_plan" in manifest
    assert "score" in manifest
    assert "artifacts" in manifest


def test_full_dry_run_produces_final_video(tmp_path, monkeypatch):
    from pipeline.orchestrator import Orchestrator
    from storage.db import JobRepository

    db_path = str(tmp_path / "test.db")
    monkeypatch.chdir(Path(__file__).parent.parent)

    orchestrator = Orchestrator.from_config(
        providers_yaml="config/providers.yaml",
        brand_kit_yaml="config/brand_kit.yaml",
        db_path=db_path,
        policy="cheap",
        mode="dry-run",
    )
    job = Job(campaign="final-video-test", mode="dry-run")
    repo = JobRepository(db_path)
    repo.save(job)

    result = orchestrator.run(job)

    final_path = result.artifacts.get("brand")
    assert final_path, "No brand artifact"
    assert Path(final_path).exists(), f"Final video file not found: {final_path}"
