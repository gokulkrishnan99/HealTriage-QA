"""Unit tests for Prometheus /metrics, label hygiene, Grafana dashboards, Compose, and OTel."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml
from benchmarks.schemas import BaselineSummary, SplitComposition
from benchmarks.storage import BenchmarkStore
from fastapi import FastAPI
from fastapi.routing import APIRoute

from healtriage.agents.feedback import FeedbackLoopManager, HumanFeedbackInput
from healtriage.agents.healing import HealRequest, LocatorHealingAgent, RankingMode
from healtriage.agents.triage import FailureTriageAgent, TriageInput
from healtriage.api.app import create_app
from healtriage.knowledge.store import KnowledgeStore
from healtriage.models import ElementFingerprint, ExplainabilityRecord, FailureCategory
from healtriage.observability.metrics import EXPORTED_METRIC_NAMES, sanitize_metric_label
from healtriage.observability.tracing import JSONLSpanExporter, configure_tracing
from healtriage.validation.gate import ActionSpec, LocatorValidationGate

REPO_ROOT = Path(__file__).resolve().parents[2]


def _call_route(app: FastAPI, path: str, **kwargs: Any) -> Any:
    """Invoke a synchronous FastAPI route handler directly (sandbox-safe, no socketpair)."""
    for route in app.routes:
        if isinstance(route, APIRoute) and route.path == path:
            return route.endpoint(**kwargs)
    raise AssertionError(f"Route {path!r} not found on FastAPI app")


def test_label_hygiene_blocks_selectors_urls_and_pii() -> None:
    assert sanitize_metric_label("rules_llm_mock") == "rules_llm_mock"
    assert sanitize_metric_label("#login-button") == "other"
    assert sanitize_metric_label("[data-test='foo']") == "other"
    assert sanitize_metric_label("https://saucedemo.com/cart.html") == "other"
    assert sanitize_metric_label("alice@example.com") == "other"
    assert sanitize_metric_label("word with spaces") == "other"


def test_fastapi_metrics_and_endpoints_from_sqlite(tmp_path: Path) -> None:
    k_db = tmp_path / "healtriage.db"
    b_db = tmp_path / "benchmarks.db"

    k_store = KnowledgeStore(db_path=k_db, index_path=tmp_path / "healtriage.faiss")
    k_store.record_failure(
        test_id="tests/e2e/test_checkout.py::test_checkout",
        category=FailureCategory.BACKEND,
        summary_text="Timeout awaiting order.confirmed for alice@example.com",
        recommended_action="Check backend API logs",
    )
    k_store.record_failure(
        test_id="tests/e2e/test_inventory.py::test_flaky",
        category=FailureCategory.FLAKY,
        summary_text="Retry flake",
        recommended_action="Add web-first wait",
    )
    k_store.record_decision(
        ExplainabilityRecord(
            decision_id="dec-obs-1",
            agent_name="locator_healing",
            decision="auto_patch",
            why="Selector [data-test='foo'] healed safely for alice@example.com",
            confidence=0.94,
            recommendation="Apply patch",
            model="mock-llm-v1",
            prompt_version="heal_v1",
            tokens_in=150,
            tokens_out=30,
            cost_usd=0.0,
            latency_ms=42.5,
        )
    )
    k_store.enqueue_human_review(
        decision_id="dec-obs-2",
        test_id="tests/e2e/test_login.py::test_login",
        original_locator="#login-button",
        proposed_locator="#login-btn",
        confidence=0.72,
        patch_text="--- a/x\n+++ b/x",
        reason="Below threshold",
    )
    k_store.record_mcp_call(tool_name="get_quality_report", status="ok", latency_ms=5.0)
    k_store.record_memory_event("assisted")
    k_store.record_report_generation(fmt="both", status="ok")
    FeedbackLoopManager(k_store).record_feedback(
        HumanFeedbackInput(
            target_type="heal",
            decision_id="dec-obs-1",
            action="accept",
            original_locator="#login-button",
            proposed_locator="#login-btn",
            reviewer="qa-reviewer",
        )
    )

    b_store = BenchmarkStore(results_dir=tmp_path / "results", db_path=b_db)
    b_store.save(
        BaselineSummary(
            run_id="run-obs-1",
            baseline_name="rules_llm",
            provider="mock",
            total_cases=120,
            valid_sanity_cases=120,
            heal_success_rate=0.867,
            false_heal_rate=0.0,
            abstention_rate=0.133,
            triage_accuracy=0.943,
            split_composition=[
                SplitComposition(
                    split="dev",
                    total=36,
                    standard_mutations=28,
                    decoy_cases=4,
                    impossible_cases=4,
                    impossible_pct=11.1,
                ),
                SplitComposition(
                    split="held_out",
                    total=84,
                    standard_mutations=70,
                    decoy_cases=8,
                    impossible_cases=6,
                    impossible_pct=7.1,
                ),
            ],
            avg_latency_ms=97.0,
            avg_cost_usd=0.0,
            risk_time_saved_pct=68.5,
            risk_escape_rate=0.04,
            risk_recall=0.96,
            risk_apfd=0.91,
            gen_stories_total=18,
            gen_stories_accepted=12,
            gen_stories_blocked=3,
            gen_stories_abstained=3,
            gen_tests_accepted_count=16,
            gen_rejection_reasons={"duplicate_coverage": 1},
            gen_mutation_kill_rate=1.0,
            review_finding_counts={"HEALTRIAGE-R001": 5, "HEALTRIAGE-R002": 5},
        )
    )

    app = create_app(knowledge_db=k_db, benchmarks_db=b_db)
    health = _call_route(app, "/health")
    assert health["status"] == "ok"
    assert health["knowledge_db_exists"] is True

    metrics_resp = _call_route(app, "/metrics")
    assert metrics_resp.status_code == 200
    body = metrics_resp.body.decode("utf-8")

    for metric_name in EXPORTED_METRIC_NAMES:
        assert metric_name in body, f"Expected exported metric {metric_name} missing from /metrics"

    assert 'healtriage_heal_success_rate{baseline="rules_llm_mock"} 0.867' in body
    assert "healtriage_test_debt_pending_reviews 1.0" in body
    assert 'healtriage_risk_score_trend{scope="time_saved_pct"} 68.5' in body
    assert 'healtriage_risk_score_trend{scope="escape_rate"} 0.04' in body
    assert 'healtriage_risk_score_trend{scope="apfd"} 0.91' in body
    assert 'healtriage_generation_stories_total{outcome="blocked_adversarial"} 3.0' in body
    assert 'healtriage_generation_mutation_kill_rate{baseline="rules_llm_mock"} 1.0' in body
    assert 'healtriage_code_review_findings_total{rule_id="HEALTRIAGE-R001"} 5.0' in body
    assert 'healtriage_mcp_calls_total{status="ok",tool="get_quality_report"} 1.0' in body
    assert 'healtriage_feedback_decisions_total{action="accept",target_type="heal"} 1.0' in body
    assert 'healtriage_memory_hits_total{outcome="assisted"} 1.0' in body
    assert 'healtriage_reports_generated_total{format="both",status="ok"} 1.0' in body
    # Strict label hygiene: no selectors, URLs, file paths, test node IDs, or PII in /metrics
    assert "alice@example.com" not in body
    assert "#login-button" not in body
    assert "[data-test=" not in body
    assert "tests/e2e/" not in body
    assert ".py" not in body

    decisions = _call_route(app, "/decisions", limit=50)
    assert len(decisions) == 1

    html_resp = _call_route(app, "/explainability", limit=100)
    assert html_resp.status_code == 200
    assert "HealTriage-QA Explainability Report" in html_resp.body.decode("utf-8")


def test_dashboard_metrics_exist_in_metrics_endpoint_and_static_configs_valid(
    tmp_path: Path,
) -> None:
    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    assert {
        "test-runner",
        "healtriage-api",
        "prometheus",
        "grafana",
        "redpanda",
        "order-event-demo",
    } <= set(services)
    assert "pushgateway" not in services
    assert services["redpanda"]["profiles"] == ["kafka"]
    assert services["order-event-demo"]["profiles"] == ["kafka"]

    prom_cfg = yaml.safe_load(
        (REPO_ROOT / "docker" / "prometheus" / "prometheus.yml").read_text(encoding="utf-8")
    )
    assert prom_cfg["scrape_configs"][0]["metrics_path"] == "/metrics"

    ds_cfg = yaml.safe_load(
        (REPO_ROOT / "dashboards" / "provisioning" / "datasources" / "prometheus.yml").read_text(
            encoding="utf-8"
        )
    )
    assert ds_cfg["datasources"][0]["uid"] == "Prometheus"

    dash = json.loads(
        (REPO_ROOT / "dashboards" / "healtriage-overview.json").read_text(encoding="utf-8")
    )
    queried_metrics: set[str] = set()
    for panel in dash["panels"]:
        for target in panel.get("targets", []):
            expr = str(target.get("expr", ""))
            queried_metrics.update(re.findall(r"\bhealtriage_[a-z0-9_]+\b", expr))

    assert queried_metrics == EXPORTED_METRIC_NAMES

    empty_app = create_app(
        knowledge_db=tmp_path / "missing_k.db",
        benchmarks_db=tmp_path / "missing_b.db",
    )
    empty_metrics = _call_route(empty_app, "/metrics").body.decode("utf-8")
    for q_metric in queried_metrics:
        assert q_metric in empty_metrics
    assert _call_route(empty_app, "/decisions", limit=10) == []
    assert "No ExplainabilityRecords recorded yet." in _call_route(
        empty_app, "/explainability", limit=10
    ).body.decode("utf-8")


def test_opentelemetry_jsonl_traces_for_triage_heal_and_gate_spans(tmp_path: Path) -> None:
    traces_file = tmp_path / "traces.jsonl"
    provider = configure_tracing(jsonl_path=traces_file, enable_console=False)

    triage_agent = FailureTriageAgent(rules_only=True)
    triage_agent.triage(
        TriageInput(
            test_id="tests/e2e/test_login.py::test_login",
            stacktrace="TimeoutError: waiting for locator('#login-button') to be visible",
        )
    )

    class _FakeLoc:
        def count(self) -> int:
            return 0

        @property
        def first(self) -> _FakeLoc:
            return self

    class _FakePage:
        def locator(self, selector: str) -> _FakeLoc:
            return _FakeLoc()

    gate = LocatorValidationGate()
    gate.validate(_FakePage(), "#missing", ActionSpec())  # type: ignore[arg-type]

    heal_agent = LocatorHealingAgent(ranking_mode=RankingMode.DOM_SIMILARITY_ONLY)
    heal_agent.heal(
        HealRequest(
            test_id="t1",
            page_name="login",
            original_locator="#login-button",
            current_dom="<html><body></body></html>",
            fingerprint=ElementFingerprint(tag="button", role="button", accessible_name="Login"),
        )
    )
    provider.force_flush()

    exporter = JSONLSpanExporter(traces_file)
    exporter.shutdown()

    lines = [
        json.loads(line) for line in traces_file.read_text(encoding="utf-8").splitlines() if line
    ]
    span_names = {entry["name"] for entry in lines}
    assert "healtriage.triage" in span_names
    assert "healtriage.heal" in span_names
    assert "healtriage.validation_gate" in span_names
    for gate_name in (
        "unique_match",
        "visible",
        "enabled",
        "actionable",
        "action_succeeds",
        "post_action_state_matches",
    ):
        assert f"healtriage.gate.{gate_name}" in span_names
