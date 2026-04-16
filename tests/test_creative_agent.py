"""
Tests for CreativeAgent — plan generation, validation, logging, fallback.
"""
import json
import pytest

from pipeline.agents.creative_agent import CreativeAgent, REQUIRED_PLAN_FIELDS
from providers.base import ProviderResult


# ── Fixtures ──────────────────────────────────────────────────────────────────

BRAND_KIT = {
    "creative": {
        "sports_focus": {
            "primary": ["running", "cycling"],
        }
    },
    "messaging": {
        "cta_default": "VOLT — les pâtes de l'effort.",
    },
}

VALID_PLAN = {
    "concept": "VOLT meets marathon",
    "sport": "running",
    "hook": "Épuisé au km 40.",
    "narrative": "Le corps lâche. VOLT recharge.",
    "image_prompt": "Ultra-realistic runner, electric yellow, 9:16",
    "video_prompt": "Slow-mo runner crossing finish, dark background",
    "voiceover": "T'as tout donné. Maintenant recharge.",
    "hashtags": ["#VOLT", "#Running", "#Performance", "#Glucides", "#EatToWin"],
}


class MockLLMProvider:
    """LLM provider that returns whatever response_data we configure."""
    provider_name = "mock_llm"

    def __init__(self, response_data: str, success: bool = True, mode: str = "mock"):
        self._response_data = response_data
        self._success = success
        self._mode = mode

    def complete(self, system, prompt, *, max_tokens=None, temperature=None):
        if not self._success:
            return ProviderResult.fail("LLM error", provider=self.provider_name, mode=self._mode)
        return ProviderResult.ok(
            data=self._response_data,
            provider=self.provider_name,
            mode=self._mode,
            cost_usd=0.0,
        )

    def dry_run(self, *a, **kw):
        return self.complete(*a, **kw)


def make_agent(llm, mode="dev"):
    return CreativeAgent(llm=llm, brand_kit=BRAND_KIT, mode=mode)


# ── Validation tests ──────────────────────────────────────────────────────────

def test_validate_plan_valid():
    agent = make_agent(MockLLMProvider(json.dumps(VALID_PLAN)))
    errors = agent._validate_plan(VALID_PLAN)
    assert errors == []


def test_validate_plan_missing_field():
    plan = {k: v for k, v in VALID_PLAN.items() if k != "hook"}
    agent = make_agent(MockLLMProvider(""))
    errors = agent._validate_plan(plan)
    assert any("hook" in e for e in errors)


def test_validate_plan_wrong_type():
    plan = {**VALID_PLAN, "hashtags": "not-a-list"}
    agent = make_agent(MockLLMProvider(""))
    errors = agent._validate_plan(plan)
    assert any("hashtags" in e for e in errors)


def test_validate_plan_empty_string():
    plan = {**VALID_PLAN, "concept": "   "}
    agent = make_agent(MockLLMProvider(""))
    errors = agent._validate_plan(plan)
    assert any("concept" in e for e in errors)


def test_validate_plan_empty_hashtags():
    plan = {**VALID_PLAN, "hashtags": []}
    agent = make_agent(MockLLMProvider(""))
    errors = agent._validate_plan(plan)
    assert any("hashtags" in e for e in errors)


def test_all_required_fields_present():
    """VALID_PLAN must cover all REQUIRED_PLAN_FIELDS."""
    for field in REQUIRED_PLAN_FIELDS:
        assert field in VALID_PLAN, f"Missing required field in fixture: {field}"


# ── generate_plan behavior ────────────────────────────────────────────────────

def test_generate_plan_dry_run_uses_local_plan():
    agent = make_agent(MockLLMProvider(json.dumps(VALID_PLAN)), mode="dry-run")
    plan = agent.generate_plan("TestCampaign")
    assert "DRY-RUN" in plan["concept"]


def test_generate_plan_valid_llm_response():
    agent = make_agent(MockLLMProvider(json.dumps(VALID_PLAN), mode="mock"), mode="dev")
    plan = agent.generate_plan("TestCampaign")
    assert plan["concept"] == VALID_PLAN["concept"]
    assert plan["sport"] == VALID_PLAN["sport"]


def test_generate_plan_falls_back_on_llm_failure():
    agent = make_agent(MockLLMProvider("", success=False), mode="dev")
    plan = agent.generate_plan("TestCampaign")
    assert "DRY-RUN" in plan["concept"]


def test_generate_plan_falls_back_on_invalid_json():
    agent = make_agent(MockLLMProvider("not valid json {{{", mode="mock"), mode="dev")
    plan = agent.generate_plan("TestCampaign")
    assert "DRY-RUN" in plan["concept"]


def test_generate_plan_falls_back_on_invalid_plan():
    bad_plan = {k: v for k, v in VALID_PLAN.items() if k != "voiceover"}
    agent = make_agent(MockLLMProvider(json.dumps(bad_plan), mode="mock"), mode="dev")
    plan = agent.generate_plan("TestCampaign")
    assert "DRY-RUN" in plan["concept"]


def test_local_plan_has_all_required_fields():
    agent = make_agent(MockLLMProvider(""))
    plan = agent._local_plan("TestCampaign")
    for field in REQUIRED_PLAN_FIELDS:
        assert field in plan
    assert isinstance(plan["hashtags"], list)
    assert len(plan["hashtags"]) > 0


def test_generate_plan_real_mode_label(caplog):
    """[LLM-REAL] tag should appear in logs for real mode result."""
    import logging
    agent = make_agent(MockLLMProvider(json.dumps(VALID_PLAN), mode="real"), mode="dev")
    with caplog.at_level(logging.INFO, logger="pipeline.agents.creative_agent"):
        agent.generate_plan("TestCampaign")
    assert any("[LLM-REAL]" in r.message for r in caplog.records)


def test_generate_plan_mock_mode_label(caplog):
    """[LLM-MOCK] tag should appear in logs for mock mode result."""
    import logging
    agent = make_agent(MockLLMProvider(json.dumps(VALID_PLAN), mode="mock"), mode="dev")
    with caplog.at_level(logging.INFO, logger="pipeline.agents.creative_agent"):
        agent.generate_plan("TestCampaign")
    assert any("[LLM-MOCK]" in r.message for r in caplog.records)
