"""Unit tests for real-model cost cap, model verification, and paraphrased Q&A slice."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from benchmarks.baselines.qa_baselines import count_router_template_matches
from benchmarks.baselines.real_model_baselines import run_real_model_benchmarks
from benchmarks.datasets.qa_cases import get_qa_benchmark_cases
from benchmarks.datasets.qa_paraphrased_cases import get_qa_paraphrased_cases

from healtriage.config import HealTriageSettings
from healtriage.llm.anthropic_adapter import (
    AnthropicLLMAdapter,
    CostCapExceededError,
    estimate_anthropic_cost_usd,
)
from healtriage.llm.base import LLMRequest

REPO_ROOT = Path(__file__).resolve().parents[2]


class _FakeModelsAPI:
    def __init__(self, valid_ids: set[str]) -> None:
        self._valid = valid_ids

    def retrieve(self, model_id: str) -> Any:
        if model_id not in self._valid:
            raise ValueError(f"404 model not found: {model_id}")
        return SimpleNamespace(id=model_id)


class _FakeMessagesAPI:
    def create(self, **kwargs: Any) -> Any:
        # Force deterministic triage-style JSON content using non-trivial usage
        return SimpleNamespace(
            model=kwargs["model"],
            content=[
                SimpleNamespace(
                    type="text",
                    text=json.dumps(
                        {
                            "category": "backend",
                            "confidence": 0.9,
                            "rationale": "Simulated API response",
                            "recommended_action": "Inspect logs",
                        }
                    ),
                )
            ],
            usage=SimpleNamespace(input_tokens=100_000, output_tokens=50_000),
        )


class _FakeAnthropicClient:
    def __init__(self, valid_ids: set[str]) -> None:
        self.models = _FakeModelsAPI(valid_ids)
        self.messages = _FakeMessagesAPI()


def test_max_cost_usd_config_and_loud_model_verification() -> None:
    default_s = HealTriageSettings.from_env({})
    assert default_s.max_cost_usd == 5.0

    custom_s = HealTriageSettings.from_env({"HEALTRIAGE_MAX_COST_USD": "1.25"})
    assert custom_s.max_cost_usd == 1.25

    adapter = AnthropicLLMAdapter(
        model_name="claude-3-5-haiku-latest",
        api_key="test-placeholder",
        max_cost_usd=0.25,
    )
    client = _FakeAnthropicClient({"claude-3-5-haiku-latest"})
    assert adapter.verify_model(client=client) == "claude-3-5-haiku-latest"

    bad_adapter = AnthropicLLMAdapter(
        model_name="claude-nonexistent-99",
        api_key="test-placeholder",
        max_cost_usd=1.0,
    )
    with pytest.raises(RuntimeError, match="verification failed loudly"):
        bad_adapter.verify_model(client=client)


def test_hard_cost_cap_aborts_and_reports_partial(tmp_path: Path, monkeypatch: Any) -> None:
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    # 1. Missing key skips cleanly without falling back or crashing
    skipped = run_real_model_benchmarks(repo_root=tmp_path)
    assert skipped["skipped"] is True

    # 2. Cost cap exceeded raises CostCapExceededError at API boundary
    adapter = AnthropicLLMAdapter(
        model_name="claude-3-5-haiku-latest",
        api_key="test-placeholder",
        max_cost_usd=0.10,
    )
    fake_client = _FakeAnthropicClient({"claude-3-5-haiku-latest"})
    req = LLMRequest(prompt_version="triage_v1", system_prompt="sys", user_prompt="usr")
    est = estimate_anthropic_cost_usd("claude-3-5-haiku-latest", 100_000, 50_000)
    assert est == pytest.approx(0.28, abs=1e-4)

    with pytest.raises(CostCapExceededError, match="Hard cost cap exceeded"):
        adapter.complete(req, client=fake_client)
    assert adapter.total_tokens_in == 100_000
    assert adapter.total_tokens_out == 50_000
    assert adapter.total_cost_usd > 0.10

    # 3. Full runner catches CostCapExceededError cleanly and returns partial=True
    class _BudgetedFakeAdapter(AnthropicLLMAdapter):
        def _build_client(self) -> Any:
            return fake_client

    tiny_adapter = _BudgetedFakeAdapter(
        model_name="claude-3-5-haiku-latest",
        api_key="test-placeholder",
        max_cost_usd=0.05,
    )
    partial_res = run_real_model_benchmarks(
        repo_root=REPO_ROOT,
        model_name="claude-3-5-haiku-latest",
        max_cost_usd=0.05,
        adapter=tiny_adapter,
    )
    assert partial_res["skipped"] is False
    assert partial_res["partial"] is True
    assert partial_res["triage_heldout"]["partial"] is True
    assert partial_res["triage_heldout"]["n"] < 35


def test_qa_paraphrased_slice_and_template_match_count() -> None:
    std_cases = get_qa_benchmark_cases()
    para_cases = get_qa_paraphrased_cases()

    assert count_router_template_matches(std_cases) == len(std_cases)
    assert len(para_cases) == 16
    assert sum(1 for c in para_cases if not c.expected_abstain) == 12
    assert sum(1 for c in para_cases if c.expected_abstain) == 4
