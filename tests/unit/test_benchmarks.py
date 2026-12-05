"""Unit tests for evaluation harness metrics, storage, datasets, and report generation."""

from __future__ import annotations

from pathlib import Path

import pytest
from benchmarks.baselines.triage_baselines import (
    build_triage_mock_adapter,
    run_majority_class_triage_baseline,
    run_rules_llm_triage_baseline,
    run_rules_only_triage_baseline,
)
from benchmarks.datasets.healing_full_cases import get_full_healing_cases
from benchmarks.datasets.healing_hard_decoy_cases import get_hard_decoy_healing_cases
from benchmarks.datasets.healing_paired_cases import get_paired_healing_cases
from benchmarks.datasets.healing_seed_cases import get_seed_healing_cases
from benchmarks.datasets.triage_cases import get_triage_benchmark_cases
from benchmarks.metrics import (
    compute_calibration_ece,
    compute_classification_metrics,
    compute_healing_ece,
    compute_healing_metrics,
    compute_healing_slices,
    compute_split_composition,
    compute_threshold_sweep,
    format_rate_with_ci,
    wilson_ci,
)
from benchmarks.report import (
    render_healing_calibration_table,
    render_healing_slices_markdown,
    render_readme_benchmark_table,
    render_threshold_sweep_table,
    update_readme_results,
)
from benchmarks.schemas import BaselineSummary, HealingCaseOutcome
from benchmarks.storage import BenchmarkStore

from healtriage.models import FailureCategory, MutationType

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_seed_healing_dataset_covers_all_seven_mutation_types() -> None:
    cases = get_seed_healing_cases()
    assert len(cases) == 21
    counts = {m: 0 for m in MutationType}
    for case in cases:
        counts[case.mutation_type] += 1
    assert all(count == 3 for count in counts.values())


def test_healing_metrics_and_threshold_sweep() -> None:
    outcomes = [
        HealingCaseOutcome(
            case_id="c1",
            mutation_type=MutationType.ID_RENAME,
            sanity_valid=True,
            healed=True,
            false_heal=False,
            abstained=False,
            confidence=0.92,
            latency_ms=10.0,
        ),
        HealingCaseOutcome(
            case_id="c2",
            mutation_type=MutationType.CLASS_CHANGE,
            sanity_valid=True,
            healed=False,
            false_heal=True,
            abstained=False,
            confidence=0.65,
            latency_ms=20.0,
        ),
        HealingCaseOutcome(
            case_id="c3",
            mutation_type=MutationType.TAG_REPLACED,
            sanity_valid=True,
            healed=False,
            false_heal=False,
            abstained=True,
            confidence=0.40,
            latency_ms=15.0,
        ),
    ]
    agg = compute_healing_metrics(outcomes)
    assert agg["total_cases"] == 3
    assert agg["heal_success_rate"] == pytest.approx(1 / 3, abs=0.001)
    assert agg["false_heal_rate"] == pytest.approx(1 / 3, abs=0.001)
    assert agg["abstention_rate"] == pytest.approx(1 / 3, abs=0.001)

    sweep = compute_threshold_sweep(outcomes)
    assert len(sweep) == 10
    at_050 = next(p for p in sweep if p.threshold == 0.50)
    at_085 = next(p for p in sweep if p.threshold == 0.85)
    assert at_050.false_heal_rate > 0.0
    assert at_085.false_heal_rate == 0.0
    assert at_085.heal_success_rate == pytest.approx(1 / 3, abs=0.001)
    assert at_085.abstention_rate == pytest.approx(2 / 3, abs=0.001)


def test_classification_metrics_and_confusion_matrix() -> None:
    y_true = ["locator", "locator", "backend", "flaky"]
    y_pred = ["locator", "backend", "backend", "flaky"]
    metrics = compute_classification_metrics(y_true, y_pred, labels=["locator", "backend", "flaky"])
    assert metrics.total == 4
    assert metrics.accuracy == 0.75
    assert metrics.confusion_matrix == [
        [1, 1, 0],
        [0, 1, 0],
        [0, 0, 1],
    ]
    assert metrics.macro_f1 > 0.7

    with pytest.raises(ValueError, match="lengths must match"):
        compute_classification_metrics(["a"], ["a", "b"])


def test_benchmark_store_and_readme_report(tmp_path: Path) -> None:
    store = BenchmarkStore(
        results_dir=tmp_path / "results",
        db_path=tmp_path / "benchmarks.db",
    )
    outcomes = [
        HealingCaseOutcome(
            case_id="c1",
            mutation_type=MutationType.ID_RENAME,
            sanity_valid=True,
            healed=False,
            false_heal=False,
            abstained=True,
            confidence=0.0,
            latency_ms=4.5,
        )
    ]
    summary = BaselineSummary(
        run_id="run-001",
        baseline_name="no_ai_retry",
        provider="none",
        total_cases=1,
        valid_sanity_cases=1,
        heal_success_rate=0.0,
        false_heal_rate=0.0,
        abstention_rate=1.0,
        avg_latency_ms=4.5,
        avg_cost_usd=0.0,
        threshold_sweep=compute_threshold_sweep(outcomes),
        outcomes=outcomes,
    )
    saved = store.save(summary)
    assert saved.is_file()
    loaded = store.load_latest()
    assert "no_ai_retry:none" in loaded

    table = render_readme_benchmark_table(loaded)
    assert "**No-AI Retry (Heal Floor)**" in table
    assert "0.0% (1/1 valid)" in table
    assert "| **No-AI Retry (Heal Floor)** | n/a |" in table
    assert "| n/a |" in table
    assert "**Rules + Mock LLM (Pipeline Validation)** | not yet measured" in table

    sweep_md = render_threshold_sweep_table(summary)
    assert "| 0.85 |" in sweep_md

    readme = tmp_path / "README.md"
    readme.write_text(
        "Header\n<!-- BENCHMARK_TABLE_START -->\nold\n<!-- BENCHMARK_TABLE_END -->\nFooter\n",
        encoding="utf-8",
    )
    update_readme_results(readme, loaded)
    updated_text = readme.read_text(encoding="utf-8")
    assert "0.0% (1/1 valid)" in updated_text
    assert "not yet measured" in updated_text


def test_calibration_ece_and_triage_dataset_splits() -> None:
    ece, bins = compute_calibration_ece([0.9, 0.9, 0.2], [True, True, False], num_bins=10)
    assert 0.0 <= ece <= 0.2
    assert len(bins) == 2

    cases = get_triage_benchmark_cases()
    assert len(cases) == 56
    ids = [c.case_id for c in cases]
    assert len(ids) == len(set(ids))

    dev_cases = [c for c in cases if c.split == "dev"]
    held_cases = [c for c in cases if c.split == "held_out"]
    assert len(dev_cases) == 21
    assert len(held_cases) == 35
    for cat in FailureCategory:
        assert sum(1 for c in held_cases if c.expected_category == cat) >= 5
    assert any(c.is_adversarial for c in held_cases)
    assert any(c.is_ambiguous for c in held_cases)

    prompts_dir = REPO_ROOT / "prompts"
    events_file = REPO_ROOT / "benchmarks" / "fixtures" / "events" / "simulated_order_events.json"

    maj = run_majority_class_triage_baseline(cases)
    rules_only = run_rules_only_triage_baseline(
        cases, prompts_dir=prompts_dir, events_file=events_file
    )
    mock = build_triage_mock_adapter(cases, prompts_dir=prompts_dir, events_file=events_file)
    rules_llm = run_rules_llm_triage_baseline(
        cases, llm=mock, provider="mock", prompts_dir=prompts_dir, events_file=events_file
    )

    assert (rules_llm.triage_heldout_macro_f1 or 0.0) > (rules_only.triage_heldout_macro_f1 or 0.0)
    assert (rules_only.triage_heldout_macro_f1 or 0.0) > (maj.triage_heldout_macro_f1 or 0.0)
    assert (rules_llm.llm_routing_rate or 0.0) > 0.0
    assert (rules_llm.llm_routing_rate or 1.0) < 0.6


def test_full_healing_dataset_invariants() -> None:
    cases = get_full_healing_cases()
    assert len(cases) == 120
    ids = [c.case_id for c in cases]
    assert len(ids) == len(set(ids))

    dev_cases = [c for c in cases if c.split == "dev"]
    held_cases = [c for c in cases if c.split == "held_out"]
    assert len(dev_cases) == 36
    assert len(held_cases) == 84

    impos = [c for c in cases if c.is_impossible]
    decoys = [c for c in cases if c.is_decoy]
    assert len(impos) >= 10
    assert len(decoys) >= 10

    for mtype in MutationType:
        assert sum(1 for c in cases if c.mutation_type == mtype and not c.is_impossible) >= 10

    split_comp = compute_split_composition(cases)
    assert len(split_comp) == 2
    dev_comp = next(s for s in split_comp if s.split == "dev")
    held_comp = next(s for s in split_comp if s.split == "held_out")
    assert dev_comp.impossible_cases == 4
    assert held_comp.impossible_cases == 6
    assert dev_comp.impossible_pct > held_comp.impossible_pct


def test_healing_slices_and_calibration_report() -> None:
    outcomes = [
        HealingCaseOutcome(
            case_id="o1",
            mutation_type=MutationType.ID_RENAME,
            page_name="login",
            split="dev",
            is_decoy=True,
            sanity_valid=True,
            healed=True,
            false_heal=False,
            abstained=False,
            confidence=0.92,
            latency_ms=10.0,
        ),
        HealingCaseOutcome(
            case_id="o2",
            mutation_type=MutationType.CLASS_CHANGE,
            page_name="inventory",
            split="held_out",
            is_decoy=False,
            sanity_valid=True,
            healed=False,
            false_heal=False,
            abstained=True,
            confidence=0.40,
            latency_ms=12.0,
        ),
    ]
    by_mut, by_page, decoy = compute_healing_slices(outcomes)
    assert len(by_mut) == 2
    assert len(by_page) == 2
    assert decoy is not None and decoy.total == 1 and decoy.healed == 1

    ece, bins = compute_healing_ece(outcomes)
    assert 0.0 <= ece <= 1.0
    assert len(bins) == 2

    summary = BaselineSummary(
        run_id="r-slice",
        baseline_name="rules_llm",
        provider="mock",
        total_cases=2,
        valid_sanity_cases=2,
        heal_ece=ece,
        heal_calibration_bins=bins,
        slice_by_mutation=by_mut,
        slice_by_page=by_page,
        decoy_slice=decoy,
        avg_latency_ms=11.0,
        avg_cost_usd=0.0,
        outcomes=outcomes,
    )
    cal_md = render_healing_calibration_table(summary)
    assert "Healing Confidence Calibration" in cal_md
    slices_md = render_healing_slices_markdown(summary)
    assert "decoy_subset" in slices_md


def test_wilson_ci_paired_and_hard_decoy_datasets() -> None:
    lo, hi = wilson_ci(7, 14)
    assert 0.25 < lo < 0.5 < hi < 0.75
    assert wilson_ci(0, 0) == (0.0, 0.0)
    formatted = format_rate_with_ci(7, 14)
    assert "50.0% (7/14, 95% CI" in formatted

    paired = get_paired_healing_cases()
    assert len(paired) == 42
    for mtype in MutationType:
        assert sum(1 for c in paired if c.mutation_type == mtype) == 6

    from benchmarks.datasets.healing_hard_decoy_cases import (
        get_original_valid_hard_decoy_cases,
        get_replacement_hard_decoy_cases,
    )

    orig_7 = get_original_valid_hard_decoy_cases()
    repl_10 = get_replacement_hard_decoy_cases()
    hard_decoys = get_hard_decoy_healing_cases()
    assert len(orig_7) == 7
    assert len(repl_10) == 10
    assert len(hard_decoys) == 17
    assert all(c.is_decoy for c in hard_decoys)


def test_qa_benchmark_dataset_invariants() -> None:
    from benchmarks.datasets.qa_cases import get_qa_benchmark_cases

    qa_cases = get_qa_benchmark_cases()
    assert len(qa_cases) == 32
    assert sum(1 for c in qa_cases if c.split == "dev") == 12
    assert sum(1 for c in qa_cases if c.split == "held_out") == 20
    assert sum(1 for c in qa_cases if c.expected_abstain) == 6
    assert sum(1 for c in qa_cases if c.expected_injection_blocked) == 4
