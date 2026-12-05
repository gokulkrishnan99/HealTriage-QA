"""Dependency-injection factory for pluggable LLM adapters."""

from __future__ import annotations

from pathlib import Path

from healtriage.config import HealTriageSettings
from healtriage.llm.anthropic_adapter import AnthropicLLMAdapter
from healtriage.llm.base import LLMAdapter
from healtriage.llm.mock_adapter import MockBehavior, MockLLMAdapter
from healtriage.llm.ollama_adapter import OllamaLLMAdapter
from healtriage.models import LLMProvider


def create_llm_adapter(
    settings: HealTriageSettings,
    *,
    mock_behavior: MockBehavior = MockBehavior.CORRECT,
    mock_wrong_rate: float = 0.0,
    fixtures_path: Path | None = None,
) -> LLMAdapter:
    """Instantiate the configured LLM adapter from ``HealTriageSettings``."""
    if settings.llm_provider == LLMProvider.MOCK:
        if fixtures_path is not None and fixtures_path.is_file():
            return MockLLMAdapter.from_fixture_file(
                fixtures_path,
                behavior=mock_behavior,
                wrong_rate=mock_wrong_rate,
            )
        return MockLLMAdapter(behavior=mock_behavior, wrong_rate=mock_wrong_rate)

    if settings.llm_provider == LLMProvider.ANTHROPIC:
        return AnthropicLLMAdapter(
            model_name=settings.anthropic_model,
            max_cost_usd=settings.max_cost_usd,
        )

    if settings.llm_provider == LLMProvider.OLLAMA:
        return OllamaLLMAdapter(
            base_url=settings.ollama_base_url,
            model_name=settings.ollama_model,
        )

    raise ValueError(f"Unsupported LLM provider: {settings.llm_provider}")
