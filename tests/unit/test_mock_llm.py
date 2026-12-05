"""Unit tests for pluggable LLM interface and deterministic MockLLMAdapter."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import BaseModel, ValidationError

from healtriage.config import HealTriageSettings
from healtriage.llm import (
    AnthropicLLMAdapter,
    LLMRequest,
    MockBehavior,
    MockFixtureEntry,
    MockLLMAdapter,
    OllamaLLMAdapter,
    compute_prompt_hash,
    create_llm_adapter,
)
from healtriage.models import LLMProvider


class _HealCandidate(BaseModel):
    proposed_locator: str
    confidence: float
    rationale: str


def test_prompt_hash_is_deterministic_and_sensitive_to_version_and_input() -> None:
    h1 = compute_prompt_hash("heal_v1", "button login", "system")
    h2 = compute_prompt_hash("heal_v1", "button login", "system")
    h3 = compute_prompt_hash("heal_v2", "button login", "system")
    assert h1 == h2
    assert h1 != h3
    assert len(h1) == 64


def test_mock_adapter_fixture_lookup_correct_and_wrong_modes(tmp_path: Path) -> None:
    req = LLMRequest(
        prompt_version="heal_v1",
        system_prompt="Return JSON",
        user_prompt="Find login button",
    )
    key = compute_prompt_hash(req.prompt_version, req.user_prompt, req.system_prompt)
    fixture_file = tmp_path / "fixtures.json"
    fixture_file.write_text(
        json.dumps(
            {
                "fixtures": [
                    {
                        "key": key,
                        "prompt_version": "heal_v1",
                        "response": {
                            "proposed_locator": "role=button[name='Login']",
                            "confidence": 0.94,
                            "rationale": "Exact accessible role match",
                        },
                        "wrong_response": {
                            "proposed_locator": "#wrong-button",
                            "confidence": 0.99,
                            "rationale": "Bad target for gate rejection test",
                        },
                        "plausible_wrong_response": {
                            "proposed_locator": "#decoy-btn-0",
                            "confidence": 0.99,
                            "rationale": "Plausible real decoy target",
                        },
                        "tokens_in": 110,
                        "tokens_out": 35,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    correct_adapter = MockLLMAdapter.from_fixture_file(fixture_file, behavior=MockBehavior.CORRECT)
    parsed, resp = correct_adapter.complete_structured(req, _HealCandidate)
    assert parsed.proposed_locator == "role=button[name='Login']"
    assert resp.cost_usd == 0.0
    assert resp.tokens_in == 110

    wrong_adapter = MockLLMAdapter.from_fixture_file(fixture_file, behavior=MockBehavior.WRONG)
    wrong_parsed, _ = wrong_adapter.complete_structured(req, _HealCandidate)
    assert wrong_parsed.proposed_locator == "#wrong-button"

    plausible_adapter = MockLLMAdapter.from_fixture_file(
        fixture_file, behavior=MockBehavior.PLAUSIBLE_WRONG
    )
    plausible_parsed, _ = plausible_adapter.complete_structured(req, _HealCandidate)
    assert plausible_parsed.proposed_locator == "#decoy-btn-0"


def test_mock_adapter_malformed_and_fixture_only_and_wrong_rate() -> None:
    req = LLMRequest(prompt_version="triage_v1", user_prompt="Unknown prompt")

    malformed = MockLLMAdapter(behavior=MockBehavior.MALFORMED)
    with pytest.raises(json.JSONDecodeError):
        malformed.complete_structured(req, _HealCandidate)

    strict = MockLLMAdapter(behavior=MockBehavior.FIXTURE_ONLY)
    with pytest.raises(KeyError):
        strict.complete(req)

    # wrong_rate=1.0 deterministically emits wrong suggestion on fallback
    faulty = MockLLMAdapter(behavior=MockBehavior.CORRECT, wrong_rate=1.0, seed=1)
    bad_candidate, _ = faulty.complete_structured(req, _HealCandidate)
    assert bad_candidate.proposed_locator == "#wrong-simulated-target"

    # Register fixture dynamically and verify schema rejection on incomplete data
    strict.register_fixture(
        MockFixtureEntry(
            key=compute_prompt_hash("triage_v1", "Unknown prompt"),
            prompt_version="triage_v1",
            response={"bad_field": 1},
        )
    )
    with pytest.raises(ValidationError):
        strict.complete_structured(req, _HealCandidate)

    with pytest.raises(ValueError, match="wrong_rate"):
        MockLLMAdapter(wrong_rate=1.5)


def test_create_llm_adapter_factory_providers(tmp_path: Path) -> None:
    mock_settings = HealTriageSettings(llm_provider=LLMProvider.MOCK)
    mock_adapter = create_llm_adapter(mock_settings, fixtures_path=tmp_path / "missing.json")
    assert mock_adapter.provider_name == "mock"
    assert mock_adapter.model_name == "mock-llm-v1"

    anth_settings = HealTriageSettings(llm_provider=LLMProvider.ANTHROPIC)
    anth_adapter = create_llm_adapter(anth_settings)
    assert isinstance(anth_adapter, AnthropicLLMAdapter)
    assert anth_adapter.provider_name == "anthropic"
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY"):
        anth_adapter.complete(LLMRequest(prompt_version="v1", user_prompt="hi"))

    ollama_settings = HealTriageSettings(llm_provider=LLMProvider.OLLAMA)
    ollama_adapter = create_llm_adapter(ollama_settings)
    assert isinstance(ollama_adapter, OllamaLLMAdapter)
    assert ollama_adapter.provider_name == "ollama"
    assert ollama_adapter.model_name == "llama3.2"
