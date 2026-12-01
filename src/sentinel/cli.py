"""SentinelAI-QA CLI entrypoint (including `sentinel select` for PR diff test selection)."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from sentinel.agents.risk_selection import (
    RiskSelectionAgent,
    RiskSelectionRequest,
    RiskTestMetadata,
    TestHistoryRecord,
    write_selected_tests_file,
)
from sentinel.knowledge.store import KnowledgeStore


def parse_budget_spec(raw: str) -> tuple[int | None, float | None]:
    """Parse ``--budget`` as test count (e.g. ``'40'``) or duration (``'2m'``, ``'90s'``)."""
    text = raw.strip().lower()
    if text.endswith("m"):
        mins = float(text[:-1])
        if mins <= 0:
            raise ValueError(f"Budget minutes must be positive, got {raw!r}")
        return None, round(mins * 60.0, 2)
    if text.endswith("s"):
        secs = float(text[:-1])
        if secs <= 0:
            raise ValueError(f"Budget seconds must be positive, got {raw!r}")
        return None, secs
    count = int(text)
    if count <= 0:
        raise ValueError(f"Budget test count must be positive, got {raw!r}")
    return count, None


def default_repo_test_universe() -> list[RiskTestMetadata]:
    """Return static file-to-test metadata for the repository's core pytest modules."""
    return [
        RiskTestMetadata(
            node_id="tests/e2e/test_login.py",
            is_smoke=True,
            covered_files=[
                "src/sentinel/engine/pages/login_page.py",
                "src/sentinel/engine/pages/base.py",
                "apps/saucedemo.yaml",
                "benchmarks/fixtures/pages/login.html",
            ],
            base_duration_s=12.0,
        ),
        RiskTestMetadata(
            node_id="tests/e2e/test_inventory.py",
            is_smoke=False,
            covered_files=[
                "src/sentinel/engine/pages/inventory_page.py",
                "src/sentinel/engine/pages/base.py",
                "apps/saucedemo.yaml",
                "benchmarks/fixtures/pages/inventory.html",
            ],
            base_duration_s=18.0,
        ),
        RiskTestMetadata(
            node_id="tests/e2e/test_checkout.py",
            is_smoke=True,
            covered_files=[
                "src/sentinel/engine/pages/cart_page.py",
                "src/sentinel/engine/pages/checkout_page.py",
                "src/sentinel/engine/pages/base.py",
                "apps/saucedemo.yaml",
                "benchmarks/fixtures/pages/cart.html",
                "benchmarks/fixtures/pages/checkout_step_one.html",
            ],
            base_duration_s=22.0,
        ),
        RiskTestMetadata(
            node_id="tests/e2e/test_chaos_mutator_sanity.py",
            is_smoke=False,
            covered_files=[
                "src/sentinel/engine/chaos_mutator.py",
                "benchmarks/datasets/healing_seed_cases.py",
            ],
            base_duration_s=35.0,
        ),
        RiskTestMetadata(
            node_id="tests/unit/test_triage_agent.py",
            is_smoke=True,
            covered_files=[
                "src/sentinel/agents/triage.py",
                "src/sentinel/agents/event_plugin.py",
                "src/sentinel/validation/sanitizer.py",
                "prompts/triage_v1.md",
            ],
            base_duration_s=1.2,
        ),
        RiskTestMetadata(
            node_id="tests/unit/test_healing_agent.py",
            is_smoke=False,
            covered_files=[
                "src/sentinel/agents/healing.py",
                "src/sentinel/validation/gate.py",
                "prompts/heal_v1.md",
            ],
            base_duration_s=1.5,
        ),
        RiskTestMetadata(
            node_id="tests/unit/test_risk_selection.py",
            is_smoke=False,
            covered_files=[
                "src/sentinel/agents/risk_selection.py",
                "src/sentinel/cli.py",
            ],
            base_duration_s=1.2,
        ),
    ]


def _resolve_git_diff_files(diff_range: str) -> list[str]:
    try:
        proc = subprocess.run(
            ["git", "diff", "--name-only", diff_range],
            check=True,
            capture_output=True,
            text=True,
        )
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    except Exception:
        return []


def _run_select(args: argparse.Namespace) -> int:
    changed = (
        [f.strip() for f in args.changed_files.split(",") if f.strip()]
        if args.changed_files
        else _resolve_git_diff_files(args.diff)
    )
    budget_tests, budget_seconds = parse_budget_spec(args.budget)

    universe = (
        [
            RiskTestMetadata.model_validate(item)
            for item in json.loads(Path(args.universe_json).read_text(encoding="utf-8"))
        ]
        if args.universe_json
        else default_repo_test_universe()
    )
    history = (
        [
            TestHistoryRecord.model_validate(item)
            for item in json.loads(Path(args.history_json).read_text(encoding="utf-8"))
        ]
        if args.history_json
        else []
    )
    store = (
        KnowledgeStore(
            db_path=Path(args.db),
            index_path=Path(args.db).with_suffix(".faiss"),
        )
        if args.db
        else None
    )

    agent = RiskSelectionAgent(
        universe=universe,
        history=history,
        knowledge_store=store,
    )
    result = agent.select(
        RiskSelectionRequest(
            diff_ref=args.diff,
            changed_files=changed,
            budget_tests=budget_tests,
            budget_seconds=budget_seconds,
            run_number=args.run_number,
        )
    )
    out_path = write_selected_tests_file(result.selected_node_ids, Path(args.output))
    print(
        f"[sentinel select] selected={result.selected_count}/{result.total_tests} "
        f"time_saved={result.estimated_time_saved_pct:.1f}% "
        f"fallback={result.fallback_reason or 'none'} -> {out_path}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Construct the ``sentinel`` CLI parser."""
    parser = argparse.ArgumentParser(prog="sentinel", description="SentinelAI-QA CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sel = sub.add_parser("select", help="Select high-risk tests for a git diff")
    sel.add_argument(
        "--diff", default="HEAD~1..HEAD", help="Git diff range (e.g. origin/main...HEAD)"
    )
    sel.add_argument(
        "--budget",
        default="40",
        help="Selection budget as test count ('40') or duration ('2m', '90s')",
    )
    sel.add_argument(
        "--output",
        default="data/selected_tests.txt",
        help="Destination file receiving selected pytest node IDs",
    )
    sel.add_argument("--changed-files", default="", help="Comma-separated changed paths override")
    sel.add_argument(
        "--run-number", type=int, default=1, help="CI run number for periodic full run"
    )
    sel.add_argument("--universe-json", default="", help="Optional JSON file of RiskTestMetadata")
    sel.add_argument("--history-json", default="", help="Optional JSON file of TestHistoryRecord")
    sel.add_argument("--db", default="", help="Optional KnowledgeStore SQLite DB path")
    sel.set_defaults(func=_run_select)
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = args.func
    return int(handler(args))


if __name__ == "__main__":
    sys.exit(main())
