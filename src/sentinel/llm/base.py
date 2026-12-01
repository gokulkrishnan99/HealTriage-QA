"""Pluggable LLM adapter interface, request/response models, and prompt hashing."""

from __future__ import annotations

import hashlib
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T", bound=BaseModel)


class LLMRequest(BaseModel):
    """Normalized LLM request passed to any SentinelAI-QA provider adapter."""

    prompt_version: str = Field(..., min_length=1)
    system_prompt: str = ""
    user_prompt: str = Field(..., min_length=1)
    temperature: float = Field(default=0.0, ge=0.0, le=1.0)
    max_tokens: int = Field(default=1024, ge=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class LLMResponse(BaseModel):
    """Normalized LLM response including token/cost accounting and cache key."""

    content: str
    parsed: dict[str, Any] | None = None
    model: str = Field(..., min_length=1)
    prompt_version: str = Field(..., min_length=1)
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    latency_ms: float = Field(default=0.0, ge=0.0)
    cache_key: str = Field(..., min_length=1)


def compute_prompt_hash(prompt_version: str, user_prompt: str, system_prompt: str = "") -> str:
    """Compute deterministic SHA-256 cache key from prompt version and inputs."""
    payload = f"{prompt_version}\n---\n{system_prompt}\n---\n{user_prompt}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


class LLMAdapter(Protocol):
    """Dependency-injection protocol implemented by Mock, Anthropic, and Ollama."""

    @property
    def provider_name(self) -> str:
        """Short identifier for the provider ('mock', 'anthropic', 'ollama')."""

    @property
    def model_name(self) -> str:
        """Model name used for ExplainabilityRecord attribution."""

    def complete(self, request: LLMRequest) -> LLMResponse:
        """Execute a completion request and return a normalized LLMResponse."""

    def complete_structured(self, request: LLMRequest, schema: type[T]) -> tuple[T, LLMResponse]:
        """Execute a completion request and validate output against ``schema``."""
