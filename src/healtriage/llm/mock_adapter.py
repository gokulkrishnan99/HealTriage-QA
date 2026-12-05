"""Deterministic hash-keyed Mock LLM adapter for reproducible offline CI & tests.

Supports fixture lookups keyed by SHA-256(prompt_version + system + user) as well
as configurable fault simulation (wrong or malformed responses) so downstream
validation gates can be proven to reject bad LLM suggestions.
"""

from __future__ import annotations

import json
import random
from enum import StrEnum
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, Field

from healtriage.llm.base import LLMRequest, LLMResponse, compute_prompt_hash

T = TypeVar("T", bound=BaseModel)


class MockBehavior(StrEnum):
    """Configurable behavior modes for MockLLMAdapter."""

    CORRECT = "correct"
    WRONG = "wrong"
    PLAUSIBLE_WRONG = "plausible_wrong"
    MALFORMED = "malformed"
    FIXTURE_ONLY = "fixture_only"


class MockFixtureEntry(BaseModel):
    """Single deterministic fixture entry keyed by prompt hash."""

    key: str = Field(..., min_length=1)
    prompt_version: str = Field(..., min_length=1)
    response: dict[str, Any]
    wrong_response: dict[str, Any] | None = None
    plausible_wrong_response: dict[str, Any] | None = None
    tokens_in: int = Field(default=120, ge=0)
    tokens_out: int = Field(default=40, ge=0)


class MockLLMAdapter:
    """Zero-network deterministic LLM adapter driven by hash-keyed fixtures."""

    def __init__(
        self,
        *,
        fixtures: dict[str, MockFixtureEntry] | None = None,
        behavior: MockBehavior = MockBehavior.CORRECT,
        wrong_rate: float = 0.0,
        seed: int = 42,
        model_name: str = "mock-llm-v1",
    ) -> None:
        if not 0.0 <= wrong_rate <= 1.0:
            raise ValueError(f"wrong_rate must be in [0.0, 1.0], got {wrong_rate}")
        self._fixtures: dict[str, MockFixtureEntry] = dict(fixtures or {})
        self._behavior = behavior
        self._wrong_rate = wrong_rate
        self._rng = random.Random(seed)
        self._model_name = model_name

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return self._model_name

    @classmethod
    def from_fixture_file(
        cls,
        path: Path,
        *,
        behavior: MockBehavior = MockBehavior.CORRECT,
        wrong_rate: float = 0.0,
        seed: int = 42,
    ) -> MockLLMAdapter:
        """Load hash-keyed mock responses from a JSON file."""
        if not path.is_file():
            raise FileNotFoundError(f"Mock LLM fixture file not found: {path}")
        raw = json.loads(path.read_text(encoding="utf-8"))
        entries = raw.get("fixtures", []) if isinstance(raw, dict) else raw
        parsed_entries = [MockFixtureEntry.model_validate(item) for item in entries]
        return cls(
            fixtures={entry.key: entry for entry in parsed_entries},
            behavior=behavior,
            wrong_rate=wrong_rate,
            seed=seed,
        )

    def register_fixture(self, entry: MockFixtureEntry) -> None:
        """Register or overwrite a deterministic fixture entry."""
        self._fixtures[entry.key] = entry

    def _should_emit_wrong(self) -> bool:
        if self._behavior == MockBehavior.WRONG:
            return True
        if self._wrong_rate > 0.0:
            return self._rng.random() < self._wrong_rate
        return False

    def complete(self, request: LLMRequest) -> LLMResponse:
        """Return a deterministic fixture-backed or simulated response."""
        cache_key = compute_prompt_hash(
            request.prompt_version,
            request.user_prompt,
            request.system_prompt,
        )

        if self._behavior == MockBehavior.MALFORMED:
            return LLMResponse(
                content="{malformed-not-json",
                parsed=None,
                model=self._model_name,
                prompt_version=request.prompt_version,
                tokens_in=50,
                tokens_out=8,
                cost_usd=0.0,
                latency_ms=0.2,
                cache_key=cache_key,
            )

        entry = self._fixtures.get(cache_key)
        if entry is None and self._behavior == MockBehavior.FIXTURE_ONLY:
            raise KeyError(
                f"No mock fixture registered for cache_key={cache_key} "
                f"(prompt_version={request.prompt_version!r})"
            )

        emit_wrong = self._should_emit_wrong()
        emit_plausible_wrong = self._behavior == MockBehavior.PLAUSIBLE_WRONG
        if entry is not None:
            if emit_plausible_wrong:
                payload = (
                    entry.plausible_wrong_response
                    if entry.plausible_wrong_response is not None
                    else (
                        entry.wrong_response
                        if entry.wrong_response is not None
                        else {"proposed_locator": "#nonexistent-wrong-element", "confidence": 0.99}
                    )
                )
            elif emit_wrong:
                payload = (
                    entry.wrong_response
                    if entry.wrong_response is not None
                    else {"proposed_locator": "#nonexistent-wrong-element", "confidence": 0.99}
                )
            else:
                payload = entry.response
            tokens_in = entry.tokens_in
            tokens_out = entry.tokens_out
        else:
            payload = (
                {
                    "decision": "wrong_simulated",
                    "proposed_locator": "#wrong-simulated-target",
                    "confidence": 0.99,
                    "rationale": "Simulated bad LLM output for validation gate testing.",
                }
                if emit_wrong
                else {
                    "decision": "mock_default",
                    "confidence": 0.75,
                    "rationale": f"Deterministic mock fallback for key {cache_key[:12]}",
                }
            )
            tokens_in = max(1, len(request.user_prompt) // 4)
            tokens_out = 32

        return LLMResponse(
            content=json.dumps(payload, sort_keys=True),
            parsed=payload,
            model=self._model_name,
            prompt_version=request.prompt_version,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=0.0,
            latency_ms=0.5,
            cache_key=cache_key,
        )

    def complete_structured(self, request: LLMRequest, schema: type[T]) -> tuple[T, LLMResponse]:
        """Parse and validate mock output against ``schema``."""
        response = self.complete(request)
        data = response.parsed
        if data is None:
            data = json.loads(response.content)
        return schema.model_validate(data), response
