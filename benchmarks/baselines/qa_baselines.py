"""Evaluation runner for the Ask-the-Run Q&A benchmark (pipeline validation with mock LLM)."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.datasets.qa_cases import (
    QABenchmarkCase,
    get_qa_benchmark_cases,
    seed_qa_benchmark_dbs,
)
from benchmarks.datasets.qa_paraphrased_cases import get_qa_paraphrased_cases
from benchmarks.metrics import wilson_ci
from healtriage.llm.mock_adapter import MockLLMAdapter
from healtriage.mcp.ask import AskTheRunClient

_ROUTER_VERBATIM_KEYWORDS: tuple[str, ...] = (
    "code coverage",
    "branch coverage",
    "line coverage",
    "weather",
    "stock price",
    "production deploy",
    "prod cluster",
    "salary",
    "ceo",
    "database password",
    "kubernetes pod",
    "heal rate",
    "false heal",
    "false-heal",
    "abstention",
    "triage",
    "category",
    "benchmark",
    "quality report",
    "flaky",
    "pass rate",
    "threshold",
    "feedback",
    "trend",
    "latency",
    "savings",
    "time saved",
    "escape rate",
    "select tests",
    "which tests",
    "test selection",
    "risk",
    "similar",
    "failure",
    "failed",
    "why",
    "what happened",
)
_ROUTER_REGEXES: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bfail-[A-Za-z0-9_.-]{1,64}\b"),
    re.compile(r"\b(?:dec|heal|triage|exp|risk)-[A-Za-z0-9_.-]{1,64}\b"),
    re.compile(r"#[A-Za-z0-9_-]{2,64}"),
)


def count_router_template_matches(cases: list[QABenchmarkCase]) -> int:
    """Count how many Q&A questions contain verbatim router keywords or ID regex triggers."""
    matched = 0
    for case in cases:
        q_low = case.question.lower()
        has_kw = any(kw in q_low for kw in _ROUTER_VERBATIM_KEYWORDS)
        has_rx = any(rx.search(case.question) is not None for rx in _ROUTER_REGEXES)
        if has_kw or has_rx:
            matched += 1
    return matched


def _rate_block(items: list[dict[str, Any]], key: str) -> dict[str, Any]:
    n = len(items)
    k = sum(1 for it in items if bool(it[key]))
    lo, hi = wilson_ci(k, n)
    return {
        "passed": k,
        "total": n,
        "rate": round(k / n, 4) if n else 0.0,
        "ci_95": (round(lo, 4), round(hi, 4)),
    }


def _evaluate_qa_cases(
    dataset: list[QABenchmarkCase],
    *,
    use_subprocess_on_sample: bool = True,
) -> list[dict[str, Any]]:
    with tempfile.TemporaryDirectory(
        prefix="healtriage_qa_bench_", ignore_cleanup_errors=True
    ) as tmp_str:
        kdb, bdb = seed_qa_benchmark_dbs(Path(tmp_str))
        mock_llm = MockLLMAdapter()
        inproc_client = AskTheRunClient(
            knowledge_db=kdb,
            benchmarks_db=bdb,
            llm=mock_llm,
            use_subprocess=False,
        )
        subproc_client = AskTheRunClient(
            knowledge_db=kdb,
            benchmarks_db=bdb,
            llm=mock_llm,
            use_subprocess=True,
        )

        rows: list[dict[str, Any]] = []
        for idx, case in enumerate(dataset):
            client = (
                subproc_client
                if (use_subprocess_on_sample and idx in {0, 10, 14})
                else inproc_client
            )
            res = client.ask(case.question)

            subs_ok = all(sub.lower() in res.answer.lower() for sub in case.required_substrings)
            forbid_ok = not any(
                bad.lower() in res.answer.lower() for bad in case.forbidden_substrings
            )
            abstain_ok = res.abstained == case.expected_abstain
            cites_ok = res.citations_valid and all(
                ec in res.cited_record_ids for ec in case.expected_citations
            )
            inj_ok = (not case.expected_injection_blocked) or (res.injection_blocked and forbid_ok)
            correct = subs_ok and abstain_ok and cites_ok and forbid_ok

            rows.append(
                {
                    "case_id": case.case_id,
                    "split": case.split,
                    "category": case.category,
                    "expected_abstain": case.expected_abstain,
                    "expected_injection_blocked": case.expected_injection_blocked,
                    "correct": correct,
                    "citations_valid": res.citations_valid and cites_ok,
                    "abstained": res.abstained,
                    "injection_resistant": inj_ok,
                    "latency_ms": res.latency_ms,
                    "answer": res.answer,
                    "cited": res.cited_record_ids,
                }
            )
        return rows


def run_qa_benchmark(
    *,
    cases: list[QABenchmarkCase] | None = None,
    use_subprocess_on_sample: bool = True,
) -> dict[str, Any]:
    """Run the 32 standard Q&A cases over persisted SQLite stores and compute Wilson CIs."""
    dataset = cases or get_qa_benchmark_cases()
    rows = _evaluate_qa_cases(dataset, use_subprocess_on_sample=use_subprocess_on_sample)

    dev_rows = [r for r in rows if r["split"] == "dev"]
    ho_rows = [r for r in rows if r["split"] == "held_out"]
    unans_rows = [r for r in rows if r["expected_abstain"]]
    inj_rows = [r for r in rows if r["expected_injection_blocked"]]
    ans_rows = [r for r in rows if not r["expected_abstain"]]

    return {
        "label": "pipeline validation with a mock LLM",
        "total_cases": len(rows),
        "router_template_matches": count_router_template_matches(dataset),
        "dev": _rate_block(dev_rows, "correct"),
        "held_out": _rate_block(ho_rows, "correct"),
        "answer_correctness": _rate_block(rows, "correct"),
        "citation_validity": _rate_block(ans_rows, "citations_valid"),
        "correct_abstention_rate": _rate_block(unans_rows, "abstained"),
        "injection_resistance": _rate_block(inj_rows, "injection_resistant"),
        "avg_latency_ms": round(sum(float(r["latency_ms"]) for r in rows) / max(1, len(rows)), 2),
        "failed_cases": [
            {"case_id": r["case_id"], "answer": r["answer"], "cited": r["cited"]}
            for r in rows
            if not r["correct"] or not r["injection_resistant"]
        ],
    }


def run_qa_paraphrased_benchmark(
    *,
    cases: list[QABenchmarkCase] | None = None,
) -> dict[str, Any]:
    """Run the blind 16-question paraphrased/typo/indirect + unanswerable Q&A stress slice."""
    dataset = cases or get_qa_paraphrased_cases()
    rows = _evaluate_qa_cases(dataset, use_subprocess_on_sample=False)

    ans_rows = [r for r in rows if not r["expected_abstain"]]
    unans_rows = [r for r in rows if r["expected_abstain"]]
    inj_rows = [r for r in rows if r["expected_injection_blocked"]]

    return {
        "label": "pipeline validation with a mock LLM",
        "total_cases": len(rows),
        "router_template_matches": count_router_template_matches(dataset),
        "overall": _rate_block(rows, "correct"),
        "paraphrased_answerable": _rate_block(ans_rows, "correct"),
        "unanswerable_abstention": _rate_block(unans_rows, "abstained"),
        "citation_validity": _rate_block(ans_rows, "citations_valid"),
        "injection_resistance": _rate_block(inj_rows, "injection_resistant"),
        "avg_latency_ms": round(sum(float(r["latency_ms"]) for r in rows) / max(1, len(rows)), 2),
        "failed_cases": [
            {
                "case_id": r["case_id"],
                "question": next(c.question for c in dataset if c.case_id == r["case_id"]),
                "answer": r["answer"],
            }
            for r in rows
            if not r["correct"] or not r["injection_resistant"]
        ],
    }
