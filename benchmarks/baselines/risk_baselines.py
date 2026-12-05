"""Phase 6 Risk-Based Test Selection simulated replay & distribution-shift benchmarks."""

from __future__ import annotations

import random
import uuid
from collections.abc import Callable, Sequence
from pathlib import Path

from benchmarks.datasets.risk_replay_history import (
    ChangeSetRecord,
    TestCaseSpec,
    generate_shifted_simulated_change_history,
    generate_simulated_change_history,
)
from benchmarks.metrics import wilson_ci
from benchmarks.schemas import BaselineSummary
from healtriage.agents.risk_selection import (
    RiskSelectionAgent,
    RiskSelectionRequest,
    RiskTestMetadata,
    RiskWeights,
    TestHistoryRecord,
    fit_risk_weights,
)


def compute_apfd(ranked_node_ids: Sequence[str], failing_tests: Sequence[str]) -> float | None:
    """Compute Average Percentage of Faults Detected (APFD) over ``ranked_node_ids``."""
    n = len(ranked_node_ids)
    failures = set(failing_tests)
    m = len(failures)
    if n == 0 or m == 0:
        return None
    rank_pos = {nid: idx + 1 for idx, nid in enumerate(ranked_node_ids)}
    tf_sum = sum(rank_pos[nid] for nid in failures if nid in rank_pos)
    return round(min(1.0, max(0.0, 1.0 - (tf_sum / (n * m)) + (1.0 / (2.0 * n)))), 4)


def _to_history_records(commits: Sequence[ChangeSetRecord]) -> list[TestHistoryRecord]:
    return [
        TestHistoryRecord(
            commit_index=c.index,
            commit_id=c.commit_id,
            changed_files=list(c.changed_files),
            failed_tests=list(c.failing_tests) + list(c.flaky_failures),
            flaky_tests=list(c.flaky_failures),
            durations_s=dict(c.test_durations_s),
        )
        for c in commits
    ]


def _to_metadata(specs: Sequence[TestCaseSpec]) -> list[RiskTestMetadata]:
    return [
        RiskTestMetadata(
            node_id=s.node_id,
            is_smoke=s.is_smoke,
            covered_files=list(s.covered_files),
            base_duration_s=s.base_duration_s,
        )
        for s in specs
    ]


def _evaluate_ordering_baseline(
    *,
    baseline_name: str,
    provider: str,
    execution_mode: str,
    specs: Sequence[TestCaseSpec],
    heldout_commits: Sequence[ChangeSetRecord],
    budget_tests: int,
    rank_fn_factory: Callable[[ChangeSetRecord, int], tuple[list[str], list[str]]],
) -> tuple[BaselineSummary, list[tuple[str, str, str]]]:
    """Evaluate a baseline selector over held-out commits using identical metrics."""
    full_suite_dur = sum(sum(c.test_durations_s.values()) for c in heldout_commits)
    selected_dur = 0.0
    selected_counts: list[int] = []
    total_failing = 0
    total_caught = 0
    apfds: list[float] = []
    escaped_details: list[tuple[str, str, str]] = []

    for c in heldout_commits:
        selected, ranked_order = rank_fn_factory(c, budget_tests)
        selected_set = set(selected)
        selected_counts.append(len(selected_set))
        selected_dur += sum(c.test_durations_s.get(nid, 1.0) for nid in selected_set)

        real_fails = set(c.failing_tests)
        if real_fails:
            total_failing += len(real_fails)
            caught = real_fails & selected_set
            total_caught += len(caught)
            for missed_nid in sorted(real_fails - selected_set):
                escaped_details.append((c.commit_id, missed_nid, c.fault_kind))
            apfd = compute_apfd(ranked_order, list(real_fails))
            if apfd is not None:
                apfds.append(apfd)

    total_escaped = total_failing - total_caught
    time_saved_pct = (
        round(max(0.0, (1.0 - (selected_dur / full_suite_dur)) * 100.0), 2)
        if full_suite_dur > 0.0
        else 0.0
    )
    recall = round(total_caught / max(1, total_failing), 4) if total_failing > 0 else 1.0
    escape_rate = round(total_escaped / max(1, total_failing), 4) if total_failing > 0 else 0.0
    mean_apfd = round(sum(apfds) / max(1, len(apfds)), 4) if apfds else None
    esc_lo, esc_hi = wilson_ci(total_escaped, total_failing)

    summary = BaselineSummary(
        run_id=f"{baseline_name}-{uuid.uuid4().hex[:8]}",
        baseline_name=baseline_name,
        provider=provider,
        total_cases=len(heldout_commits),
        valid_sanity_cases=len(heldout_commits),
        execution_mode=execution_mode,
        avg_latency_ms=0.0,
        avg_cost_usd=0.0,
        risk_time_saved_pct=time_saved_pct,
        risk_escape_rate=escape_rate,
        false_heal_ci_95=(esc_lo, esc_hi),
        risk_recall=recall,
        risk_apfd=mean_apfd,
        risk_escape_count=total_escaped,
        risk_total_failing=total_failing,
    )
    return summary, escaped_details


def _run_suite_baselines(
    *,
    specs: Sequence[TestCaseSpec],
    all_commits: Sequence[ChangeSetRecord],
    weights: RiskWeights,
    dev_cutoff: int,
    budget_tests: int,
    prefix: str,
    execution_mode: str,
) -> tuple[
    dict[str, BaselineSummary],
    dict[str, dict[str, object]],
]:
    """Run all 6 selection baselines on ``all_commits[dev_cutoff:]``."""
    held_commits = [c for c in all_commits if c.index >= dev_cutoff]
    meta_list = _to_metadata(specs)
    history_records = _to_history_records(all_commits)
    all_node_ids = [s.node_id for s in specs]
    smoke_ids = [s.node_id for s in specs if s.is_smoke]

    results: dict[str, BaselineSummary] = {}
    extra_stats: dict[str, dict[str, object]] = {}
    escaped_by_key: dict[str, list[tuple[str, str, str]]] = {}

    k_all = f"{prefix}_run_all:none"
    results[k_all], escaped_by_key[k_all] = _evaluate_ordering_baseline(
        baseline_name=f"{prefix}_run_all",
        provider="none",
        execution_mode=execution_mode,
        specs=specs,
        heldout_commits=held_commits,
        budget_tests=len(specs),
        rank_fn_factory=lambda _c, _b: (all_node_ids, all_node_ids),
    )

    rand_recalls: list[float] = []
    rand_escapes: list[float] = []
    rand_apfds: list[float] = []
    rand_saved: list[float] = []
    rand_escaped_cnts: list[int] = []
    rand_tot_fail = 0
    for s_idx in range(20):
        rng = random.Random(1000 + s_idx)

        def _rand_fn(
            _c: ChangeSetRecord, b: int, r: random.Random = rng
        ) -> tuple[list[str], list[str]]:
            order = list(all_node_ids)
            r.shuffle(order)
            return order[:b], order

        summ, _ = _evaluate_ordering_baseline(
            baseline_name=f"{prefix}_random_20seeds",
            provider="none",
            execution_mode=execution_mode,
            specs=specs,
            heldout_commits=held_commits,
            budget_tests=budget_tests,
            rank_fn_factory=_rand_fn,
        )
        rand_recalls.append(summ.risk_recall or 0.0)
        rand_escapes.append(summ.risk_escape_rate or 0.0)
        rand_apfds.append(summ.risk_apfd or 0.0)
        rand_saved.append(summ.risk_time_saved_pct or 0.0)
        rand_escaped_cnts.append(summ.risk_escape_count or 0)
        rand_tot_fail = summ.risk_total_failing or 0

    avg_rand_esc = round(sum(rand_escapes) / 20.0, 4)
    avg_rand_esc_cnt = round(sum(rand_escaped_cnts) / 20.0)
    k_rand = f"{prefix}_random:none"
    results[k_rand] = BaselineSummary(
        run_id=f"{prefix}_random-{uuid.uuid4().hex[:8]}",
        baseline_name=f"{prefix}_random",
        provider="none",
        total_cases=len(held_commits),
        valid_sanity_cases=len(held_commits),
        execution_mode=execution_mode,
        avg_latency_ms=0.0,
        avg_cost_usd=0.0,
        risk_time_saved_pct=round(sum(rand_saved) / 20.0, 2),
        risk_escape_rate=avg_rand_esc,
        false_heal_ci_95=wilson_ci(avg_rand_esc_cnt, rand_tot_fail),
        risk_recall=round(sum(rand_recalls) / 20.0, 4),
        risk_apfd=round(sum(rand_apfds) / 20.0, 4),
        risk_escape_count=avg_rand_esc_cnt,
        risk_total_failing=rand_tot_fail,
    )
    escaped_by_key[k_rand] = []

    k_smoke = f"{prefix}_smoke_only:none"
    results[k_smoke], escaped_by_key[k_smoke] = _evaluate_ordering_baseline(
        baseline_name=f"{prefix}_smoke_only",
        provider="none",
        execution_mode=execution_mode,
        specs=specs,
        heldout_commits=held_commits,
        budget_tests=len(smoke_ids),
        rank_fn_factory=lambda _c, _b: (
            smoke_ids,
            smoke_ids + [n for n in all_node_ids if n not in set(smoke_ids)],
        ),
    )

    def _path_fn(c: ChangeSetRecord, b: int) -> tuple[list[str], list[str]]:
        changed = set(c.changed_files)
        scored = sorted(
            specs,
            key=lambda sp: (
                0 if sp.is_smoke else 1,
                -(len(changed & set(sp.covered_files))),
                sp.node_id,
            ),
        )
        order = [sp.node_id for sp in scored]
        return order[:b], order

    k_path = f"{prefix}_path_heuristic:none"
    results[k_path], escaped_by_key[k_path] = _evaluate_ordering_baseline(
        baseline_name=f"{prefix}_path_heuristic",
        provider="none",
        execution_mode=execution_mode,
        specs=specs,
        heldout_commits=held_commits,
        budget_tests=budget_tests,
        rank_fn_factory=_path_fn,
    )

    def _recent_fn(c: ChangeSetRecord, b: int) -> tuple[list[str], list[str]]:
        prior = [h for h in all_commits if h.index < c.index]
        counts: dict[str, int] = {}
        for h in prior[-15:]:
            for nid in [*h.failing_tests, *h.flaky_failures]:
                counts[nid] = counts.get(nid, 0) + 1
        scored = sorted(
            specs,
            key=lambda sp: (0 if sp.is_smoke else 1, -counts.get(sp.node_id, 0), sp.node_id),
        )
        order = [sp.node_id for sp in scored]
        return order[:b], order

    k_rec = f"{prefix}_recently_failed:none"
    results[k_rec], escaped_by_key[k_rec] = _evaluate_ordering_baseline(
        baseline_name=f"{prefix}_recently_failed",
        provider="none",
        execution_mode=execution_mode,
        specs=specs,
        heldout_commits=held_commits,
        budget_tests=budget_tests,
        rank_fn_factory=_recent_fn,
    )

    agent = RiskSelectionAgent(
        universe=meta_list,
        history=history_records,
        weights=weights,
        full_run_interval=999,
        min_confidence=0.10,
    )
    agent_sel_sizes: list[int] = []

    def _agent_fn(c: ChangeSetRecord, b: int) -> tuple[list[str], list[str]]:
        res = agent.select(
            RiskSelectionRequest(
                diff_ref=c.commit_id,
                changed_files=list(c.changed_files),
                budget_tests=b,
                run_number=c.index + 1,
                current_commit_index=c.index,
            )
        )
        agent_sel_sizes.append(res.selected_count)
        return res.selected_node_ids, [t.node_id for t in res.ranked_tests]

    k_agent = f"{prefix}_agent:deterministic"
    results[k_agent], escaped_by_key[k_agent] = _evaluate_ordering_baseline(
        baseline_name=f"{prefix}_agent",
        provider="deterministic",
        execution_mode=execution_mode,
        specs=specs,
        heldout_commits=held_commits,
        budget_tests=budget_tests,
        rank_fn_factory=_agent_fn,
    )

    avg_sizes = {
        k_all: len(specs),
        k_rand: budget_tests,
        k_smoke: len(smoke_ids),
        k_path: budget_tests,
        k_rec: budget_tests,
        k_agent: round(sum(agent_sel_sizes) / max(1, len(agent_sel_sizes)), 1),
    }
    for k, summ in results.items():
        rec = summ.risk_recall or 0.0
        esc = summ.risk_escape_rate or 0.0
        esc_cnt = summ.risk_escape_count or 0
        tot_f = summ.risk_total_failing or 0
        rec_cnt = tot_f - esc_cnt
        extra_stats[k] = {
            "avg_selected": avg_sizes[k],
            "total_tests": len(specs),
            "recall_ci": wilson_ci(rec_cnt, tot_f),
            "escape_ci": wilson_ci(esc_cnt, tot_f),
            "recall_pct": round(rec * 100.0, 1),
            "escape_pct": round(esc * 100.0, 1),
            "escaped_details": escaped_by_key[k],
        }

    return results, extra_stats


def run_all_phase6_risk_baselines(
    repo_root: Path,
    *,
    dev_cutoff: int = 36,
    budget_tests: int = 32,
) -> tuple[dict[str, BaselineSummary], dict[str, dict[str, object]]]:
    """Run all 6 held-out risk selection baselines on the simulated change history."""
    specs, all_commits = generate_simulated_change_history(repo_root, seed=42)
    dev_commits = [c for c in all_commits if c.index < dev_cutoff]
    weights = fit_risk_weights(_to_history_records(dev_commits), _to_metadata(specs))
    return _run_suite_baselines(
        specs=specs,
        all_commits=all_commits,
        weights=weights,
        dev_cutoff=dev_cutoff,
        budget_tests=budget_tests,
        prefix="risk",
        execution_mode="simulated_change_history",
    )


def run_shifted_phase6_risk_baselines(
    repo_root: Path,
    *,
    dev_cutoff: int = 36,
    budget_tests: int = 32,
) -> tuple[dict[str, BaselineSummary], dict[str, dict[str, object]]]:
    """Evaluate distribution-shift slice (seed 1337, +12 tests, drift) with zero re-tuning."""
    base_specs, base_commits = generate_simulated_change_history(repo_root, seed=42)
    dev_commits = [c for c in base_commits if c.index < dev_cutoff]
    # Fit weights strictly on original dev split (zero re-tuning on distribution shift)
    weights = fit_risk_weights(_to_history_records(dev_commits), _to_metadata(base_specs))
    shifted_specs, shifted_commits = generate_shifted_simulated_change_history(repo_root, seed=1337)
    return _run_suite_baselines(
        specs=shifted_specs,
        all_commits=shifted_commits,
        weights=weights,
        dev_cutoff=dev_cutoff,
        budget_tests=budget_tests,
        prefix="risk_shift",
        execution_mode="simulated_distribution_shift",
    )
