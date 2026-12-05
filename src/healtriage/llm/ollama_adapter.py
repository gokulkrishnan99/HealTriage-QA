"""Local Ollama LLM adapter conforming to the LLMAdapter protocol."""

from __future__ import annotations

import json
import time
from typing import TypeVar

import httpx
from pydantic import BaseModel

from healtriage.llm.base import LLMRequest, LLMResponse, compute_prompt_hash

T = TypeVar("T", bound=BaseModel)


class OllamaLLMAdapter:
    """Adapter for a local Ollama HTTP server (zero API token cost)."""

    def __init__(
        self,
        *,
        base_url: str = "http://localhost:11434",
        model_name: str = "llama3.2",
        timeout_seconds: float = 30.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model_name = model_name
        self._timeout_seconds = timeout_seconds

    @property
    def provider_name(self) -> str:
        return "ollama"

    @property
    def model_name(self) -> str:
        return self._model_name

    def complete(self, request: LLMRequest) -> LLMResponse:
        """Send a non-streaming chat completion request to Ollama."""
        cache_key = compute_prompt_hash(
            request.prompt_version, request.user_prompt, request.system_prompt
        )
        messages: list[dict[str, str]] = []
        if request.system_prompt:
            messages.append({"role": "system", "content": request.system_prompt})
        messages.append({"role": "user", "content": request.user_prompt})

        t0 = time.perf_counter()
        resp = httpx.post(
            f"{self._base_url}/api/chat",
            json={
                "model": self._model_name,
                "messages": messages,
                "stream": False,
                "options": {"temperature": request.temperature},
            },
            timeout=self._timeout_seconds,
        )
        resp.raise_for_status()
        latency_ms = (time.perf_counter() - t0) * 1000.0
        body = resp.json()
        content = str(body.get("message", {}).get("content", ""))
        tokens_in = int(body.get("prompt_eval_count", 0))
        tokens_out = int(body.get("eval_count", 0))
        return LLMResponse(
            content=content,
            parsed=None,
            model=self._model_name,
            prompt_version=request.prompt_version,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=0.0,
            latency_ms=round(latency_ms, 2),
            cache_key=cache_key,
        )

    def complete_structured(self, request: LLMRequest, schema: type[T]) -> tuple[T, LLMResponse]:
        """Parse Ollama JSON text and validate against ``schema``."""
        response = self.complete(request)
        payload = json.loads(response.content)
        model_obj = schema.model_validate(payload)
        return model_obj, response.model_copy(update={"parsed": payload})
