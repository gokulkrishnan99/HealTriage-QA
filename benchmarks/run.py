"""CLI entrypoint for SentinelAI-QA evaluation harness (``make benchmark``)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from benchmarks.baselines.no_ai_retry import run_no_ai_retry_baseline
from benchmarks.baselines.triage_baselines import (
    build_triage_mock_adapter,
    run_majority_class_triage_baseline,
    run_rules_llm_triage_baseline,
    run_rules_only_triage_baseline,
)
from benchmarks.datasets.healing_seed_cases import get_seed_healing_cases
from benchmarks.datasets.triage_cases import get_triage_benchmark_cases
from benchmarks.report import render_threshold_sweep_table, update_readme_results
from benchmarks.schemas import BaselineSummary
from benchmarks.storage import BenchmarkStore

REPO_ROOT = Path(__file__).resolve().parents[1]


def _print_triage_summary(summary: BaselineSummary) -> None:
    held = summary.triage_heldout_metrics
    dev = summary.triage_dev_metrics
    assert held is not None and dev is not None
    print(
        f"[triage] baseline={summary.baseline_name} provider={summary.provider} "
        f"dev_acc={dev.accuracy * 100:.1f}% dev_f1={dev.macro_f1 * 100:.1f}% "
        f"heldout_acc={held.accuracy * 100:.1f}% heldout_f1={held.macro_f1 * 100:.1f}% "
        f"llm_route={(summary.llm_routing_rate or 0.0) * 100:.1f}% "
        f"ece={summary.triage_ece:.4f} avg_latency={summary.avg_latency_ms:.2f}ms "
        f"avg_cost=${summary.avg_cost_usd:.4f}"
    )
    print("  Per-category (held-out):")
    for row in held.per_category:
        print(
            f"    {row.category:<15} support={row.support} "
            f"P={row.precision:.3f} R={row.recall:.3f} F1={row.f1:.3f}"
        )
    print(f"  Confusion matrix labels={held.labels}:")
    for idx, row_counts in enumerate(held.confusion_matrix):
        print(f"    {held.labels[idx]:<15} {row_counts}")


def main(argv: list[str] | None = None) -> int:
    """Run requested benchmark baseline(s), persist results, and optionally update README."""
    parser = argparse.ArgumentParser(description="SentinelAI-QA reproducible benchmark runner")
    parser.add_argument(
        "--provider",
        default="mock",
        choices=["mock", "anthropic", "ollama"],
        help="LLM provider for AI baselines (default: mock)",
    )
    parser.add_argument(
        "--baseline",
        default="all",
        choices=["all", "no_ai_retry", "triage"],
        help="Baseline group to execute (default: all)",
    )
    parser.add_argument(
        "--update-readme",
        action="store_true",
        default=True,
        help="Update README.md benchmark table from persisted results (default: True)",
    )
    parser.add_argument(
        "--no-update-readme",
        action="store_false",
        dest="update_readme",
        help="Skip updating README.md",
    )
    args = parser.parse_args(argv)

    pages_dir = REPO_ROOT / "benchmarks" / "fixtures" / "pages"
    prompts_dir = REPO_ROOT / "prompts"
    events_file = REPO_ROOT / "benchmarks" / "fixtures" / "events" / "simulated_order_events.json"
    results_dir = REPO_ROOT / "benchmarks" / "results"
    db_path = REPO_ROOT / "data" / "benchmarks.db"
    store = BenchmarkStore(results_dir=results_dir, db_path=db_path)

    if args.baseline in {"all", "no_ai_retry"}:
        heal_cases = get_seed_healing_cases()
        heal_summary = run_no_ai_retry_baseline(heal_cases, pages_dir=pages_dir, provider="none")
        json_path = store.save(heal_summary)
        print(
            f"[heal] baseline={heal_summary.baseline_name} cases={heal_summary.total_cases} "
            f"valid_sanity={heal_summary.valid_sanity_cases} "
            f"heal_rate={(heal_summary.heal_success_rate or 0.0) * 100:.1f}% "
            f"false_heal={(heal_summary.false_heal_rate or 0.0) * 100:.1f}% "
            f"abstention=n/a avg_latency={heal_summary.avg_latency_ms:.2f}ms saved={json_path}"
        )
        print(render_threshold_sweep_table(heal_summary))

    if args.baseline in {"all", "triage"}:
        triage_cases = get_triage_benchmark_cases()

        maj = run_majority_class_triage_baseline(triage_cases)
        store.save(maj)
        _print_triage_summary(maj)

        rules_only = run_rules_only_triage_baseline(
            triage_cases, prompts_dir=prompts_dir, events_file=events_file
        )
        store.save(rules_only)
        _print_triage_summary(rules_only)

        if args.provider == "mock":
            mock_llm = build_triage_mock_adapter(
                triage_cases, prompts_dir=prompts_dir, events_file=events_file
            )
            rules_llm = run_rules_llm_triage_baseline(
                triage_cases,
                llm=mock_llm,
                provider="mock",
                prompts_dir=prompts_dir,
                events_file=events_file,
            )
            store.save(rules_llm)
            _print_triage_summary(rules_llm)

    if args.update_readme:
        latest = store.load_latest()
        update_readme_results(REPO_ROOT / "README.md", latest)
        print(f"[benchmark] updated {REPO_ROOT / 'README.md'} from {len(latest)} saved run(s)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
