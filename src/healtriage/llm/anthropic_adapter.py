"""Anthropic Claude LLM adapter with model verification and hard cost cap."""

from __future__ import annotations

import json
import os
import time
from typing import Any, TypeVar

from pydantic import BaseModel

from healtriage.llm.base import LLMRequest, LLMResponse, compute_prompt_hash

T = TypeVar("T", bound=BaseModel)


class CostCapExceededError(RuntimeError):
    """Raised cleanly when cumulative Anthropic API spend exceeds ``HEALTRIAGE_MAX_COST_USD``."""


def estimate_anthropic_cost_usd(model_name: str, tokens_in: int, tokens_out: int) -> float:
    """Estimate USD spend from token usage based on Anthropic model family rates."""
    lower = model_name.lower()
    if "haiku" in lower:
        in_per_m, out_per_m = 0.80, 4.00
    elif "opus" in lower:
        in_per_m, out_per_m = 15.00, 75.00
    else:
        in_per_m, out_per_m = 3.00, 15.00
    return (tokens_in * in_per_m + tokens_out * out_per_m) / 1_000_000.0


class AnthropicLLMAdapter:
    """Adapter for Anthropic Messages API with strict budget tracking and model ping."""

    def __init__(
        self,
        *,
        model_name: str = "claude-3-5-haiku-latest",
        api_key: str | None = None,
        max_cost_usd: float = 5.00,
    ) -> None:
        self._model_name = model_name
        self._api_key = api_key
        self._max_cost_usd = max_cost_usd
        self.total_tokens_in: int = 0
        self.total_tokens_out: int = 0
        self.total_cost_usd: float = 0.0
        self.call_count: int = 0
        self._verified_model: str | None = None

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def max_cost_usd(self) -> float:
        return self._max_cost_usd

    def _resolve_api_key(self) -> str:
        key = self._api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not key.strip():
            raise RuntimeError(
                "ANTHROPIC_API_KEY is not set; set it in .env or switch "
                "HEALTRIAGE_LLM_PROVIDER=mock."
            )
        return key

    def _build_client(self) -> Any:
        import anthropic

        return anthropic.Anthropic(api_key=self._resolve_api_key())

    def verify_model(self, *, client: Any | None = None) -> str:
        """Verify ``model_name`` against Anthropic and fail loudly on invalid IDs."""
        api_client = client or self._build_client()
        try:
            if hasattr(api_client, "models") and hasattr(api_client.models, "retrieve"):
                info = api_client.models.retrieve(self._model_name)
                resolved = str(getattr(info, "id", "") or self._model_name)
                if not resolved:
                    raise RuntimeError(f"Empty model ID returned for {self._model_name!r}")
                self._verified_model = resolved
                return resolved
            # Fallback 1-token ping if client mock/wrapper lacks models.retrieve
            ping = api_client.messages.create(
                model=self._model_name,
                max_tokens=1,
                temperature=0.0,
                messages=[{"role": "user", "content": "ping"}],
            )
            in_tok = int(getattr(getattr(ping, "usage", None), "input_tokens", 0))
            out_tok = int(getattr(getattr(ping, "usage", None), "output_tokens", 0))
            self.total_tokens_in += in_tok
            self.total_tokens_out += out_tok
            self.total_cost_usd += estimate_anthropic_cost_usd(self._model_name, in_tok, out_tok)
            resolved = str(getattr(ping, "model", "") or self._model_name)
            self._verified_model = resolved
            return resolved
        except Exception as exc:
            raise RuntimeError(
                f"Anthropic model verification failed loudly for model={self._model_name!r}: {exc}"
            ) from exc

    def _check_budget_before_call(self) -> None:
        if self.total_cost_usd >= self._max_cost_usd:
            raise CostCapExceededError(
                f"Hard cost cap reached before call: spent=${self.total_cost_usd:.4f} "
                f">= cap=${self._max_cost_usd:.4f}"
            )

    def complete(self, request: LLMRequest, *, client: Any | None = None) -> LLMResponse:
        """Send a request to Anthropic Messages API at ``temperature=0`` within cost cap."""
        self._check_budget_before_call()
        api_client = client or self._build_client()
        cache_key = compute_prompt_hash(
            request.prompt_version, request.user_prompt, request.system_prompt
        )
        t0 = time.perf_counter()
        message = api_client.messages.create(
            model=self._model_name,
            max_tokens=request.max_tokens,
            temperature=0.0,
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
        usage = getattr(message, "usage", None)
        tokens_in = int(getattr(usage, "input_tokens", 0))
        tokens_out = int(getattr(usage, "output_tokens", 0))
        cost_usd = estimate_anthropic_cost_usd(self._model_name, tokens_in, tokens_out)

        self.total_tokens_in += tokens_in
        self.total_tokens_out += tokens_out
        self.total_cost_usd = round(self.total_cost_usd + cost_usd, 6)
        self.call_count += 1
        if self.total_cost_usd > self._max_cost_usd:
            raise CostCapExceededError(
                f"Hard cost cap exceeded: spent=${self.total_cost_usd:.4f} "
                f"> cap=${self._max_cost_usd:.4f}"
            )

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

    def complete_structured(
        self,
        request: LLMRequest,
        schema: type[T],
        *,
        client: Any | None = None,
    ) -> tuple[T, LLMResponse]:
        """Parse JSON response text and validate against ``schema``."""
        response = self.complete(request, client=client)
        payload = json.loads(response.content)
        model_obj = schema.model_validate(payload)
        return model_obj, response.model_copy(update={"parsed": payload})
