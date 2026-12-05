"""Weekly quality report generator (`healtriage report`, Markdown + escaped HTML)."""

from __future__ import annotations

import html
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from healtriage.knowledge.store import KnowledgeStore
from healtriage.llm.base import LLMAdapter, LLMRequest
from healtriage.llm.prompts import load_prompt
from healtriage.validation.sanitizer import PIIRedactor


class WeeklyNarrativeOutput(BaseModel):
    """Structured optional LLM prose over pre-computed weekly SQLite metrics."""

    narrative: str = Field(..., min_length=1)


class WeeklyReportResult(BaseModel):
    """Generated weekly report paths and computed SQL-backed facts."""

    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    period_days: int
    markdown_path: Path
    html_path: Path
    trend_status: str
    distinct_periods: int
    sections: dict[str, Any] = Field(default_factory=dict)


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _compute_weekly_sections(
    *,
    knowledge_db: Path,
    benchmarks_db: Path,
    period_days: int,
    redactor: PIIRedactor,
) -> tuple[dict[str, Any], int, str]:
    """Compute every section deterministically from SQLite, naming exact sources."""
    cutoff_iso = (datetime.now(UTC) - timedelta(days=period_days)).isoformat()
    sections: dict[str, Any] = {}
    periods: set[str] = set()

    # 1. KnowledgeStore SQL queries
    cat_counts: dict[str, int] = {}
    flaky_count = 0
    pending_reviews = 0
    review_findings_notes: list[str] = []
    heal_decisions = 0
    heal_auto = 0
    feedback_n = 0

    if knowledge_db.is_file():
        with sqlite3.connect(knowledge_db) as conn:
            if _table_exists(conn, "failures"):
                for cat_raw, cnt in conn.execute(
                    "SELECT category, COUNT(*) FROM failures GROUP BY category"
                ).fetchall():
                    key = str(cat_raw)
                    cat_counts[key] = int(cnt)
                    if key == "flaky":
                        flaky_count = int(cnt)
                for (ts_raw,) in conn.execute(
                    "SELECT created_at FROM failures WHERE created_at >= ?", (cutoff_iso,)
                ).fetchall():
                    periods.add(str(ts_raw)[:10])

            if _table_exists(conn, "human_review_queue"):
                row = conn.execute(
                    "SELECT COUNT(*) FROM human_review_queue WHERE status = 'pending'"
                ).fetchone()
                pending_reviews = int(row[0]) if row is not None else 0

            if _table_exists(conn, "explainability_records"):
                for agent_raw, dec_raw, rec_json_raw, ts_raw in conn.execute(
                    """
                    SELECT agent_name, decision, record_json, timestamp
                    FROM explainability_records
                    WHERE timestamp >= ?
                    """,
                    (cutoff_iso,),
                ).fetchall():
                    periods.add(str(ts_raw)[:10])
                    if str(agent_raw) == "locator_healing":
                        heal_decisions += 1
                        if str(dec_raw) == "auto_patch":
                            heal_auto += 1
                    if str(agent_raw) == "code_review" and str(dec_raw) != "clean":
                        try:
                            why_raw = str(json.loads(str(rec_json_raw)).get("why", ""))
                        except (ValueError, TypeError):
                            why_raw = str(rec_json_raw)
                        redacted_why, _ = redactor.redact_text(why_raw[:160])
                        review_findings_notes.append(redacted_why)

            if _table_exists(conn, "feedback_events"):
                row = conn.execute("SELECT COUNT(*) FROM feedback_events").fetchone()
                feedback_n = int(row[0]) if row is not None else 0

    # 2. Benchmarks SQL queries
    bench_rows: list[dict[str, Any]] = []
    if benchmarks_db.is_file():
        with sqlite3.connect(benchmarks_db) as conn:
            if _table_exists(conn, "benchmark_runs"):
                for r in conn.execute(
                    """
                    SELECT run_id, timestamp, baseline_name, provider, total_cases,
                           valid_sanity_cases, heal_success_rate, false_heal_rate,
                           abstention_rate, triage_accuracy, triage_heldout_macro_f1,
                           avg_latency_ms, summary_json
                    FROM benchmark_runs
                    ORDER BY timestamp DESC LIMIT 100
                    """
                ).fetchall():
                    periods.add(str(r[1])[:10])
                    bench_rows.append(
                        {
                            "run_id": str(r[0]),
                            "timestamp": str(r[1]),
                            "baseline_name": str(r[2]),
                            "provider": str(r[3]),
                            "total_cases": int(r[4]),
                            "valid_sanity_cases": int(r[5]),
                            "heal_success_rate": r[6],
                            "false_heal_rate": r[7],
                            "abstention_rate": r[8],
                            "triage_accuracy": r[9],
                            "triage_heldout_macro_f1": r[10],
                            "avg_latency_ms": float(r[11]),
                            "summary": json.loads(str(r[12])),
                        }
                    )

    # Assemble strictly data-backed sections (or "not available")
    if bench_rows:
        valid_sum = sum(int(b["valid_sanity_cases"]) for b in bench_rows)
        total_sum = sum(int(b["total_cases"]) for b in bench_rows)
        avg_lat = sum(float(b["avg_latency_ms"]) for b in bench_rows) / len(bench_rows)
        sections["pass_rate_and_duration"] = {
            "available": True,
            "source": "benchmarks.db -> benchmark_runs (COUNT, valid_sanity_cases, avg_latency_ms)",
            "total_benchmark_runs": len(bench_rows),
            "valid_sanity_cases": valid_sum,
            "total_cases": total_sum,
            "mean_decision_latency_ms": round(avg_lat, 2),
        }
    else:
        sections["pass_rate_and_duration"] = {
            "available": False,
            "status": "not available",
            "source": "benchmarks.db -> benchmark_runs (0 rows)",
        }

    if flaky_count > 0 or any("risk" in b["baseline_name"] for b in bench_rows):
        sections["flaky_tests"] = {
            "available": True,
            "source": "knowledge.db -> failures (category='flaky') & risk benchmark_runs",
            "flaky_failures_recorded": flaky_count,
        }
    else:
        sections["flaky_tests"] = {
            "available": False,
            "status": "not available",
            "source": "knowledge.db -> failures (category='flaky': 0 rows)",
        }

    heal_runs = [b for b in bench_rows if b["heal_success_rate"] is not None]
    if heal_runs or heal_decisions > 0:
        latest_heal = next(
            (b for b in heal_runs if b["baseline_name"] == "rules_llm"),
            heal_runs[0] if heal_runs else None,
        )
        sections["heal_stats"] = {
            "available": True,
            "source": (
                "benchmarks.db -> benchmark_runs (heal_success_rate, false_heal_rate) & "
                "knowledge.db -> explainability_records (locator_healing)"
            ),
            "latest_heal_success_rate": latest_heal["heal_success_rate"] if latest_heal else None,
            "latest_false_heal_rate": latest_heal["false_heal_rate"] if latest_heal else None,
            "runtime_heal_decisions": heal_decisions,
            "runtime_auto_patches": heal_auto,
            "feedback_events": feedback_n,
        }
    else:
        sections["heal_stats"] = {
            "available": False,
            "status": "not available",
            "source": "benchmarks.db / knowledge.db (no heal stats recorded)",
        }

    triage_runs = [b for b in bench_rows if b["triage_accuracy"] is not None]
    if cat_counts or triage_runs:
        sections["triage_category_mix"] = {
            "available": True,
            "source": "knowledge.db -> failures GROUP BY category & triage benchmark_runs",
            "category_counts": cat_counts,
            "latest_heldout_accuracy": triage_runs[0]["triage_accuracy"] if triage_runs else None,
        }
    else:
        sections["triage_category_mix"] = {
            "available": False,
            "status": "not available",
            "source": "knowledge.db -> failures (0 rows)",
        }

    risk_runs = [b for b in bench_rows if "risk" in b["baseline_name"]]
    if risk_runs:
        s_json = risk_runs[0]["summary"]
        sections["risk_selection_stats"] = {
            "available": True,
            "source": "benchmarks.db -> benchmark_runs (baseline_name LIKE '%risk%')",
            "latest_baseline": risk_runs[0]["baseline_name"],
            "time_saved_rate": s_json.get("risk_time_saved_rate"),
            "escape_rate": s_json.get("risk_escape_rate"),
            "apfd": s_json.get("risk_apfd"),
        }
    else:
        sections["risk_selection_stats"] = {
            "available": False,
            "status": "not available",
            "source": "benchmarks.db -> benchmark_runs (no risk runs)",
        }

    gen_rev_runs = [
        b for b in bench_rows if "gen_" in b["baseline_name"] or "review_" in b["baseline_name"]
    ]
    if gen_rev_runs:
        sections["generation_and_review_stats"] = {
            "available": True,
            "source": "benchmarks.db -> benchmark_runs (gen_* / review_* runs)",
            "run_count": len(gen_rev_runs),
            "baselines": [b["baseline_name"] for b in gen_rev_runs[:6]],
        }
    else:
        sections["generation_and_review_stats"] = {
            "available": False,
            "status": "not available",
            "source": "benchmarks.db -> benchmark_runs (no Phase 7 gen/review runs)",
        }

    if pending_reviews > 0 or review_findings_notes:
        sections["test_debt"] = {
            "available": True,
            "source": (
                "knowledge.db -> human_review_queue (status='pending') & "
                "explainability_records (code_review)"
            ),
            "pending_human_reviews": pending_reviews,
            "review_finding_notes": review_findings_notes[:10],
        }
    else:
        sections["test_debt"] = {
            "available": False,
            "status": "not available",
            "source": "knowledge.db -> human_review_queue / code_review (0 pending findings)",
        }

    # Rule-based deterministic recommendations
    recs: list[str] = []
    if pending_reviews > 0:
        recs.append(
            f"Resolve {pending_reviews} pending item(s) in human_review_queue "
            "(source: knowledge.db -> human_review_queue)."
        )
    if feedback_n < 30:
        recs.append(
            f"Collect at least 30 human heal feedback decisions before adapting confidence "
            f"threshold (currently n={feedback_n}; source: knowledge.db -> feedback_events)."
        )
    if not recs:
        recs.append(
            "No urgent threshold or debt action triggered from current persisted SQLite records."
        )
    sections["rule_based_recommendations"] = recs

    trend_status = (
        f"computed_over_{len(periods)}_periods" if len(periods) >= 2 else "insufficient history"
    )
    return sections, len(periods), trend_status


def generate_weekly_report(
    *,
    knowledge_db: Path,
    benchmarks_db: Path,
    out_dir: Path,
    period_days: int = 7,
    llm: LLMAdapter | None = None,
    prompts_dir: Path | None = None,
) -> WeeklyReportResult:
    """Compute weekly quality metrics from SQLite and render Markdown + HTML reports."""
    redactor = PIIRedactor()
    sections, distinct_periods, trend_status = _compute_weekly_sections(
        knowledge_db=Path(knowledge_db),
        benchmarks_db=Path(benchmarks_db),
        period_days=period_days,
        redactor=redactor,
    )

    narrative = (
        "Summary generated directly from persisted local benchmark and test runs on this host "
        "(not production CI)."
    )
    if llm is not None:
        p_dir = prompts_dir or (Path(__file__).resolve().parents[3] / "prompts")
        template = load_prompt(p_dir, "weekly_report_v1")
        sys_p, user_p = template.render(
            computed_facts=json.dumps(sections, indent=2, default=str)[:3000]
        )
        req = LLMRequest(
            prompt_version=template.version,
            system_prompt=sys_p,
            user_prompt=user_p,
            temperature=0.0,
        )
        try:
            parsed, _ = llm.complete_structured(req, WeeklyNarrativeOutput)
            clean_narr, _ = redactor.redact_text(parsed.narrative)
            if clean_narr.strip():
                narrative = clean_narr.strip()
        except Exception:
            pass

    now = datetime.now(UTC)
    md_lines: list[str] = [
        "# HealTriage-QA Weekly Quality Report",
        "",
        f"- **Generated At:** {now.isoformat()}",
        f"- **Window:** Last `{period_days}` day(s)",
        f"- **Trend Status:** `{trend_status}` (`{distinct_periods}` distinct period(s); "
        "requires >= 2 periods for multi-period trends)",
        "- **Data Provenance:** Metrics computed directly from local SQLite benchmark and test "
        "runs on this host (not from production CI).",
        "",
        f"## Summary Narrative\n\n{narrative}",
        "",
    ]
    section_titles = {
        "pass_rate_and_duration": "Pass Rate & Duration",
        "flaky_tests": "Flaky Tests",
        "heal_stats": "Heal Stats",
        "triage_category_mix": "Triage Category Mix",
        "risk_selection_stats": "Risk-Selection Stats",
        "generation_and_review_stats": "Generation & Code Review Stats",
        "test_debt": "Test Debt (Review Findings & Pending Queue)",
    }
    for key, title in section_titles.items():
        data = sections[key]
        md_lines.append(f"## {title}")
        md_lines.append("")
        md_lines.append(f"- **Source:** `{data['source']}`")
        if not data.get("available"):
            md_lines.append("- **Status:** not available")
        else:
            for field_k, field_v in data.items():
                if field_k in {"available", "source"}:
                    continue
                clean_v, _ = redactor.redact_text(str(field_v))
                md_lines.append(f"- **{field_k}:** `{clean_v}`")
        md_lines.append("")

    md_lines.append("## Rule-Based Recommendations")
    md_lines.append("")
    for rec in sections["rule_based_recommendations"]:
        clean_rec, _ = redactor.redact_text(str(rec))
        md_lines.append(f"- {clean_rec}")

    md_text = "\n".join(md_lines) + "\n"

    # Build strict HTML-escaped report (all dynamic text sanitized & escaped)
    html_blocks: list[str] = []
    for key, title in section_titles.items():
        data = sections[key]
        src_esc = html.escape(str(data["source"]))
        if not data.get("available"):
            body = "<p><strong>not available</strong></p>"
        else:
            items = []
            for field_k, field_v in data.items():
                if field_k in {"available", "source"}:
                    continue
                clean_v, _ = redactor.redact_text(str(field_v))
                items.append(
                    f"<li><strong>{html.escape(str(field_k))}:</strong> "
                    f"<code>{html.escape(clean_v)}</code></li>"
                )
            body = "<ul>" + "".join(items) + "</ul>"
        html_blocks.append(
            f"<section><h2>{html.escape(title)}</h2>"
            f"<p><em>Source: {src_esc}</em></p>{body}</section>"
        )

    rec_lis = "".join(
        f"<li>{html.escape(redactor.redact_text(str(r))[0])}</li>"
        for r in sections["rule_based_recommendations"]
    )
    html_text = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>HealTriage-QA Weekly Quality Report</title>
  <style>
    body {{ font-family: system-ui, sans-serif; margin: 2rem; color: #1f2937; }}
    section {{ margin: 1.25rem 0; padding: 1rem; border: 1px solid #d1d5db; border-radius: 6px; }}
  </style>
</head>
<body>
  <h1>HealTriage-QA Weekly Quality Report</h1>
  <p><strong>Generated:</strong> {html.escape(now.isoformat())} |
     <strong>Trend Status:</strong> {html.escape(trend_status)}</p>
  <p><em>Provenance: Computed from local SQLite benchmark and test runs on this host,
     not from production CI.</em></p>
  <p>{html.escape(narrative)}</p>
  {"".join(html_blocks)}
  <section><h2>Rule-Based Recommendations</h2><ul>{rec_lis}</ul></section>
</body>
</html>
"""

    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "weekly_report.md"
    html_path = out_dir / "weekly_report.html"
    md_path.write_text(md_text, encoding="utf-8")
    html_path.write_text(html_text, encoding="utf-8")

    store = KnowledgeStore(
        db_path=Path(knowledge_db),
        index_path=Path(knowledge_db).with_suffix(".faiss"),
        redactor=redactor,
    )
    store.record_report_generation(fmt="both", status="ok")

    return WeeklyReportResult(
        generated_at=now,
        period_days=period_days,
        markdown_path=md_path,
        html_path=html_path,
        trend_status=trend_status,
        distinct_periods=distinct_periods,
        sections=sections,
    )
