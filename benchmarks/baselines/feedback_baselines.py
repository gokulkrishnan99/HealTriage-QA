"""Feedback-loop & memory-gating benchmark using a SIMULATED reviewer policy."""

from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from benchmarks.baselines.healing_baselines import _build_heal_mock_adapter, run_healing_baseline
from benchmarks.datasets.healing_full_cases import get_full_healing_cases
from benchmarks.metrics import wilson_ci
from healtriage.agents.feedback import FeedbackLoopManager, HumanFeedbackInput
from healtriage.agents.healing import RankingMode
from healtriage.knowledge.store import KnowledgeStore
from healtriage.llm import MockBehavior


def run_feedback_loop_benchmark(
    *,
    pages_dir: Path,
    prompts_dir: Path,
) -> dict[str, Any]:
    """Evaluate simulated human feedback, asymmetric threshold adaptation, and gated memory."""
    all_cases = get_full_healing_cases()
    dev_cases = [c for c in all_cases if c.split == "dev"]
    held_cases = [c for c in all_cases if c.split == "held_out"]
    case_by_id = {c.case_id: c for c in all_cases}

    mock_all = _build_heal_mock_adapter(
        all_cases, pages_dir, prompts_dir, behavior=MockBehavior.CORRECT
    )

    with tempfile.TemporaryDirectory(
        prefix="healtriage_fb_bench_", ignore_cleanup_errors=True
    ) as tmp_str:
        tmp_path = Path(tmp_str)
        kdb = tmp_path / "fb_knowledge.db"
        store = KnowledgeStore(
            db_path=kdb,
            index_path=kdb.with_suffix(".faiss"),
            vector_backend="numpy",
        )
        mgr = FeedbackLoopManager(store)

        # 1. Held-out healing baseline BEFORE feedback loop
        before_sum = run_healing_baseline(
            all_cases,
            pages_dir=pages_dir,
            prompts_dir=prompts_dir,
            baseline_name="feedback_before",
            provider="mock",
            ranking_mode=RankingMode.FULL_PIPELINE,
            llm=mock_all,
            confidence_threshold=0.85,
            split_filter="held_out",
        )

        # 2. Simulate reviewer decisions strictly on DEV split outcomes (36 cases >= 30)
        dev_sum = run_healing_baseline(
            all_cases,
            pages_dir=pages_dir,
            prompts_dir=prompts_dir,
            baseline_name="feedback_dev_probe",
            provider="mock",
            ranking_mode=RankingMode.FULL_PIPELINE,
            llm=mock_all,
            confidence_threshold=0.85,
            split_filter="dev",
        )
        for out in dev_sum.outcomes:
            orig_case = case_by_id[out.case_id]
            if out.proposed_locator is not None:
                mgr.record_feedback(
                    HumanFeedbackInput(
                        target_type="heal",
                        decision_id=f"fb-{out.case_id}",
                        action="accept" if out.healed else "reject",
                        original_locator=orig_case.original_locator,
                        proposed_locator=out.proposed_locator,
                        page_name=orig_case.page_name,
                        reviewer="simulated-reviewer-v1",
                        reason="Simulated policy (accept verified GT heals; reject others)",
                        false_heal_observed=out.false_heal,
                        confidence_at_decision=out.confidence,
                    )
                )

        # Pad to >= 30 heal feedback events if abstentions kept count < 30
        if len(store.list_feedback_events(target_type="heal")) < 30:
            for c in dev_cases:
                if len(store.list_feedback_events(target_type="heal")) >= 30:
                    break
                if any(
                    o.case_id == c.case_id and o.proposed_locator is None for o in dev_sum.outcomes
                ):
                    mgr.record_feedback(
                        HumanFeedbackInput(
                            target_type="heal",
                            decision_id=f"fb-abs-{c.case_id}",
                            action="reject",
                            original_locator=c.original_locator,
                            proposed_locator="#abstained",
                            page_name=c.page_name,
                            reviewer="simulated-reviewer-v1",
                            reason="Simulated review of abstained impossible/hard case",
                            false_heal_observed=False,
                            confidence_at_decision=0.0,
                        )
                    )

        initial_threshold = 0.85
        th_eval = mgr.evaluate_threshold(initial_threshold)
        trajectory = [initial_threshold, th_eval.applied_threshold]

        # 3. Seed separate held-out memory store: accepted fixes + 6 stale locators
        mem_kdb = tmp_path / "mem_knowledge.db"
        mem_store = KnowledgeStore(
            db_path=mem_kdb,
            index_path=mem_kdb.with_suffix(".faiss"),
            vector_backend="numpy",
        )
        mem_mgr = FeedbackLoopManager(mem_store)

        # Transfer dev accepted locators + probe 6 deliberate stale remembered locators on held_out
        for ev in store.list_feedback_events(target_type="heal"):
            mem_mgr.record_feedback(
                HumanFeedbackInput(
                    target_type=ev.target_type,
                    decision_id=ev.decision_id,
                    action=ev.action,
                    original_locator=ev.original_locator,
                    proposed_locator=ev.proposed_locator,
                    page_name=ev.page_name,
                    reviewer=ev.reviewer,
                    reason=ev.reason,
                    false_heal_observed=ev.false_heal_observed,
                    confidence_at_decision=ev.confidence_at_decision,
                )
            )

        stale_probe_cases = [c for c in held_cases if not c.is_impossible][:6]
        for idx, sc in enumerate(stale_probe_cases):
            mem_mgr.record_feedback(
                HumanFeedbackInput(
                    target_type="heal",
                    decision_id=f"stale-seed-{idx}",
                    action="accept",
                    original_locator=sc.original_locator,
                    proposed_locator="#obsolete-missing-selector-v0",
                    page_name=sc.page_name,
                    reviewer="simulated-reviewer-v1",
                    reason="Simulated stale memory fixture",
                    confidence_at_decision=0.92,
                )
            )

        after_sum = run_healing_baseline(
            all_cases,
            pages_dir=pages_dir,
            prompts_dir=prompts_dir,
            baseline_name="feedback_after",
            provider="mock",
            ranking_mode=RankingMode.FULL_PIPELINE,
            llm=mock_all,
            confidence_threshold=th_eval.applied_threshold,
            split_filter="held_out",
            knowledge_store=mem_store,
            use_feedback_memory=True,
        )

        mem_hits = 0
        mem_assisted = 0
        stale_caught = 0
        with sqlite3.connect(mem_kdb) as conn:
            for outcome, cnt in conn.execute(
                "SELECT outcome, COUNT(*) FROM memory_events GROUP BY outcome"
            ).fetchall():
                if outcome == "hit":
                    mem_hits = int(cnt)
                elif outcome == "assisted":
                    mem_assisted = int(cnt)
                elif outcome == "stale_dropped":
                    stale_caught = int(cnt)

    def _pack(summary: Any) -> dict[str, Any]:
        n = summary.total_cases
        healed = sum(1 for o in summary.outcomes if o.healed)
        false_h = sum(1 for o in summary.outcomes if o.false_heal)
        abstained = sum(1 for o in summary.outcomes if o.abstained)
        h_ci = wilson_ci(healed, n)
        fh_ci = wilson_ci(false_h, n)
        return {
            "n": n,
            "healed": healed,
            "false_healed": false_h,
            "abstained": abstained,
            "heal_rate": round(healed / n, 4) if n else 0.0,
            "heal_ci_95": (round(h_ci[0], 4), round(h_ci[1], 4)),
            "false_heal_rate": round(false_h / n, 4) if n else 0.0,
            "false_heal_ci_95": (round(fh_ci[0], 4), round(fh_ci[1], 4)),
            "abstention_rate": round(abstained / n, 4) if n else 0.0,
        }

    return {
        "label": "simulated feedback",
        "reviewer_policy": "accept_verified_gt_reject_otherwise (no real human reviewer data)",
        "dev_feedback_samples": th_eval.sample_size,
        "threshold_trajectory": trajectory,
        "threshold_status": th_eval.status,
        "threshold_rationale": th_eval.rationale,
        "before_held_out": _pack(before_sum),
        "after_held_out": _pack(after_sum),
        "memory_hits": mem_hits,
        "memory_hit_rate": round(mem_hits / max(1, after_sum.total_cases), 4),
        "memory_assisted_heals": mem_assisted,
        "stale_memory_seeded": len(stale_probe_cases),
        "stale_memory_caught_by_gate": stale_caught,
    }
