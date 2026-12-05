"""Markdown benchmark table generator driven strictly by real BenchmarkStore data."""

from __future__ import annotations

import re
from collections.abc import Mapping
from pathlib import Path

from benchmarks.schemas import BaselineSummary

BENCHMARK_START_MARKER = "<!-- BENCHMARK_TABLE_START -->"
BENCHMARK_END_MARKER = "<!-- BENCHMARK_TABLE_END -->"

# Tuple: (store_key, display_name, supports_triage, supports_heal, supports_abstention)
_BASELINE_ROWS: tuple[tuple[str, str, bool, bool, bool], ...] = (
    ("majority_class:none", "Majority-Class (Triage Floor)", True, False, False),
    ("no_ai_retry:none", "No-AI Retry (Heal Floor)", False, True, False),
    ("dom_similarity_only:none", "DOM-Similarity Only (No Emb/LLM)", False, True, True),
    ("embeddings_only:hash", "Embeddings Only (HashEmbedder)", False, True, True),
    ("rules_only:none", "Rules-Only (Triage)", True, False, True),
    ("rules_llm:mock", "Rules + Mock LLM (Pipeline Validation)", True, True, True),
    ("rules_llm_wrong_mock:mock_wrong", "Wrong-LLM Gate Stress Test (Mock)", False, True, True),
    (
        "rules_llm_plausible_wrong:mock_plausible_wrong",
        "Plausible-Wrong LLM Gate Test (Mock)",
        False,
        True,
        True,
    ),
    ("rules_llm:ollama", "Rules + Ollama (Local)", True, True, True),
    ("rules_llm:anthropic", "Rules + Anthropic Claude", True, True, True),
)


def _format_triage(summary: BaselineSummary, supported: bool) -> str:
    if not supported:
        return "n/a"
    if summary.triage_heldout_macro_f1 is None:
        return "not yet measured"
    acc = (summary.triage_accuracy or 0.0) * 100.0
    f1 = summary.triage_heldout_macro_f1 * 100.0
    route = (summary.llm_routing_rate or 0.0) * 100.0
    return f"Acc {acc:.1f}% / Held-out F1 {f1:.1f}% (LLM {route:.0f}%)"


def _format_heal(summary: BaselineSummary, supported: bool) -> tuple[str, str]:
    if not supported:
        return "n/a", "n/a"
    if summary.heal_success_rate is None:
        return "not yet measured", "not yet measured"
    held = (
        f" / Held-out {summary.heal_heldout_success_rate * 100:.1f}%"
        if summary.heal_heldout_success_rate is not None
        else ""
    )
    heal_col = (
        f"{summary.heal_success_rate * 100:.1f}%{held} "
        f"({summary.valid_sanity_cases}/{summary.total_cases} valid)"
    )
    false_heal = (
        f"{summary.false_heal_rate * 100:.1f}%" if summary.false_heal_rate is not None else "n/a"
    )
    return heal_col, false_heal


def _format_abstention(summary: BaselineSummary, supported: bool) -> str:
    if not supported:
        return "n/a"
    if summary.abstention_rate is None:
        return "not yet measured"
    if summary.correct_abstention_rate is not None:
        return (
            f"{summary.abstention_rate * 100:.1f}% "
            f"(Impos {summary.correct_abstention_rate * 100:.0f}%)"
        )
    return f"{summary.abstention_rate * 100:.1f}%"


def _format_risk(summary: BaselineSummary) -> str:
    if summary.risk_time_saved_pct is None or summary.risk_escape_rate is None:
        if summary.baseline_name in {
            "majority_class",
            "no_ai_retry",
            "dom_similarity_only",
            "embeddings_only",
            "rules_only",
            "rules_llm_wrong_mock",
            "rules_llm_plausible_wrong",
        }:
            return "n/a"
        return "not yet measured"
    return f"{summary.risk_time_saved_pct:.1f}% / {summary.risk_escape_rate * 100:.1f}%"


def render_readme_benchmark_table(results: Mapping[str, BaselineSummary]) -> str:
    """Render the README benchmark comparison table strictly from persisted runs."""
    lines = [
        "| Baseline / Configuration | Triage (Held-Out Acc / F1 / LLM%) | Heal Success Rate | "
        "False-Heal Rate (Target ~0%) | Abstention Rate | Risk Time Saved / Escape Rate | "
        "Avg Latency / Cost per Decision |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]

    for key, display_name, has_triage, has_heal, has_abstain in _BASELINE_ROWS:
        summary = results.get(key)
        if summary is None:
            triage_col = "n/a" if not has_triage else "not yet measured"
            heal_col = "n/a" if not has_heal else "not yet measured"
            false_col = "n/a" if not has_heal else "not yet measured"
            abstain_col = "n/a" if not has_abstain else "not yet measured"
            risk_col = (
                "n/a"
                if key
                in {
                    "majority_class:none",
                    "no_ai_retry:none",
                    "dom_similarity_only:none",
                    "embeddings_only:hash",
                    "rules_only:none",
                    "rules_llm_wrong_mock:mock_wrong",
                    "rules_llm_plausible_wrong:mock_plausible_wrong",
                }
                else "not yet measured"
            )
            perf_col = "not yet measured"
            lines.append(
                f"| **{display_name}** | {triage_col} | {heal_col} | "
                f"{false_col} | {abstain_col} | {risk_col} | {perf_col} |"
            )
            continue

        triage_col = _format_triage(summary, has_triage)
        heal_col, false_col = _format_heal(summary, has_heal)
        abstain_col = _format_abstention(summary, has_abstain)
        risk_col = _format_risk(summary)
        perf_col = f"{summary.avg_latency_ms:.2f} ms / ${summary.avg_cost_usd:.4f}"

        lines.append(
            f"| **{display_name}** | {triage_col} | {heal_col} | "
            f"{false_col} | {abstain_col} | {risk_col} | {perf_col} |"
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


def render_healing_calibration_table(summary: BaselineSummary) -> str:
    """Render healing confidence reliability bins and ECE."""
    ece_str = f"{summary.heal_ece:.4f}" if summary.heal_ece is not None else "n/a"
    lines = [
        f"### Healing Confidence Calibration (`{summary.baseline_name}`, ECE={ece_str})",
        "",
        "| Confidence Bin | Count | Avg Confidence | Empirical Heal Rate |",
        "| :--- | :--- | :--- | :--- |",
    ]
    for b in summary.heal_calibration_bins:
        lines.append(
            f"| [{b.bin_lower:.1f}, {b.bin_upper:.1f}] | {b.count} | "
            f"{b.avg_confidence:.4f} | {b.empirical_accuracy * 100:.1f}% |"
        )
    return "\n".join(lines)


def render_healing_slices_markdown(summary: BaselineSummary) -> str:
    """Render per-mutation, per-page, decoy, and split-composition breakdown tables."""
    lines: list[str] = []
    if summary.split_composition:
        lines.extend(
            [
                "### Healing Split Composition",
                "",
                "| Split | Total | Standard Mutations | Decoy Cases | Impossible Cases |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for sp in summary.split_composition:
            lines.append(
                f"| `{sp.split}` | {sp.total} | {sp.standard_mutations} | "
                f"{sp.decoy_cases} | {sp.impossible_cases} ({sp.impossible_pct:.1f}%) |"
            )
        lines.append("")

    if summary.slice_by_mutation:
        lines.extend(
            [
                "### Per-Mutation Slice Breakdown",
                "",
                "| Mutation Type | Cases | Healed | Abstained | False-Healed | Heal Rate |",
                "| :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for sl in summary.slice_by_mutation:
            lines.append(
                f"| `{sl.slice_name}` | {sl.total} | {sl.healed} | {sl.abstained} | "
                f"{sl.false_healed} | {sl.heal_rate * 100:.1f}% |"
            )
        lines.append("")

    if summary.slice_by_page:
        lines.extend(
            [
                "### Per-Page & Decoy Slice Breakdown",
                "",
                "| Slice | Cases | Healed | Abstained | False-Healed | Heal Rate |",
                "| :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for sl in summary.slice_by_page:
            lines.append(
                f"| page:`{sl.slice_name}` | {sl.total} | {sl.healed} | {sl.abstained} | "
                f"{sl.false_healed} | {sl.heal_rate * 100:.1f}% |"
            )
        if summary.decoy_slice is not None:
            ds = summary.decoy_slice
            lines.append(
                f"| **decoy_subset** | {ds.total} | {ds.healed} | {ds.abstained} | "
                f"{ds.false_healed} | {ds.heal_rate * 100:.1f}% |"
            )
    return "\n".join(lines)


def render_risk_comparison_table(
    risk_results: Mapping[str, BaselineSummary],
    extra_stats: Mapping[str, Mapping[str, object]],
    *,
    prefix: str = "risk",
    title: str = (
        "### Phase 6 Simulated Change History (`is_simulated=True`, c037-c064, 28 Held-Out Commits)"
    ),
) -> str:
    """Render Phase 6 Risk-Based Test Selection 6-baseline held-out table."""
    order = (
        (f"{prefix}_run_all:none", "Run All (Full Suite Upper Bound)"),
        (f"{prefix}_random:none", "Random Selection (20-seed mean)"),
        (f"{prefix}_smoke_only:none", "Smoke-Only"),
        (f"{prefix}_path_heuristic:none", "Path Heuristic (Static Map + Smoke)"),
        (f"{prefix}_recently_failed:none", "Recently-Failed-First (+ Smoke)"),
        (f"{prefix}_agent:deterministic", "HealTriage Risk Agent (Causal + Flaky Filter)"),
    )
    sample_extra = next((extra_stats[k] for k, _ in order if k in extra_stats), {})
    tot_tests = int(sample_extra.get("total_tests", 108))  # type: ignore[call-overload]
    lines = [
        title,
        "",
        f"| Baseline | Avg Selected / {tot_tests} | Time Saved % | Recall (95% CI) | "
        "Escape Rate & Count (95% CI) | APFD |",
        "| :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for key, label in order:
        s = risk_results.get(key)
        st = extra_stats.get(key, {})
        if s is None:
            continue
        avg_sel = st.get("avg_selected", "n/a")
        rec_ci_raw = st.get("recall_ci", (0.0, 0.0))
        esc_ci_raw = st.get("escape_ci", (0.0, 0.0))
        assert isinstance(rec_ci_raw, tuple) and isinstance(esc_ci_raw, tuple)
        rec_pct = (s.risk_recall or 0.0) * 100.0
        esc_pct = (s.risk_escape_rate or 0.0) * 100.0
        esc_cnt = s.risk_escape_count or 0
        tot_f = s.risk_total_failing or 0
        apfd_str = f"{s.risk_apfd:.4f}" if s.risk_apfd is not None else "n/a"
        lines.append(
            f"| **{label}** | {avg_sel}/{tot_tests} | {(s.risk_time_saved_pct or 0.0):.1f}% | "
            f"{rec_pct:.1f}% ([{rec_ci_raw[0] * 100:.1f}%, {rec_ci_raw[1] * 100:.1f}%]) | "
            f"**{esc_pct:.1f}%** ({esc_cnt}/{tot_f}, "
            f"[{esc_ci_raw[0] * 100:.1f}%, {esc_ci_raw[1] * 100:.1f}%]) | {apfd_str} |"
        )
    return "\n".join(lines)


def render_code_review_report(reports: Mapping[str, object]) -> str:
    """Render Phase 7 Code Review Agent dev/held-out precision, recall, F1 & FPR."""
    lines: list[str] = [
        "### Phase 7 Code Review Agent Benchmark (44 Snippets: 20 Dev / 24 Held-Out)",
        "",
    ]
    for split_key in ("dev", "held_out"):
        rep = reports.get(split_key)
        if rep is None:
            continue
        lines.extend(
            [
                f"#### Split: `{split_key}` (Exact Match={rep.exact_match_rate * 100:.1f}%, "  # type: ignore[attr-defined]
                f"Macro-F1={rep.macro_f1 * 100:.1f}%, "  # type: ignore[attr-defined]
                f"Hard-Neg FPR={rep.false_positive_rate * 100:.1f}% "  # type: ignore[attr-defined]
                f"({rep.false_positives_on_clean}/{rep.hard_negatives}))",  # type: ignore[attr-defined]
                "",
                "| Rule ID | TP | FP | FN | Precision | Recall | F1 |",
                "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
            ]
        )
        for row in rep.per_rule:  # type: ignore[attr-defined]
            lines.append(
                f"| `{row.rule_id}` | {row.tp} | {row.fp} | {row.fn} | "
                f"{row.precision * 100:.1f}% | {row.recall * 100:.1f}% | {row.f1 * 100:.1f}% |"
            )
        lines.append("")
    return "\n".join(lines)


def render_generation_comparison_table(gen_results: Mapping[str, BaselineSummary]) -> str:
    """Render Phase 7 Test Generation benchmark (explicitly labeled mock pipeline validation)."""
    order = (
        ("gen_single_shot_no_gate:mock", "Single-Shot Mock (No Validation Gate)"),
        ("gen_full_pipeline:mock", "Full Pipeline + Gate (Mock LLM — Pipeline Validation)"),
        ("gen_wrong_llm:mock", "Wrong-LLM Gate Stress Test (Vacuous/Always-Pass/Sleep/Malicious)"),
    )
    lines = [
        "### Phase 7 Test Generation Benchmark (18 Stories — Mock LLM Pipeline Validation)",
        "",
        "| Baseline | Stories (Acc / Blk / Abs) | Tests Acc | Static Safe % | Clean Pass % | "
        "Mutation Kill Rate | Duplicate % | AC Cov % | Gate Rejects / Wrong Leaked |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for key, label in order:
        s = gen_results.get(key)
        if s is None:
            continue
        acc_s = s.gen_stories_accepted or 0
        blk_s = s.gen_stories_blocked or 0
        abs_s = s.gen_stories_abstained or 0
        t_acc = s.gen_tests_accepted_count or 0
        t_tot = t_acc + (s.gen_tests_rejected_count or 0)
        stat_p = (s.gen_static_pass_rate or 0.0) * 100.0
        cln_p = (s.gen_clean_pass_rate or 0.0) * 100.0
        kill_p = (s.gen_mutation_kill_rate or 0.0) * 100.0
        dup_p = (s.gen_duplicate_rate or 0.0) * 100.0
        ac_p = (s.gen_ac_coverage_rate or 0.0) * 100.0
        rej_cnt = s.gen_tests_rejected_count or 0
        leaked_str = (
            f" ({s.gen_wrong_caught} caught / {s.gen_wrong_leaked} leaked)"
            if s.baseline_name == "gen_wrong_llm"
            else ""
        )
        lines.append(
            f"| **{label}** | {acc_s} / {blk_s} / {abs_s} | {t_acc}/{t_tot} | {stat_p:.1f}% | "
            f"{cln_p:.1f}% | {kill_p:.1f}% | {dup_p:.1f}% | {ac_p:.1f}% | "
            f"{rej_cnt}{leaked_str} |"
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
