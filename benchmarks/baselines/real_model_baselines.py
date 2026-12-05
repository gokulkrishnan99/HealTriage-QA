"""Real-model benchmark runner with model verification, redaction, and hard cost cap."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from benchmarks.baselines.healing_baselines import run_healing_baseline
from benchmarks.datasets.healing_full_cases import get_full_healing_cases
from benchmarks.datasets.healing_hard_decoy_cases import get_hard_decoy_healing_cases
from benchmarks.datasets.triage_cases import get_triage_benchmark_cases
from benchmarks.datasets.triage_kafka_cases import (
    get_kafka_replay_envelopes,
    get_kafka_triage_cases,
)
from benchmarks.metrics import compute_calibration_ece, compute_classification_metrics, wilson_ci
from healtriage.agents.healing import RankingMode
from healtriage.agents.kafka_plugin import KafkaEventEvidenceProvider
from healtriage.agents.triage import FailureTriageAgent
from healtriage.config import HealTriageSettings
from healtriage.llm.anthropic_adapter import AnthropicLLMAdapter, CostCapExceededError


def load_dotenv_api_key(env_path: Path) -> str | None:
    """Safely read ANTHROPIC_API_KEY from environment or .env without printing or logging it."""
    env_val = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if env_val:
        return env_val
    if not env_path.is_file():
        return None
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if k.strip() == "ANTHROPIC_API_KEY":
            cleaned = v.strip().strip('"').strip("'")
            if cleaned and "your-" not in cleaned.lower() and not cleaned.startswith("sk-ant-..."):
                return cleaned
    return None


def _run_triage_heldout_with_cap(
    records: list[Any],
    *,
    agent: FailureTriageAgent,
    labels: list[str],
) -> tuple[dict[str, Any], bool]:
    y_true: list[str] = []
    y_pred: list[str] = []
    confs: list[float] = []
    correct_flags: list[bool] = []
    latencies: list[float] = []
    costs: list[float] = []
    tokens_in = 0
    tokens_out = 0
    llm_routed = 0
    partial = False

    for rec in records:
        try:
            res = agent.triage(rec.triage_input)
        except CostCapExceededError:
            partial = True
            break
        if res.used_llm:
            llm_routed += 1
        pred = res.category.value
        truth = rec.expected_category.value
        y_true.append(truth)
        y_pred.append(pred)
        confs.append(res.confidence)
        correct_flags.append(pred == truth)
        latencies.append(res.explainability.latency_ms)
        costs.append(res.explainability.cost_usd)
        tokens_in += res.explainability.tokens_in
        tokens_out += res.explainability.tokens_out

    n = len(y_true)
    cls_metrics = compute_classification_metrics(y_true, y_pred, labels=labels) if n else None
    ece, _ = compute_calibration_ece(confs, correct_flags) if n else (0.0, [])
    k_ok = sum(1 for flag in correct_flags if flag)
    lo, hi = wilson_ci(k_ok, n)
    return {
        "n": n,
        "target_n": len(records),
        "partial": partial or n < len(records),
        "accuracy": cls_metrics.accuracy if cls_metrics else 0.0,
        "accuracy_ci_95": (round(lo, 4), round(hi, 4)),
        "macro_f1": cls_metrics.macro_f1 if cls_metrics else 0.0,
        "ece": ece,
        "llm_routed": llm_routed,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "total_cost_usd": round(sum(costs), 6),
        "avg_cost_usd": round(sum(costs) / max(1, n), 6),
        "avg_latency_ms": round(sum(latencies) / max(1, n), 2),
    }, partial


def run_real_model_benchmarks(
    *,
    repo_root: Path,
    model_name: str = "claude-3-5-haiku-latest",
    max_cost_usd: float | None = None,
    adapter: AnthropicLLMAdapter | None = None,
) -> dict[str, Any]:
    """Run opt-in real Anthropic evaluations within a strict USD cost cap."""
    settings = HealTriageSettings.from_env()
    cap_usd = max_cost_usd if max_cost_usd is not None else settings.max_cost_usd

    if adapter is None:
        api_key = load_dotenv_api_key(repo_root / ".env")
        if not api_key:
            return {
                "skipped": True,
                "reason": "ANTHROPIC_API_KEY missing in environment/.env; skipping real-model run.",
            }
        real_adapter = AnthropicLLMAdapter(
            model_name=model_name,
            api_key=api_key,
            max_cost_usd=cap_usd,
        )
    else:
        real_adapter = adapter

    # Fail loudly on bad model ID before spending benchmark budget; never fallback to mock
    verified_model = real_adapter.verify_model()

    prompts_dir = repo_root / "prompts"
    pages_dir = repo_root / "benchmarks" / "fixtures" / "pages"
    events_file = repo_root / "benchmarks" / "fixtures" / "events" / "simulated_order_events.json"

    from healtriage.agents.event_plugin import SimulatedEventEvidenceProvider
    from healtriage.models import FailureCategory

    labels = [cat.value for cat in FailureCategory]
    partial = False
    out: dict[str, Any] = {
        "skipped": False,
        "provider": "anthropic",
        "model_id": verified_model,
        "temperature": 0.0,
        "prompt_versions": {"triage": "triage_v1", "heal": "heal_v1"},
        "max_cost_usd": cap_usd,
        "run_date_utc": datetime.now(UTC).isoformat(),
        "partial": False,
    }

    # (a1) 35 held-out triage cases
    triage_heldout = [c for c in get_triage_benchmark_cases() if c.split == "held_out"]
    triage_agent = FailureTriageAgent(
        llm=real_adapter,
        knowledge_store=None,
        event_provider=SimulatedEventEvidenceProvider(events_file),
        prompts_dir=prompts_dir,
        rules_only=False,
    )
    triage_res, hit_cap = _run_triage_heldout_with_cap(
        triage_heldout, agent=triage_agent, labels=labels
    )
    out["triage_heldout"] = triage_res
    partial = partial or hit_cap

    # (a2) 10 replayed-Kafka triage cases
    if not partial:
        kafka_cases = get_kafka_triage_cases()
        kafka_agent = FailureTriageAgent(
            llm=real_adapter,
            knowledge_store=None,
            event_provider=KafkaEventEvidenceProvider(envelopes=get_kafka_replay_envelopes()),
            prompts_dir=prompts_dir,
            rules_only=False,
        )
        kafka_res, hit_cap = _run_triage_heldout_with_cap(
            kafka_cases, agent=kafka_agent, labels=labels
        )
        out["triage_kafka_replay"] = kafka_res
        partial = partial or hit_cap

    # (b) 84 held-out healing replay cases (full pipeline with real LLM rerank)
    if not partial:
        try:
            heal_cases = get_full_healing_cases()
            heal_sum = run_healing_baseline(
                heal_cases,
                pages_dir=pages_dir,
                prompts_dir=prompts_dir,
                baseline_name="rules_llm_anthropic",
                provider="anthropic",
                ranking_mode=RankingMode.FULL_PIPELINE,
                llm=real_adapter,
                confidence_threshold=0.85,
                split_filter="held_out",
            )
            gate_rej = sum(1 for o in heal_sum.outcomes if len(o.failed_gates) > 0)
            out["healing_heldout"] = {
                "n": heal_sum.total_cases,
                "valid_sanity": heal_sum.valid_sanity_cases,
                "heal_rate": heal_sum.heal_success_rate,
                "heal_ci_95": heal_sum.heal_ci_95,
                "false_heal_rate": heal_sum.false_heal_rate,
                "false_heal_ci_95": heal_sum.false_heal_ci_95,
                "abstention_rate": heal_sum.abstention_rate,
                "ece": heal_sum.heal_ece,
                "gate_rejected_count": gate_rej,
                "avg_latency_ms": heal_sum.avg_latency_ms,
                "avg_cost_usd": heal_sum.avg_cost_usd,
            }
        except CostCapExceededError:
            partial = True

    # (c) Hard-decoy slice if budget remains
    if not partial and real_adapter.total_cost_usd < cap_usd:
        try:
            hd_cases = get_hard_decoy_healing_cases()
            hd_sum = run_healing_baseline(
                hd_cases,
                pages_dir=pages_dir,
                prompts_dir=prompts_dir,
                baseline_name="hard_decoy_anthropic",
                provider="anthropic",
                ranking_mode=RankingMode.FULL_PIPELINE,
                llm=real_adapter,
                confidence_threshold=0.85,
            )
            out["hard_decoys"] = {
                "n": hd_sum.total_cases,
                "heal_rate": hd_sum.heal_success_rate,
                "heal_ci_95": hd_sum.heal_ci_95,
                "false_heal_rate": hd_sum.false_heal_rate,
                "abstention_rate": hd_sum.abstention_rate,
            }
        except CostCapExceededError:
            partial = True

    out["partial"] = partial
    out["total_tokens_in"] = real_adapter.total_tokens_in
    out["total_tokens_out"] = real_adapter.total_tokens_out
    out["total_cost_usd"] = round(real_adapter.total_cost_usd, 6)
    return out
