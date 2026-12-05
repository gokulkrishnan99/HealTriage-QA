"""Pluggable LLM adapters (Mock, Anthropic, Ollama) and prompt version utilities."""

from healtriage.llm.anthropic_adapter import (
    AnthropicLLMAdapter,
    CostCapExceededError,
    estimate_anthropic_cost_usd,
)
from healtriage.llm.base import LLMAdapter, LLMRequest, LLMResponse, compute_prompt_hash
from healtriage.llm.factory import create_llm_adapter
from healtriage.llm.mock_adapter import MockBehavior, MockFixtureEntry, MockLLMAdapter
from healtriage.llm.ollama_adapter import OllamaLLMAdapter

__all__ = [
    "AnthropicLLMAdapter",
    "CostCapExceededError",
    "LLMAdapter",
    "LLMRequest",
    "LLMResponse",
    "MockBehavior",
    "MockFixtureEntry",
    "MockLLMAdapter",
    "OllamaLLMAdapter",
    "compute_prompt_hash",
    "create_llm_adapter",
    "estimate_anthropic_cost_usd",
]
