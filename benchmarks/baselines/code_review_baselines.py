"""Phase 7 Code Review Agent benchmark across 44 labeled snippets (dev/held-out + P/R/F1/FPR)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Sequence

from pydantic import BaseModel, Field

from benchmarks.datasets.code_review_cases import (
    CodeReviewBenchmarkCase,
    get_code_review_benchmark_cases,
)
from benchmarks.metrics import wilson_ci
from benchmarks.schemas import BaselineSummary
from healtriage.agents.code_review import CodeReviewAgent

REVIEW_RULE_IDS: tuple[str, ...] = (
    "HEALTRIAGE-R001",
    "HEALTRIAGE-R002",
    "HEALTRIAGE-R003",
    "HEALTRIAGE-R004",
    "HEALTRIAGE-R005",
    "HEALTRIAGE-R006",
)


class RulePrecisionRecall(BaseModel):
    """Per-rule precision, recall, F1, and support on a review benchmark split."""

    rule_id: str
    tp: int = 0
    fp: int = 0
    fn: int = 0
    precision: float = 0.0
    recall: float = 0.0
    f1: float = 0.0


class CodeReviewBenchmarkReport(BaseModel):
    """Full dev/held-out breakdown returned by ``run_code_review_benchmark``."""

    split: str
    total_cases: int
    hard_negatives: int
    false_positives_on_clean: int
    false_positive_rate: float
    fpr_ci_95: tuple[float, float]
    exact_match_rate: float
    macro_f1: float
    per_rule: list[RulePrecisionRecall] = Field(default_factory=list)
    rule_finding_counts: dict[str, int] = Field(default_factory=dict)


def _evaluate_review_split(
    agent: CodeReviewAgent,
    cases: Sequence[CodeReviewBenchmarkCase],
    *,
    split: str,
) -> CodeReviewBenchmarkReport:
    tp = {r: 0 for r in REVIEW_RULE_IDS}
    fp = {r: 0 for r in REVIEW_RULE_IDS}
    fn = {r: 0 for r in REVIEW_RULE_IDS}
    finding_counts = {r: 0 for r in REVIEW_RULE_IDS}

    clean_total = 0
    clean_fp = 0
    exact_matches = 0

    for c in cases:
        res = agent.review(c.code, file_path=f"tests/review_bench/{c.case_id}.py")
        pred_rules = {f.rule_id for f in res.findings if f.rule_id in tp}
        gold_rules = set(c.expected_rules)
        for f in res.findings:
            if f.rule_id in finding_counts:
                finding_counts[f.rule_id] += 1

        if pred_rules == gold_rules:
            exact_matches += 1

        if c.is_hard_negative:
            clean_total += 1
            if pred_rules:
                clean_fp += 1

        for r in REVIEW_RULE_IDS:
            in_p = r in pred_rules
            in_g = r in gold_rules
            if in_p and in_g:
                tp[r] += 1
            elif in_p and not in_g:
                fp[r] += 1
            elif not in_p and in_g:
                fn[r] += 1

    per_rule: list[RulePrecisionRecall] = []
    f1s: list[float] = []
    for r in REVIEW_RULE_IDS:
        p = round(tp[r] / max(1, tp[r] + fp[r]), 4) if (tp[r] + fp[r]) > 0 else 1.0
        rec = round(tp[r] / max(1, tp[r] + fn[r]), 4) if (tp[r] + fn[r]) > 0 else 1.0
        f1 = round((2 * p * rec) / max(1e-9, p + rec), 4) if (p + rec) > 0 else 0.0
        f1s.append(f1)
        per_rule.append(
            RulePrecisionRecall(
                rule_id=r, tp=tp[r], fp=fp[r], fn=fn[r], precision=p, recall=rec, f1=f1
            )
        )

    fpr = round(clean_fp / max(1, clean_total), 4) if clean_total > 0 else 0.0
    return CodeReviewBenchmarkReport(
        split=split,
        total_cases=len(cases),
        hard_negatives=clean_total,
        false_positives_on_clean=clean_fp,
        false_positive_rate=fpr,
        fpr_ci_95=wilson_ci(clean_fp, clean_total),
        exact_match_rate=round(exact_matches / max(1, len(cases)), 4),
        macro_f1=round(sum(f1s) / max(1, len(f1s)), 4),
        per_rule=per_rule,
        rule_finding_counts=finding_counts,
    )


def run_code_review_benchmark() -> tuple[BaselineSummary, dict[str, CodeReviewBenchmarkReport]]:
    """Run deterministic-first CodeReviewAgent benchmark on dev and held_out splits."""
    t0 = time.perf_counter()
    cases = get_code_review_benchmark_cases()
    agent = CodeReviewAgent()

    dev_cases = [c for c in cases if c.split == "dev"]
    held_cases = [c for c in cases if c.split == "held_out"]

    dev_rep = _evaluate_review_split(agent, dev_cases, split="dev")
    held_rep = _evaluate_review_split(agent, held_cases, split="held_out")
    elapsed_ms = round(((time.perf_counter() - t0) * 1000.0) / max(1, len(cases)), 3)

    combined_rule_counts = {
        r: dev_rep.rule_finding_counts.get(r, 0) + held_rep.rule_finding_counts.get(r, 0)
        for r in REVIEW_RULE_IDS
    }
    summary = BaselineSummary(
        run_id=f"code_review-{uuid.uuid4().hex[:8]}",
        baseline_name="code_review_rules",
        provider="deterministic",
        total_cases=len(cases),
        valid_sanity_cases=len(cases),
        execution_mode="ast_regex_static_eval",
        avg_latency_ms=elapsed_ms,
        avg_cost_usd=0.0,
        review_dev_macro_f1=dev_rep.macro_f1,
        review_heldout_macro_f1=held_rep.macro_f1,
        review_false_positive_rate=held_rep.false_positive_rate,
        review_finding_counts=combined_rule_counts,
    )
    return summary, {"dev": dev_rep, "held_out": held_rep}
