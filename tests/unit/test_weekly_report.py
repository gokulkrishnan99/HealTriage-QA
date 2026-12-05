"""Unit & static workflow validation tests for `healtriage report`."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from benchmarks.schemas import BaselineSummary
from benchmarks.storage import BenchmarkStore

from healtriage.agents.feedback import FeedbackLoopManager, HumanFeedbackInput
from healtriage.cli import main as cli_main
from healtriage.knowledge.store import KnowledgeStore
from healtriage.models import EvidencePointer, ExplainabilityRecord, FailureCategory
from healtriage.reporting.weekly_report import generate_weekly_report

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_weekly_report_empty_db_reports_not_available_and_insufficient_history(
    tmp_path: Path,
) -> None:
    res = generate_weekly_report(
        knowledge_db=tmp_path / "missing_k.db",
        benchmarks_db=tmp_path / "missing_b.db",
        out_dir=tmp_path / "out",
        period_days=7,
    )
    md = res.markdown_path.read_text(encoding="utf-8")
    html_out = res.html_path.read_text(encoding="utf-8")
    assert res.trend_status == "insufficient history"
    assert "insufficient history" in md
    assert "not available" in md
    assert "not available" in html_out
    assert "coverage" not in md.lower()
    assert "not from production ci" in md.lower()


def test_weekly_report_populated_sql_sources_escaping_and_redaction(tmp_path: Path) -> None:
    kdb = tmp_path / "knowledge.db"
    bdb = tmp_path / "benchmarks.db"
    store = KnowledgeStore(
        db_path=kdb, index_path=kdb.with_suffix(".faiss"), vector_backend="numpy"
    )
    store.record_failure(
        failure_id="fail-w1",
        test_id="test_flaky_checkout",
        category=FailureCategory.FLAKY,
        summary_text="Flaky timing failure",
        recommended_action="Quarantine",
    )
    store.record_decision(
        ExplainabilityRecord(
            decision_id="cr-w1",
            agent_name="code_review",
            decision="warning",
            why="<script>alert(1)</script> sk-ant-secret-99999999",
            evidence=[EvidencePointer(source="ast", summary="rule hit")],
            confidence=0.9,
            recommendation="Fix rule",
            model="deterministic",
            prompt_version="none",
        )
    )
    mgr = FeedbackLoopManager(store)
    mgr.record_feedback(
        HumanFeedbackInput(
            target_type="heal",
            decision_id="h1",
            action="accept",
            original_locator="#old",
            proposed_locator="#new",
            reviewer="qa",
        )
    )

    bstore = BenchmarkStore(results_dir=tmp_path / "results", db_path=bdb)
    now = datetime.now(UTC)
    bstore.save(
        BaselineSummary(
            run_id="r-day1",
            timestamp=now - timedelta(days=2),
            baseline_name="rules_llm",
            provider="mock",
            execution_mode="offline_html_replay",
            total_cases=120,
            valid_sanity_cases=120,
            heal_success_rate=0.867,
            false_heal_rate=0.0,
            abstention_rate=0.133,
            avg_latency_ms=85.0,
            avg_cost_usd=0.0,
        )
    )
    bstore.save(
        BaselineSummary(
            run_id="r-day2",
            timestamp=now,
            baseline_name="triage_rules_llm",
            provider="mock",
            execution_mode="offline_replay",
            total_cases=35,
            valid_sanity_cases=35,
            triage_accuracy=0.943,
            triage_heldout_macro_f1=0.942,
            avg_latency_ms=0.25,
            avg_cost_usd=0.0,
        )
    )

    res = generate_weekly_report(
        knowledge_db=kdb,
        benchmarks_db=bdb,
        out_dir=tmp_path / "reports",
        period_days=7,
    )
    assert res.distinct_periods >= 2
    assert res.trend_status.startswith("computed_over_")
    md = res.markdown_path.read_text(encoding="utf-8")
    html_out = res.html_path.read_text(encoding="utf-8")

    assert "benchmarks.db -> benchmark_runs" in md
    assert "knowledge.db -> failures" in md
    assert "sk-ant-" not in md
    assert "sk-ant-" not in html_out
    assert "<script>" not in html_out
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_out

    # Verify CLI `healtriage report` succeeds cleanly
    rc = cli_main(
        [
            "report",
            "--knowledge-db",
            str(kdb),
            "--benchmarks-db",
            str(bdb),
            "--out-dir",
            str(tmp_path / "cli_reports"),
        ]
    )
    assert rc == 0
    assert (tmp_path / "cli_reports" / "weekly_report.md").is_file()


def test_github_workflows_statically_valid_and_read_only_on_main() -> None:
    weekly_wf = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "weekly-report.yml").read_text(encoding="utf-8")
    )
    assert "weekly-report" in weekly_wf["jobs"]
    steps = weekly_wf["jobs"]["weekly-report"]["steps"]
    script_text = " ".join(str(s.get("run", "")) + str(s.get("uses", "")) for s in steps)
    assert "healtriage report" in script_text
    assert "upload-artifact" in script_text
    assert "git push" not in script_text

    ci_wf = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    assert any(
        'pip install -e ".[mcp,dev]"' in str(s.get("run", ""))
        for s in ci_wf["jobs"]["quality"]["steps"]
    )
    assert ci_wf["jobs"]["e2e"].get("continue-on-error") is True
