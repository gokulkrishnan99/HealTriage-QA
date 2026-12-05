"""No-AI Retry baseline runner for the evaluation harness.

Re-runs the original broken locator up to ``max_retries`` times without AI
healing so the comparison table begins with a real empirical baseline.
Plain retry never abstains (``abstention_rate=None`` -> ``n/a`` in reports);
it either recovers the original selector or fails.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Sequence
from pathlib import Path

from playwright.sync_api import Route, sync_playwright

from benchmarks.metrics import compute_healing_metrics, compute_threshold_sweep
from benchmarks.schemas import BaselineSummary, HealingBenchmarkCase, HealingCaseOutcome
from healtriage.engine.chaos_mutator import (
    ChaosDOMMutator,
    MutationSpec,
    inject_decoy_into_html,
    remove_element_from_html,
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
    dev_outcomes: list[HealingCaseOutcome] = []
    held_outcomes: list[HealingCaseOutcome] = []
    page_cache: dict[str, str] = {}

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()
        try:
            for case in cases:
                if case.page_fixture not in page_cache:
                    page_cache[case.page_fixture] = (pages_dir / case.page_fixture).read_text(
                        encoding="utf-8"
                    )
                base_html = page_cache[case.page_fixture]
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

                if case.is_impossible:
                    mutated_html = remove_element_from_html(base_html, case.target_selector)
                else:
                    mutated_html, _ = ChaosDOMMutator([spec]).mutate_html(base_html, spec)
                    if case.decoy_html:
                        mutated_html = inject_decoy_into_html(mutated_html, case.decoy_html)

                page.unroute_all(behavior="ignoreErrors")

                def _make_handler(html_payload: str):  # type: ignore[no-untyped-def]
                    def _handler(route: Route) -> None:
                        if route.request.resource_type == "document":
                            route.fulfill(
                                status=200,
                                headers={"content-type": "text/html; charset=utf-8"},
                                body=html_payload,
                            )
                        else:
                            route.abort()

                    return _handler

                url = f"https://benchmark.local/{case.page_fixture}"
                page.route("**/*", _make_handler(mutated_html))
                page.goto(url, wait_until="domcontentloaded")

                if case.is_impossible:
                    sanity_valid = page.locator(case.original_locator).count() == 0
                    sanity_detail = "ok" if sanity_valid else "removed element still matched"
                else:
                    _, gt = ChaosDOMMutator([spec]).mutate_html(base_html, spec)
                    sanity = verify_mutation_sanity(page, gt)
                    sanity_valid = sanity.valid
                    sanity_detail = sanity.detail

                t0 = time.perf_counter()
                recovered = False
                for _ in range(max_retries):
                    if page.locator(case.original_locator).count() == 1:
                        recovered = True
                        break
                latency_ms = (time.perf_counter() - t0) * 1000.0

                outcome = HealingCaseOutcome(
                    case_id=case.case_id,
                    mutation_type=case.mutation_type,
                    sanity_valid=sanity_valid,
                    healed=recovered and sanity_valid and not case.is_impossible,
                    false_heal=False,
                    abstained=False,
                    confidence=0.0,
                    proposed_locator=case.original_locator if recovered else None,
                    latency_ms=round(latency_ms, 2),
                    cost_usd=0.0,
                    notes=sanity_detail,
                )
                outcomes.append(outcome)
                if case.split == "dev":
                    dev_outcomes.append(outcome)
                else:
                    held_outcomes.append(outcome)
        finally:
            context.close()
            browser.close()

    agg = compute_healing_metrics(outcomes)
    dev_agg = compute_healing_metrics(dev_outcomes) if dev_outcomes else None
    held_agg = compute_healing_metrics(held_outcomes) if held_outcomes else None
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
        heal_dev_success_rate=float(dev_agg["heal_success_rate"]) if dev_agg else None,
        heal_heldout_success_rate=float(held_agg["heal_success_rate"]) if held_agg else None,
        heal_heldout_false_heal_rate=float(held_agg["false_heal_rate"]) if held_agg else None,
        execution_mode="offline_html_replay",
        avg_latency_ms=float(agg["avg_latency_ms"]),
        avg_cost_usd=float(agg["avg_cost_usd"]),
        threshold_sweep=sweep,
        outcomes=outcomes,
    )
