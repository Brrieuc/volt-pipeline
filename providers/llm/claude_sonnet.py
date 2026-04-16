"""
Claude Sonnet provider — premium LLM.
Switches automatically between mock and real mode based on env state.
"""
import logging
import os
import time

from providers.base import LLMProvider, ProviderResult
from providers._mock import is_mock_mode, make_mock_llm_response

logger = logging.getLogger(__name__)

_RETRYABLE = ("RateLimitError", "APIConnectionError", "APITimeoutError")


class ClaudeSonnetProvider(LLMProvider):
    def __init__(
        self,
        model: str = "claude-sonnet-4-6",
        max_tokens: int = 4096,
        temperature: float = 0.8,
    ) -> None:
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self._client = None

    @property
    def provider_name(self) -> str:
        return "claude_sonnet"

    # ── Public interface ──────────────────────────────────────────────────────

    def complete(
        self,
        system: str,
        prompt: str,
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> ProviderResult:
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if is_mock_mode(api_key):
            return ProviderResult.ok(
                data=make_mock_llm_response(self.provider_name, prompt),
                provider=self.provider_name,
                mode="mock",
                cost_usd=0.0,
            )
        return self._real_complete(
            system, prompt,
            max_tokens=max_tokens or self.max_tokens,
            temperature=temperature or self.temperature,
            api_key=api_key,
        )

    # ── Real API call with retry ──────────────────────────────────────────────

    def _real_complete(
        self,
        system: str,
        prompt: str,
        *,
        max_tokens: int,
        temperature: float,
        api_key: str,
    ) -> ProviderResult:
        import anthropic

        if self._client is None:
            self._client = anthropic.Anthropic(api_key=api_key, timeout=30.0)

        last_error: Exception | None = None
        for attempt in range(3):  # up to 2 retries
            try:
                logger.debug("[REAL] %s attempt %d", self.provider_name, attempt + 1)
                response = self._client.messages.create(
                    model=self.model,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    system=system,
                    messages=[{"role": "user", "content": prompt}],
                )
                text = response.content[0].text
                cost = _estimate_cost_sonnet(
                    response.usage.input_tokens, response.usage.output_tokens
                )
                logger.info("[REAL] %s — %d tokens in / %d out",
                            self.provider_name, response.usage.input_tokens, response.usage.output_tokens)
                return ProviderResult.ok(
                    data=text,
                    provider=self.provider_name,
                    mode="real",
                    model=self.model,
                    input_tokens=response.usage.input_tokens,
                    output_tokens=response.usage.output_tokens,
                    cost_usd=cost,
                )
            except anthropic.AuthenticationError as e:
                return ProviderResult.fail(f"Auth error: {e}", provider=self.provider_name, mode="real")
            except Exception as e:
                last_error = e
                if attempt < 2:
                    wait = 2 ** attempt
                    logger.warning("%s attempt %d failed (%s), retrying in %ds",
                                   self.provider_name, attempt + 1, type(e).__name__, wait)
                    time.sleep(wait)

        return ProviderResult.fail(str(last_error), provider=self.provider_name, mode="real")


def _estimate_cost_sonnet(input_tokens: int, output_tokens: int) -> float:
    # claude-sonnet-4-6 pricing (approximate, USD per million tokens)
    return (input_tokens * 3.0 + output_tokens * 15.0) / 1_000_000
