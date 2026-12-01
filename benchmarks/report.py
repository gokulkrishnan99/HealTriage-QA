"""Markdown benchmark table generator driven strictly by real BenchmarkStore data."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from benchmarks.schemas import BaselineSummary

BENCHMARK_START_MARKER = "<!-- BENCHMARK_TABLE_START -->"
BENCHMARK_END_MARKER = "<!-- BENCHMARK_TABLE_END -->"

_BASELINE_ROWS: tuple[tuple[str, str], ...] = (
    ("no_ai_retry:none", "No-AI Retry"),
    ("rules_only:none", "Rules-Only"),
    ("rules_llm:mock", "Rules + Mock LLM (CI)"),
    ("rules_llm:ollama", "Rules + Ollama (Local)"),
    ("rules_llm:anthropic", "Rules + Anthropic Claude"),
)


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "not yet measured"
    return f"{value * 100:.1f}%"


def render_readme_benchmark_table(results: Mapping[str, BaselineSummary]) -> str:
    """Render the README benchmark comparison table strictly from persisted runs."""
    lines = [
        "| Baseline / Configuration | Triage Accuracy (Macro F1) | Heal Success Rate | "
        "False-Heal Rate (Target ~0%) | Abstention Rate | Risk Time Saved / Escape Rate | "
        "Avg Latency / Cost per Decision |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    for key, display_name in _BASELINE_ROWS:
        summary = results.get(key)
        if summary is None:
            lines.append(
                f"| **{display_name}** | not yet measured | not yet measured | "
                f"not yet measured | not yet measured | not yet measured | not yet measured |"
            )
            continue

        triage_col = _fmt_pct(summary.triage_macro_f1)
        heal_col = (
            f"{summary.heal_success_rate * 100:.1f}% "
            f"({summary.valid_sanity_cases}/{summary.total_cases} valid)"
        )
        false_heal_col = f"{summary.false_heal_rate * 100:.1f}%"
        abstain_col = f"{summary.abstention_rate * 100:.1f}%"
        if summary.risk_time_saved_pct is not None and summary.risk_escape_rate is not None:
            risk_col = f"{summary.risk_time_saved_pct:.1f}% / {summary.risk_escape_rate * 100:.1f}%"
        else:
            risk_col = "not yet measured"
        perf_col = f"{summary.avg_latency_ms:.2f} ms / ${summary.avg_cost_usd:.4f}"

        lines.append(
            f"| **{display_name}** | {triage_col} | {heal_col} | "
            f"{false_heal_col} | {abstain_col} | {risk_col} | {perf_col} |"
        )

    return "\n".join(lines)


def render_threshold_sweep_table(summary: BaselineSummary) -> str:
    """Render a Markdown table for confidence threshold sweeps (0.50 to 0.95)."""
    lines = [
        f"### Threshold Sweep (`{summary.baseline_name}` / `{summary.provider}`)",
        "",
        "| Threshold | Attempted Heals | Heal Success Rate | False-Heal Rate | Abstention Rate |",
        "| :--- | :--- | :--- | :--- | :--- |",
    ]
    for point in summary.threshold_sweep:
        lines.append(
            f"| {point.threshold:.2f} | {point.attempted_heals}/{point.total_cases} | "
            f"{point.heal_success_rate * 100:.1f}% | {point.false_heal_rate * 100:.1f}% | "
            f"{point.abstention_rate * 100:.1f}% |"
        )
    return "\n".join(lines)


def update_readme_results(readme_path: Path, results: Mapping[str, BaselineSummary]) -> None:
    """Replace the benchmark table between markers in ``readme_path``."""
    content = readme_path.read_text(encoding="utf-8")
    if BENCHMARK_START_MARKER not in content or BENCHMARK_END_MARKER not in content:
        raise ValueError(
            f"README {readme_path} missing {BENCHMARK_START_MARKER}/{BENCHMARK_END_MARKER} markers"
        )
    table = render_readme_benchmark_table(results)
    replacement = f"{BENCHMARK_START_MARKER}\n{table}\n{BENCHMARK_END_MARKER}"
    pattern = re.compile(
        re.escape(BENCHMARK_START_MARKER) + r".*?" + re.escape(BENCHMARK_END_MARKER),
        flags=re.DOTALL,
    )
    updated = pattern.sub(lambda _: replacement, content, count=1)
    readme_path.write_text(updated, encoding="utf-8")
