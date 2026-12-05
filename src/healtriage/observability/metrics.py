"""Prometheus metrics collector reading directly from local SQLite stores.

All exported metrics enforce strict low-cardinality label hygiene: selectors,
URLs, error messages, stacktraces, and PII are never placed in metric labels.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

from prometheus_client import CollectorRegistry, Gauge

from healtriage.models import FailureCategory

EXPORTED_METRIC_NAMES: frozenset[str] = frozenset(
    {
        "healtriage_tests_total",
        "healtriage_test_pass_rate",
        "healtriage_heals_total",
        "healtriage_heal_success_rate",
        "healtriage_false_heal_rate",
        "healtriage_abstention_rate",
        "healtriage_risk_score_trend",
        "healtriage_failures_by_category_total",
        "healtriage_flaky_tests_total",
        "healtriage_decision_duration_ms",
        "healtriage_test_debt_pending_reviews",
        "healtriage_llm_cost_usd_total",
        "healtriage_llm_tokens_total",
        "healtriage_generation_stories_total",
        "healtriage_generation_tests_total",
        "healtriage_generation_mutation_kill_rate",
        "healtriage_code_review_findings_total",
        "healtriage_mcp_calls_total",
        "healtriage_feedback_decisions_total",
        "healtriage_memory_hits_total",
        "healtriage_reports_generated_total",
    }
)

_SAFE_LABEL_RE = re.compile(r"^[a-zA-Z0-9_.:-]{1,48}$")
_ALLOWED_OUTCOMES = frozenset({"healed", "false_heal", "abstained"})
_ALLOWED_CATEGORIES = frozenset(cat.value for cat in FailureCategory)


def sanitize_metric_label(value: str, *, default: str = "other") -> str:
    """Restrict Prometheus labels to short, low-cardinality safe tokens."""
    candidate = value.strip()
    if "@" in candidate or "://" in candidate or "#" in candidate or "[" in candidate:
        return default
    if _SAFE_LABEL_RE.match(candidate):
        return candidate
    return default


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    return row is not None


def _read_knowledge_metrics(
    knowledge_db: Path,
) -> tuple[dict[str, int], dict[str, tuple[float, int]], int, dict[str, tuple[float, int, int]]]:
    """Read failures, decision durations, pending reviews, and LLM token/cost sums."""
    cat_counts: dict[str, int] = {cat: 0 for cat in _ALLOWED_CATEGORIES}
    # agent_name -> (sum_ms, count)
    dur_acc: dict[str, tuple[float, int]] = {}
    pending_reviews = 0
    # model -> (cost_usd, tokens_in, tokens_out)
    llm_acc: dict[str, tuple[float, int, int]] = {}

    if not knowledge_db.is_file():
        return cat_counts, dur_acc, pending_reviews, llm_acc

    with sqlite3.connect(knowledge_db) as conn:
        if _table_exists(conn, "failures"):
            for cat_raw, cnt in conn.execute(
                "SELECT category, COUNT(*) FROM failures GROUP BY category"
            ).fetchall():
                cat_key = str(cat_raw) if str(cat_raw) in _ALLOWED_CATEGORIES else "other"
                cat_counts[cat_key] = cat_counts.get(cat_key, 0) + int(cnt)

        if _table_exists(conn, "human_review_queue"):
            row = conn.execute(
                "SELECT COUNT(*) FROM human_review_queue WHERE status = 'pending'"
            ).fetchone()
            pending_reviews = int(row[0]) if row is not None else 0

        if _table_exists(conn, "explainability_records"):
            for agent_raw, model_raw, cost_raw, lat_raw, rec_json in conn.execute(
                "SELECT agent_name, model, cost_usd, latency_ms, record_json "
                "FROM explainability_records"
            ).fetchall():
                agent = sanitize_metric_label(str(agent_raw), default="unknown_agent")
                prev_ms, prev_n = dur_acc.get(agent, (0.0, 0))
                dur_acc[agent] = (prev_ms + float(lat_raw), prev_n + 1)

                model = sanitize_metric_label(str(model_raw), default="unknown_model")
                t_in = 0
                t_out = 0
                try:
                    parsed = json.loads(str(rec_json))
                    t_in = int(parsed.get("tokens_in", 0))
                    t_out = int(parsed.get("tokens_out", 0))
                except (ValueError, TypeError):
                    t_in = 0
                    t_out = 0
                p_cost, p_in, p_out = llm_acc.get(model, (0.0, 0, 0))
                llm_acc[model] = (p_cost + float(cost_raw), p_in + t_in, p_out + t_out)

    return cat_counts, dur_acc, pending_reviews, llm_acc


def collect_metrics_registry(
    knowledge_db: Path,
    benchmarks_db: Path,
) -> CollectorRegistry:
    """Build a fresh Prometheus CollectorRegistry from persisted SQLite stores."""
    registry = CollectorRegistry(auto_describe=True)

    g_tests_total = Gauge(
        "healtriage_tests_total",
        "Total benchmark/evaluation cases recorded by split",
        ["split"],
        registry=registry,
    )
    g_pass_rate = Gauge(
        "healtriage_test_pass_rate",
        "Observed baseline pass/accuracy/heal rate by suite",
        ["suite"],
        registry=registry,
    )
    g_heals_total = Gauge(
        "healtriage_heals_total",
        "Cumulative locator healing outcomes across stored runs",
        ["outcome"],
        registry=registry,
    )
    g_heal_rate = Gauge(
        "healtriage_heal_success_rate",
        "Latest heal success rate per baseline (0.0-1.0)",
        ["baseline"],
        registry=registry,
    )
    g_false_heal = Gauge(
        "healtriage_false_heal_rate",
        "Latest false-heal rate per baseline (0.0-1.0)",
        ["baseline"],
        registry=registry,
    )
    g_abstain_rate = Gauge(
        "healtriage_abstention_rate",
        "Latest abstention rate per baseline (0.0-1.0)",
        ["baseline"],
        registry=registry,
    )
    g_risk_trend = Gauge(
        "healtriage_risk_score_trend",
        "Measured Risk Selection metrics (time_saved_pct, escape_rate, recall, apfd)",
        ["scope"],
        registry=registry,
    )
    g_failures_cat = Gauge(
        "healtriage_failures_by_category_total",
        "Recorded triage failures broken down by FailureCategory",
        ["category"],
        registry=registry,
    )
    g_flaky_total = Gauge(
        "healtriage_flaky_tests_total",
        "Count of flaky-categorized failures in KnowledgeStore",
        ["source"],
        registry=registry,
    )
    g_duration_ms = Gauge(
        "healtriage_decision_duration_ms",
        "Average ExplainabilityRecord decision duration in milliseconds per agent",
        ["agent_name"],
        registry=registry,
    )
    g_pending_debt = Gauge(
        "healtriage_test_debt_pending_reviews",
        "Pending low-confidence or gate-flagged heal items awaiting human review",
        registry=registry,
    )
    g_llm_cost = Gauge(
        "healtriage_llm_cost_usd_total",
        "Total recorded LLM cost in USD per model",
        ["model"],
        registry=registry,
    )
    g_llm_tokens = Gauge(
        "healtriage_llm_tokens_total",
        "Total recorded LLM tokens per model and direction",
        ["model", "direction"],
        registry=registry,
    )
    g_gen_stories = Gauge(
        "healtriage_generation_stories_total",
        "Test generation stories processed by outcome",
        ["outcome"],
        registry=registry,
    )
    g_gen_tests = Gauge(
        "healtriage_generation_tests_total",
        "Generated candidate tests accepted/rejected by low-cardinality reason",
        ["outcome", "reason"],
        registry=registry,
    )
    g_gen_kill = Gauge(
        "healtriage_generation_mutation_kill_rate",
        "Measured DOM-level mutant kill rate per generation baseline (0.0-1.0)",
        ["baseline"],
        registry=registry,
    )
    g_review_findings = Gauge(
        "healtriage_code_review_findings_total",
        "Deterministic and AI code review findings grouped by rule ID",
        ["rule_id"],
        registry=registry,
    )
    g_mcp_calls = Gauge(
        "healtriage_mcp_calls_total",
        "Recorded healtriage-mcp tool calls by tool and status",
        ["tool", "status"],
        registry=registry,
    )
    g_feedback_decisions = Gauge(
        "healtriage_feedback_decisions_total",
        "Append-only human feedback decisions by action and target_type",
        ["action", "target_type"],
        registry=registry,
    )
    g_memory_hits = Gauge(
        "healtriage_memory_hits_total",
        "Locator memory lookup outcomes (hit, assisted, stale_dropped, blocklisted_skipped)",
        ["outcome"],
        registry=registry,
    )
    g_reports_generated = Gauge(
        "healtriage_reports_generated_total",
        "Weekly quality reports generated by format and status",
        ["format", "status"],
        registry=registry,
    )

    cat_counts, dur_acc, pending_reviews, llm_acc = _read_knowledge_metrics(knowledge_db)
    for cat in sorted(_ALLOWED_CATEGORIES):
        g_failures_cat.labels(category=cat).set(float(cat_counts.get(cat, 0)))
    g_flaky_total.labels(source="knowledge_store").set(float(cat_counts.get("flaky", 0)))
    g_pending_debt.set(float(pending_reviews))

    for agent_name, (sum_ms, cnt) in dur_acc.items():
        g_duration_ms.labels(agent_name=agent_name).set(round(sum_ms / max(1, cnt), 3))

    if not llm_acc:
        g_llm_cost.labels(model="none").set(0.0)
        g_llm_tokens.labels(model="none", direction="in").set(0.0)
        g_llm_tokens.labels(model="none", direction="out").set(0.0)
    else:
        for model_name, (cost_usd, t_in, t_out) in llm_acc.items():
            g_llm_cost.labels(model=model_name).set(round(cost_usd, 6))
            g_llm_tokens.labels(model=model_name, direction="in").set(float(t_in))
            g_llm_tokens.labels(model=model_name, direction="out").set(float(t_out))

    risk_scopes: dict[str, float] = {}
    heal_totals: dict[str, int] = {k: 0 for k in _ALLOWED_OUTCOMES}
    split_totals: dict[str, int] = {"dev": 0, "held_out": 0}
    gen_story_counts: dict[str, int] = {
        "accepted": 0,
        "blocked_adversarial": 0,
        "abstained": 0,
    }
    gen_test_counts: dict[tuple[str, str], int] = {("accepted", "passed_all_gates"): 0}
    gen_kill_rates: dict[str, float] = {}
    review_rule_counts: dict[str, int] = {}
    has_benchmark_rows = False

    if benchmarks_db.is_file():
        with sqlite3.connect(benchmarks_db) as conn:
            if _table_exists(conn, "benchmark_runs"):
                rows = conn.execute(
                    """
                    SELECT baseline_name, provider, total_cases, heal_success_rate,
                           false_heal_rate, abstention_rate, triage_accuracy, summary_json
                    FROM benchmark_runs
                    ORDER BY timestamp ASC
                    """
                ).fetchall()
                latest_by_key: dict[
                    str,
                    tuple[str, int, float | None, float | None, float | None, float | None, str],
                ] = {}
                for (
                    b_name,
                    prov,
                    tot_cases,
                    h_rate,
                    fh_rate,
                    abs_rate,
                    t_acc,
                    s_json,
                ) in rows:
                    key = sanitize_metric_label(f"{b_name}_{prov}", default="baseline")
                    latest_by_key[key] = (
                        sanitize_metric_label(str(b_name), default="baseline"),
                        int(tot_cases),
                        float(h_rate) if h_rate is not None else None,
                        float(fh_rate) if fh_rate is not None else None,
                        float(abs_rate) if abs_rate is not None else None,
                        float(t_acc) if t_acc is not None else None,
                        str(s_json),
                    )

                for key, (
                    b_label,
                    tot_cases,
                    h_rate,
                    fh_rate,
                    abs_rate,
                    t_acc,
                    s_json,
                ) in latest_by_key.items():
                    has_benchmark_rows = True
                    if h_rate is not None:
                        g_heal_rate.labels(baseline=key).set(h_rate)
                        g_pass_rate.labels(suite=f"heal_{b_label}").set(h_rate)
                    if fh_rate is not None:
                        g_false_heal.labels(baseline=key).set(fh_rate)
                    if abs_rate is not None:
                        g_abstain_rate.labels(baseline=key).set(abs_rate)
                    if t_acc is not None:
                        g_pass_rate.labels(suite=f"triage_{b_label}").set(t_acc)

                    try:
                        parsed_sum = json.loads(s_json)
                        for sp in parsed_sum.get("split_composition", []):
                            sp_name = sanitize_metric_label(str(sp.get("split", "other")))
                            split_totals[sp_name] = max(
                                split_totals.get(sp_name, 0), int(sp.get("total", 0))
                            )
                        if not parsed_sum.get("split_composition") and tot_cases > 0:
                            split_totals["all"] = max(split_totals.get("all", 0), tot_cases)
                        if parsed_sum.get("risk_time_saved_pct") is not None and (
                            b_label in {"risk_agent", "rules_llm"} or not risk_scopes
                        ):
                            risk_scopes["time_saved_pct"] = float(parsed_sum["risk_time_saved_pct"])
                            if parsed_sum.get("risk_escape_rate") is not None:
                                risk_scopes["escape_rate"] = float(parsed_sum["risk_escape_rate"])
                            if parsed_sum.get("risk_recall") is not None:
                                risk_scopes["recall"] = float(parsed_sum["risk_recall"])
                            if parsed_sum.get("risk_apfd") is not None:
                                risk_scopes["apfd"] = float(parsed_sum["risk_apfd"])
                        if parsed_sum.get("gen_stories_total") is not None and (
                            b_label == "gen_full_pipeline" or not gen_kill_rates
                        ):
                            gen_story_counts["accepted"] = int(
                                parsed_sum.get("gen_stories_accepted") or 0
                            )
                            gen_story_counts["blocked_adversarial"] = int(
                                parsed_sum.get("gen_stories_blocked") or 0
                            )
                            gen_story_counts["abstained"] = int(
                                parsed_sum.get("gen_stories_abstained") or 0
                            )
                            gen_test_counts[("accepted", "passed_all_gates")] = int(
                                parsed_sum.get("gen_tests_accepted_count") or 0
                            )
                            for r_tag, r_cnt in (
                                parsed_sum.get("gen_rejection_reasons") or {}
                            ).items():
                                safe_tag = sanitize_metric_label(str(r_tag), default="rejected")
                                gen_test_counts[("rejected", safe_tag)] = int(r_cnt)
                        if parsed_sum.get("gen_mutation_kill_rate") is not None:
                            gen_kill_rates[key] = float(parsed_sum["gen_mutation_kill_rate"])
                        for rule_k, rule_v in (
                            parsed_sum.get("review_finding_counts") or {}
                        ).items():
                            safe_rule = sanitize_metric_label(
                                str(rule_k), default="HEALTRIAGE-R000"
                            )
                            review_rule_counts[safe_rule] = int(rule_v)
                    except (ValueError, TypeError):
                        pass

            if _table_exists(conn, "healing_outcomes"):
                row = conn.execute(
                    """
                    SELECT
                        COALESCE(SUM(healed), 0),
                        COALESCE(SUM(false_heal), 0),
                        COALESCE(SUM(abstained), 0)
                    FROM healing_outcomes
                    """
                ).fetchone()
                if row is not None:
                    heal_totals["healed"] = int(row[0])
                    heal_totals["false_heal"] = int(row[1])
                    heal_totals["abstained"] = int(row[2])

    for outcome_key in sorted(_ALLOWED_OUTCOMES):
        g_heals_total.labels(outcome=outcome_key).set(float(heal_totals[outcome_key]))

    for split_key, split_cnt in split_totals.items():
        g_tests_total.labels(split=split_key).set(float(split_cnt))

    if risk_scopes:
        for scope_key, val in risk_scopes.items():
            g_risk_trend.labels(scope=sanitize_metric_label(scope_key)).set(val)
    else:
        g_risk_trend.labels(scope="not_yet_measured").set(0.0)

    for g_out, g_cnt in gen_story_counts.items():
        g_gen_stories.labels(outcome=sanitize_metric_label(g_out)).set(float(g_cnt))

    for (tst_out, tst_reason), tst_cnt in gen_test_counts.items():
        g_gen_tests.labels(
            outcome=sanitize_metric_label(tst_out),
            reason=sanitize_metric_label(tst_reason),
        ).set(float(tst_cnt))

    if gen_kill_rates:
        for gb_key, gb_val in gen_kill_rates.items():
            g_gen_kill.labels(baseline=sanitize_metric_label(gb_key)).set(gb_val)
    else:
        g_gen_kill.labels(baseline="not_yet_measured").set(0.0)

    if review_rule_counts:
        for rule_id, r_cnt in review_rule_counts.items():
            g_review_findings.labels(rule_id=sanitize_metric_label(rule_id)).set(float(r_cnt))
    else:
        g_review_findings.labels(rule_id="not_yet_measured").set(0.0)

    if not has_benchmark_rows:
        g_heal_rate.labels(baseline="none").set(0.0)
        g_false_heal.labels(baseline="none").set(0.0)
        g_abstain_rate.labels(baseline="none").set(0.0)
        g_pass_rate.labels(suite="none").set(0.0)

    mcp_counts: dict[tuple[str, str], int] = {}
    fb_counts: dict[tuple[str, str], int] = {}
    mem_counts: dict[str, int] = {}
    rep_counts: dict[tuple[str, str], int] = {}
    if knowledge_db.is_file():
        with sqlite3.connect(knowledge_db) as conn:
            if _table_exists(conn, "mcp_tool_calls"):
                for t_raw, s_raw, cnt in conn.execute(
                    "SELECT tool_name, status, COUNT(*) FROM mcp_tool_calls "
                    "GROUP BY tool_name, status"
                ).fetchall():
                    mcp_key = (
                        sanitize_metric_label(str(t_raw), default="unknown_tool"),
                        sanitize_metric_label(str(s_raw), default="other"),
                    )
                    mcp_counts[mcp_key] = mcp_counts.get(mcp_key, 0) + int(cnt)
            if _table_exists(conn, "feedback_events"):
                for a_raw, tt_raw, cnt in conn.execute(
                    "SELECT action, target_type, COUNT(*) FROM feedback_events "
                    "GROUP BY action, target_type"
                ).fetchall():
                    fb_key = (
                        sanitize_metric_label(str(a_raw), default="other"),
                        sanitize_metric_label(str(tt_raw), default="other"),
                    )
                    fb_counts[fb_key] = fb_counts.get(fb_key, 0) + int(cnt)
            if _table_exists(conn, "memory_events"):
                for o_raw, cnt in conn.execute(
                    "SELECT outcome, COUNT(*) FROM memory_events GROUP BY outcome"
                ).fetchall():
                    o_key = sanitize_metric_label(str(o_raw), default="other")
                    mem_counts[o_key] = mem_counts.get(o_key, 0) + int(cnt)
            if _table_exists(conn, "report_generations"):
                for f_raw, s_raw, cnt in conn.execute(
                    "SELECT format, status, COUNT(*) FROM report_generations "
                    "GROUP BY format, status"
                ).fetchall():
                    rep_key = (
                        sanitize_metric_label(str(f_raw), default="other"),
                        sanitize_metric_label(str(s_raw), default="other"),
                    )
                    rep_counts[rep_key] = rep_counts.get(rep_key, 0) + int(cnt)

    for (t_lbl, s_lbl), cnt in mcp_counts.items() or [(("none", "none"), 0)]:
        g_mcp_calls.labels(tool=t_lbl, status=s_lbl).set(float(cnt))
    for (a_lbl, tt_lbl), cnt in fb_counts.items() or [(("none", "none"), 0)]:
        g_feedback_decisions.labels(action=a_lbl, target_type=tt_lbl).set(float(cnt))
    for o_lbl, cnt in mem_counts.items() or [("none", 0)]:
        g_memory_hits.labels(outcome=o_lbl).set(float(cnt))
    for (f_lbl, s_lbl), cnt in rep_counts.items() or [(("none", "none"), 0)]:
        g_reports_generated.labels(format=f_lbl, status=s_lbl).set(float(cnt))

    return registry
