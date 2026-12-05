"""HealTriage-QA CLI entrypoint (including `healtriage select` for PR diff test selection)."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from healtriage.agents.risk_selection import (
    RiskSelectionAgent,
    RiskSelectionRequest,
    RiskTestMetadata,
    TestHistoryRecord,
    write_selected_tests_file,
)
from healtriage.config import HealTriageSettings
from healtriage.knowledge.store import KnowledgeStore
from healtriage.llm.factory import create_llm_adapter
from healtriage.models import LLMProvider
from healtriage.reporting.weekly_report import generate_weekly_report

_TEST_FILE_SOURCE_MAP: dict[str, list[str]] = {
    "test_triage": [
        "src/healtriage/agents/triage.py",
        "src/healtriage/agents/event_plugin.py",
        "src/healtriage/agents/kafka_plugin.py",
        "src/healtriage/validation/sanitizer.py",
        "prompts/triage_v1.md",
    ],
    "test_healing": [
        "src/healtriage/agents/healing.py",
        "src/healtriage/validation/gate.py",
        "src/healtriage/engine/chaos_mutator.py",
        "prompts/heal_v1.md",
    ],
    "test_validation_gate": [
        "src/healtriage/validation/gate.py",
        "src/healtriage/agents/healing.py",
    ],
    "test_risk_selection": [
        "src/healtriage/agents/risk_selection.py",
        "src/healtriage/cli.py",
        "benchmarks/datasets/risk_replay_history.py",
        "benchmarks/baselines/risk_baselines.py",
    ],
    "test_observability": [
        "src/healtriage/observability/metrics.py",
        "src/healtriage/observability/tracing.py",
        "src/healtriage/api/app.py",
        "dashboards/healtriage-overview.json",
    ],
    "test_benchmarks": [
        "benchmarks/run.py",
        "benchmarks/report.py",
        "benchmarks/metrics.py",
        "benchmarks/datasets/healing_hard_decoy_cases.py",
    ],
    "test_login": [
        "src/healtriage/engine/pages/login_page.py",
        "src/healtriage/engine/pages/base.py",
        "apps/saucedemo.yaml",
    ],
    "test_inventory": [
        "src/healtriage/engine/pages/inventory_page.py",
        "src/healtriage/engine/pages/base.py",
        "apps/saucedemo.yaml",
    ],
    "test_checkout": [
        "src/healtriage/engine/pages/cart_page.py",
        "src/healtriage/engine/pages/checkout_page.py",
        "src/healtriage/engine/pages/base.py",
    ],
    "test_chaos_mutator": [
        "src/healtriage/engine/chaos_mutator.py",
    ],
}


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
                "src/healtriage/engine/pages/login_page.py",
                "src/healtriage/engine/pages/base.py",
                "apps/saucedemo.yaml",
                "benchmarks/fixtures/pages/login.html",
            ],
            base_duration_s=12.0,
        ),
        RiskTestMetadata(
            node_id="tests/e2e/test_inventory.py",
            is_smoke=False,
            covered_files=[
                "src/healtriage/engine/pages/inventory_page.py",
                "src/healtriage/engine/pages/base.py",
                "apps/saucedemo.yaml",
                "benchmarks/fixtures/pages/inventory.html",
            ],
            base_duration_s=18.0,
        ),
        RiskTestMetadata(
            node_id="tests/e2e/test_checkout.py",
            is_smoke=True,
            covered_files=[
                "src/healtriage/engine/pages/cart_page.py",
                "src/healtriage/engine/pages/checkout_page.py",
                "src/healtriage/engine/pages/base.py",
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
                "src/healtriage/engine/chaos_mutator.py",
                "benchmarks/datasets/healing_seed_cases.py",
            ],
            base_duration_s=35.0,
        ),
        RiskTestMetadata(
            node_id="tests/unit/test_triage_agent.py",
            is_smoke=True,
            covered_files=[
                "src/healtriage/agents/triage.py",
                "src/healtriage/agents/event_plugin.py",
                "src/healtriage/validation/sanitizer.py",
                "prompts/triage_v1.md",
            ],
            base_duration_s=1.2,
        ),
        RiskTestMetadata(
            node_id="tests/unit/test_healing_agent.py",
            is_smoke=False,
            covered_files=[
                "src/healtriage/agents/healing.py",
                "src/healtriage/validation/gate.py",
                "prompts/heal_v1.md",
            ],
            base_duration_s=1.5,
        ),
        RiskTestMetadata(
            node_id="tests/unit/test_risk_selection.py",
            is_smoke=False,
            covered_files=[
                "src/healtriage/agents/risk_selection.py",
                "src/healtriage/cli.py",
            ],
            base_duration_s=1.2,
        ),
    ]


def _infer_covered_files(node_id: str) -> list[str]:
    file_part = node_id.split("::", 1)[0].replace("\\", "/")
    for key, files in _TEST_FILE_SOURCE_MAP.items():
        if key in file_part:
            return list(files)
    return [file_part]


def _parse_pytest_collect_tree(output: str) -> list[str]:
    """Parse ``pytest --collect-only -o addopts=`` tree output into pytest node IDs."""
    node_ids: list[str] = []
    stack: list[tuple[int, str, str]] = []  # (indent, kind, name)
    for raw in output.splitlines():
        stripped = raw.lstrip(" ")
        if not stripped.startswith("<") or not stripped.endswith(">"):
            continue
        indent = len(raw) - len(stripped)
        inner = stripped[1:-1]
        parts = inner.split(" ", 1)
        if len(parts) != 2:
            continue
        kind, name = parts[0], parts[1]
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if kind in {"Dir", "Package", "Module", "Class"}:
            stack.append((indent, kind, name))
        elif kind == "Function":
            dir_parts: list[str] = []
            cls_parts: list[str] = []
            for idx_s, (_, skind, sname) in enumerate(stack):
                if idx_s == 0 and skind == "Dir":
                    # Top-level workspace root folder name
                    continue
                if skind in {"Dir", "Package", "Module"}:
                    dir_parts.append(sname)
                elif skind == "Class":
                    cls_parts.append(sname)
            if dir_parts:
                mod_path = "/".join(dir_parts)
                suffix = "::".join([*cls_parts, name])
                node_ids.append(f"{mod_path}::{suffix}")
    return node_ids


def discover_repo_test_universe(
    test_paths: Sequence[str] = ("tests/unit",),
) -> list[RiskTestMetadata]:
    """Discover real pytest node IDs via ``pytest --collect-only``."""
    env = dict(os.environ)
    env.setdefault("KMP_DUPLICATE_LIB_OK", "TRUE")
    try:
        proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "-p",
                "no:langsmith",
                "--collect-only",
                "-o",
                "addopts=",
                "--no-header",
                "--no-summary",
                *test_paths,
            ],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        node_ids = _parse_pytest_collect_tree(proc.stdout)
    except Exception:
        return default_repo_test_universe()

    nodes: list[RiskTestMetadata] = []
    for node_id in node_ids:
        is_smoke = "smoke" in node_id.lower() or "config" in node_id.lower()
        nodes.append(
            RiskTestMetadata(
                node_id=node_id,
                is_smoke=is_smoke,
                covered_files=_infer_covered_files(node_id),
                base_duration_s=1.0 if "/unit/" in node_id else 5.0,
            )
        )
    return nodes if nodes else default_repo_test_universe()


def _load_git_commit_history(max_commits: int = 15) -> list[TestHistoryRecord]:
    """Build causal git commit history from ``git log --name-only``."""
    try:
        proc = subprocess.run(
            ["git", "log", f"-n{max_commits}", "--name-only", "--pretty=format:COMMIT:%H"],
            check=True,
            capture_output=True,
            text=True,
        )
    except Exception:
        return []

    raw_commits: list[tuple[str, list[str]]] = []
    cur_sha = ""
    cur_files: list[str] = []
    for raw_line in proc.stdout.splitlines():
        line = raw_line.strip()
        if line.startswith("COMMIT:"):
            if cur_sha:
                raw_commits.append((cur_sha, cur_files))
            cur_sha = line.removeprefix("COMMIT:")[:12]
            cur_files = []
        elif line:
            cur_files.append(line.replace("\\", "/"))
    if cur_sha:
        raw_commits.append((cur_sha, cur_files))

    # Chronological order (oldest -> newest)
    raw_commits.reverse()
    return [
        TestHistoryRecord(
            commit_index=idx,
            commit_id=sha,
            changed_files=files,
            failed_tests=[],
            flaky_tests=[],
        )
        for idx, (sha, files) in enumerate(raw_commits)
    ]


def _resolve_git_diff_files(diff_range: str) -> list[str]:
    try:
        proc = subprocess.run(
            ["git", "diff", "--name-only", diff_range],
            check=True,
            capture_output=True,
            text=True,
        )
        return [
            line.strip().replace("\\", "/") for line in proc.stdout.splitlines() if line.strip()
        ]
    except Exception:
        return []


def _run_select(args: argparse.Namespace) -> int:
    changed = (
        [f.strip() for f in args.changed_files.split(",") if f.strip()]
        if args.changed_files
        else _resolve_git_diff_files(args.diff)
    )
    budget_tests, budget_seconds = parse_budget_spec(args.budget)
    test_paths = [p.strip() for p in args.test_paths.split(",") if p.strip()]

    universe = (
        [
            RiskTestMetadata.model_validate(item)
            for item in json.loads(Path(args.universe_json).read_text(encoding="utf-8"))
        ]
        if args.universe_json
        else discover_repo_test_universe(test_paths=test_paths)
    )
    history = (
        [
            TestHistoryRecord.model_validate(item)
            for item in json.loads(Path(args.history_json).read_text(encoding="utf-8"))
        ]
        if args.history_json
        else _load_git_commit_history()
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
        min_confidence=0.05 if not args.history_json else 0.15,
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
        f"[healtriage select] selected={result.selected_count}/{result.total_tests} "
        f"time_saved={result.estimated_time_saved_pct:.1f}% "
        f"fallback={result.fallback_reason or 'none'} -> {out_path}"
    )
    return 0


def _run_ask(args: argparse.Namespace) -> int:
    from healtriage.mcp.ask import AskTheRunClient

    provider = LLMProvider(str(args.provider).strip().lower())
    llm = create_llm_adapter(HealTriageSettings(llm_provider=provider)) if args.with_llm else None
    client = AskTheRunClient(
        knowledge_db=Path(args.knowledge_db),
        benchmarks_db=Path(args.benchmarks_db),
        llm=llm,
        use_subprocess=not bool(args.inproc),
    )
    result = client.ask(str(args.question))
    print(f"[healtriage ask] intent={result.intent} abstained={result.abstained}")
    print(result.answer)
    if result.cited_record_ids:
        print(f"Citations: {', '.join(result.cited_record_ids)}")
    return 0


def _run_report(args: argparse.Namespace) -> int:
    res = generate_weekly_report(
        knowledge_db=Path(args.knowledge_db),
        benchmarks_db=Path(args.benchmarks_db),
        out_dir=Path(args.out_dir),
        period_days=int(args.period_days),
    )
    print(
        f"[healtriage report] trend={res.trend_status} -> "
        f"md={res.markdown_path} html={res.html_path}"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Construct the ``healtriage`` CLI parser."""
    parser = argparse.ArgumentParser(prog="healtriage", description="HealTriage-QA CLI")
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
        "--test-paths",
        default="tests/unit",
        help="Comma-separated pytest paths for live node-ID discovery",
    )
    sel.add_argument(
        "--run-number", type=int, default=1, help="CI run number for periodic full run"
    )
    sel.add_argument("--universe-json", default="", help="Optional JSON file of RiskTestMetadata")
    sel.add_argument("--history-json", default="", help="Optional JSON file of TestHistoryRecord")
    sel.add_argument("--db", default="", help="Optional KnowledgeStore SQLite DB path")
    sel.set_defaults(func=_run_select)

    ask_p = sub.add_parser("ask", help="Ask-the-Run CLI grounded in healtriage-mcp tool records")
    ask_p.add_argument("question", help="Natural-language QA question to answer with citations")
    ask_p.add_argument("--knowledge-db", default="data/knowledge.db")
    ask_p.add_argument("--benchmarks-db", default="data/benchmarks.db")
    ask_p.add_argument("--provider", default="mock")
    ask_p.add_argument("--with-llm", action="store_true", default=False)
    ask_p.add_argument("--inproc", action="store_true", default=False)
    ask_p.set_defaults(func=_run_ask)

    rep_p = sub.add_parser("report", help="Generate weekly Markdown + HTML quality report")
    rep_p.add_argument("--knowledge-db", default="data/knowledge.db")
    rep_p.add_argument("--benchmarks-db", default="data/benchmarks.db")
    rep_p.add_argument("--out-dir", default="reports/weekly")
    rep_p.add_argument("--period-days", type=int, default=7)
    rep_p.set_defaults(func=_run_report)
    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = args.func
    return int(handler(args))


if __name__ == "__main__":
    sys.exit(main())
