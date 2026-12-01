"""Anthropic Claude LLM adapter conforming to the LLMAdapter protocol."""

from __future__ import annotations

import json
import os
import time
from typing import TypeVar

from pydantic import BaseModel

from sentinel.llm.base import LLMRequest, LLMResponse, compute_prompt_hash

T = TypeVar("T", bound=BaseModel)


class AnthropicLLMAdapter:
    """Adapter for Anthropic Messages API (requires ANTHROPIC_API_KEY at call time)."""

    def __init__(
        self,
        *,
        model_name: str = "claude-sonnet-4-20250514",
        api_key: str | None = None,
    ) -> None:
        self._model_name = model_name
        self._api_key = api_key

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def model_name(self) -> str:
        return self._model_name

    def _resolve_api_key(self) -> str:
        key = self._api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not key.strip():
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set; set it in .env or switch SENTINEL_LLM_PROVIDER=mock."
            )
        return key

    def complete(self, request: LLMRequest) -> LLMResponse:
        """Send a request to Anthropic Messages API."""
        import anthropic

        key = self._resolve_api_key()
        client = anthropic.Anthropic(api_key=key)
        cache_key = compute_prompt_hash(
            request.prompt_version, request.user_prompt, request.system_prompt
        )
        t0 = time.perf_counter()
        message = client.messages.create(
            model=self._model_name,
            max_tokens=request.max_tokens,
            temperature=request.temperature,
            system=request.system_prompt,
            messages=[{"role": "user", "content": request.user_prompt}],
        )
        latency_ms = (time.perf_counter() - t0) * 1000.0
        text_parts = [
            getattr(block, "text", "")
            for block in message.content
            if getattr(block, "type", "") == "text"
        ]
        content = "\n".join(part for part in text_parts if part)
        tokens_in = int(getattr(message.usage, "input_tokens", 0))
        tokens_out = int(getattr(message.usage, "output_tokens", 0))
        # Conservative Sonnet-class estimate ($3/M in, $15/M out)
        cost_usd = (tokens_in * 3.0 + tokens_out * 15.0) / 1_000_000.0
        return LLMResponse(
            content=content,
            parsed=None,
            model=self._model_name,
            prompt_version=request.prompt_version,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=round(cost_usd, 6),
            latency_ms=round(latency_ms, 2),
            cache_key=cache_key,
        )

    def complete_structured(self, request: LLMRequest, schema: type[T]) -> tuple[T, LLMResponse]:
        """Parse JSON response text and validate against ``schema``."""
        response = self.complete(request)
        payload = json.loads(response.content)
        model_obj = schema.model_validate(payload)
        return model_obj, response.model_copy(update={"parsed": payload})
