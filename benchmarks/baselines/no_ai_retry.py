"""No-AI Retry baseline runner for the evaluation harness.

Re-runs the original broken locator up to ``max_retries`` times without AI
healing so the comparison table begins with a real empirical baseline.
Plain retry never abstains (``abstention_rate=None`` -> ``n/a`` in reports);
it either recovers the original locator or fails.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Sequence
from pathlib import Path

from playwright.sync_api import sync_playwright

from benchmarks.metrics import compute_healing_metrics, compute_threshold_sweep
from benchmarks.schemas import BaselineSummary, HealingBenchmarkCase, HealingCaseOutcome
from sentinel.engine.chaos_mutator import (
    ChaosDOMMutator,
    MutationSpec,
    verify_mutation_sanity,
)


def run_no_ai_retry_baseline(
    cases: Sequence[HealingBenchmarkCase],
    pages_dir: Path,
    *,
    max_retries: int = 2,
    provider: str = "none",
) -> BaselineSummary:
    """Execute the No-AI Retry baseline across all healing cases in headless Chromium."""
    outcomes: list[HealingCaseOutcome] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            for case in cases:
                fixture_file = pages_dir / case.page_fixture
                spec = MutationSpec(
                    mutation_id=case.case_id,
                    mutation_type=case.mutation_type,
                    target_selector=case.target_selector,
                    original_locator=case.original_locator,
                    seed=case.seed,
                    target_attribute=case.target_attribute,
                    replacement_text=case.replacement_text,
                    replacement_tag=case.replacement_tag,
                )
                mutator = ChaosDOMMutator([spec])

                context = browser.new_context()
                page = context.new_page()
                try:
                    url = f"https://benchmark.local/{case.page_fixture}"
                    truths = mutator.install(page, html_sources={url: fixture_file})
                    gt = truths[0]

                    page.goto(url, wait_until="domcontentloaded")
                    sanity = verify_mutation_sanity(page, gt)

                    t0 = time.perf_counter()
                    recovered = False
                    for _ in range(max_retries):
                        if page.locator(case.original_locator).count() == 1:
                            recovered = True
                            break
                    latency_ms = (time.perf_counter() - t0) * 1000.0

                    outcomes.append(
                        HealingCaseOutcome(
                            case_id=case.case_id,
                            mutation_type=case.mutation_type,
                            sanity_valid=sanity.valid,
                            healed=recovered and sanity.valid,
                            false_heal=False,
                            abstained=False,
                            confidence=0.0,
                            proposed_locator=case.original_locator if recovered else None,
                            latency_ms=round(latency_ms, 2),
                            cost_usd=0.0,
                            notes=sanity.detail,
                        )
                    )
                finally:
                    context.close()
        finally:
            browser.close()

    agg = compute_healing_metrics(outcomes)
    sweep = compute_threshold_sweep(outcomes)
    return BaselineSummary(
        run_id=f"no_ai_retry-{uuid.uuid4().hex[:8]}",
        baseline_name="no_ai_retry",
        provider=provider,
        total_cases=int(agg["total_cases"]),
        valid_sanity_cases=int(agg["valid_sanity_cases"]),
        heal_success_rate=float(agg["heal_success_rate"]),
        false_heal_rate=float(agg["false_heal_rate"]),
        abstention_rate=None,
        avg_latency_ms=float(agg["avg_latency_ms"]),
        avg_cost_usd=float(agg["avg_cost_usd"]),
        threshold_sweep=sweep,
        outcomes=outcomes,
    )
