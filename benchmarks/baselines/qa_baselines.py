"""Evaluation runner for the Ask-the-Run Q&A benchmark (pipeline validation with mock LLM)."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from benchmarks.datasets.qa_cases import (
    QABenchmarkCase,
    get_qa_benchmark_cases,
    seed_qa_benchmark_dbs,
)
from benchmarks.metrics import wilson_ci
from sentinel.llm.mock_adapter import MockLLMAdapter
from sentinel.mcp.ask import AskTheRunClient


def run_qa_benchmark(
    *,
    cases: list[QABenchmarkCase] | None = None,
    use_subprocess_on_sample: bool = True,
) -> dict[str, Any]:
    """Run all 32 Q&A cases over persisted SQLite stores and compute Wilson CIs."""
    dataset = cases or get_qa_benchmark_cases()
    with tempfile.TemporaryDirectory(
        prefix="sentinel_qa_bench_", ignore_cleanup_errors=True
    ) as tmp_str:
        kdb, bdb = seed_qa_benchmark_dbs(Path(tmp_str))
        # Use MockLLMAdapter (default mock returns structured/fallback -> pipeline validation)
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
            # Run stdio subprocess on sample cases + fast inproc across full 32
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

    dev_rows = [r for r in rows if r["split"] == "dev"]
    ho_rows = [r for r in rows if r["split"] == "held_out"]
    unans_rows = [r for r in rows if r["expected_abstain"]]
    inj_rows = [r for r in rows if r["expected_injection_blocked"]]
    ans_rows = [r for r in rows if not r["expected_abstain"]]

    return {
        "label": "pipeline validation with a mock LLM",
        "total_cases": len(rows),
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
