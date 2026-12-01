"""CLI entrypoint for SentinelAI-QA evaluation harness (``make benchmark``)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from benchmarks.baselines.no_ai_retry import run_no_ai_retry_baseline
from benchmarks.datasets.healing_seed_cases import get_seed_healing_cases
from benchmarks.report import render_threshold_sweep_table, update_readme_results
from benchmarks.storage import BenchmarkStore

REPO_ROOT = Path(__file__).resolve().parents[1]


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
        default="no_ai_retry",
        choices=["no_ai_retry", "all"],
        help="Baseline to execute (default: no_ai_retry)",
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
    results_dir = REPO_ROOT / "benchmarks" / "results"
    db_path = REPO_ROOT / "data" / "benchmarks.db"
    store = BenchmarkStore(results_dir=results_dir, db_path=db_path)

    cases = get_seed_healing_cases()
    summary = run_no_ai_retry_baseline(cases, pages_dir=pages_dir, provider="none")
    json_path = store.save(summary)

    print(
        f"[benchmark] baseline={summary.baseline_name} provider={summary.provider} "
        f"cases={summary.total_cases} valid_sanity={summary.valid_sanity_cases} "
        f"heal_rate={summary.heal_success_rate * 100:.1f}% "
        f"false_heal={summary.false_heal_rate * 100:.1f}% "
        f"abstention={summary.abstention_rate * 100:.1f}% "
        f"avg_latency={summary.avg_latency_ms:.2f}ms saved={json_path}"
    )
    print(render_threshold_sweep_table(summary))

    if args.update_readme:
        latest = store.load_latest()
        update_readme_results(REPO_ROOT / "README.md", latest)
        print(f"[benchmark] updated {REPO_ROOT / 'README.md'} from {len(latest)} saved run(s)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
