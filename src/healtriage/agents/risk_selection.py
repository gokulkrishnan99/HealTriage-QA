"""Risk-Based Test Selection Agent: causal history scoring, flaky separation, and safety nets.

All risk scores and test selections are 100% deterministic and explainable. When
an ``LLMAdapter`` is supplied, it may ONLY write the human-readable narrative
summary—never modify scores, rankings, or selected node IDs.
"""

from __future__ import annotations

import hashlib
import itertools
import time
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, Field

from healtriage.knowledge.store import KnowledgeStore
from healtriage.llm.base import LLMAdapter, LLMRequest
from healtriage.models import EvidencePointer, ExplainabilityRecord
from healtriage.observability.tracing import get_tracer


class RiskWeights(BaseModel):
    """Explicit linear weights fit on earlier development history."""

    file_mapping: float = 0.42
    co_failure: float = 0.25
    recent_failure: float = 0.18
    defect_history: float = 0.10
    flakiness_penalty: float = 0.22
    duration_bonus: float = 0.05


class TestHistoryRecord(BaseModel):
    """Single historical CI execution entry used causally to score future diffs."""

    __test__: ClassVar[bool] = False

    commit_index: int = Field(..., ge=0)
    commit_id: str = Field(..., min_length=1)
    changed_files: list[str] = Field(default_factory=list)
    failed_tests: list[str] = Field(default_factory=list)
    flaky_tests: list[str] = Field(default_factory=list)
    durations_s: dict[str, float] = Field(default_factory=dict)


class RiskTestMetadata(BaseModel):
    """Static metadata & baseline coverage map known for each test case."""

    node_id: str = Field(..., min_length=1)
    is_smoke: bool = False
    covered_files: list[str] = Field(default_factory=list)
    base_duration_s: float = Field(default=1.0, gt=0.0)


class SelectedTest(BaseModel):
    """Ranked test case with deterministic risk score and human-readable reason."""

    node_id: str = Field(..., min_length=1)
    risk_score: float = Field(..., ge=0.0, le=1.0)
    selected: bool
    is_smoke: bool = False
    is_flaky_suspected: bool = False
    flip_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    estimated_duration_s: float = Field(default=1.0, gt=0.0)
    reason: str = Field(..., min_length=1)


class RiskSelectionRequest(BaseModel):
    """Input request for selecting a high-risk regression subset for a diff."""

    diff_ref: str = "HEAD~1..HEAD"
    changed_files: list[str] = Field(default_factory=list)
    budget_tests: int | None = Field(default=None, ge=1)
    budget_seconds: float | None = Field(default=None, gt=0.0)
    run_number: int = Field(default=1, ge=1)
    current_commit_index: int | None = Field(default=None, ge=0)


class RiskSelectionResult(BaseModel):
    """Auditable selection decision emitted by ``RiskSelectionAgent``."""

    ranked_tests: list[SelectedTest]
    selected_node_ids: list[str]
    total_tests: int = Field(..., ge=0)
    selected_count: int = Field(..., ge=0)
    estimated_duration_s: float = Field(default=0.0, ge=0.0)
    full_suite_duration_s: float = Field(default=0.0, ge=0.0)
    estimated_time_saved_pct: float = Field(default=0.0, ge=0.0, le=100.0)
    fallback_triggered: bool = False
    fallback_reason: str | None = None
    narrative_summary: str
    explainability: ExplainabilityRecord


def compute_flip_rate(pass_fail_seq: Sequence[bool]) -> float:
    """Compute transition flip rate (pass <-> fail) across a sequence of recent runs."""
    if len(pass_fail_seq) < 2:
        return 0.0
    flips = sum(1 for a, b in itertools.pairwise(pass_fail_seq) if a != b)
    return round(flips / (len(pass_fail_seq) - 1), 4)


def fit_risk_weights(
    dev_history: Sequence[TestHistoryRecord],
    universe: Sequence[RiskTestMetadata],
) -> RiskWeights:
    """Fit bounded, deterministic feature weights strictly on earlier dev history."""
    if not dev_history or not universe:
        return RiskWeights()

    total_runs = len(dev_history)
    file_hit_failures = 0
    total_real_failures = 0
    co_fail_hits = 0
    recent_fail_hits = 0

    meta_map = {t.node_id: t for t in universe}
    seen_real_failures: dict[str, int] = {}

    for rec in dev_history:
        changed = set(rec.changed_files)
        flaky_set = set(rec.flaky_tests)
        real_fails = [nid for nid in rec.failed_tests if nid not in flaky_set]
        for nid in real_fails:
            total_real_failures += 1
            meta = meta_map.get(nid)
            if meta is not None and (changed & set(meta.covered_files)):
                file_hit_failures += 1
            if seen_real_failures.get(nid, 0) > 0:
                recent_fail_hits += 1
            if len(real_fails) > 1:
                co_fail_hits += 1
            seen_real_failures[nid] = seen_real_failures.get(nid, 0) + 1

    if total_real_failures == 0 or total_runs < 2:
        return RiskWeights()

    file_ratio = file_hit_failures / total_real_failures
    co_ratio = co_fail_hits / total_real_failures
    rec_ratio = recent_fail_hits / total_real_failures

    w_file = round(min(0.60, max(0.30, 0.35 + 0.25 * file_ratio)), 4)
    w_co = round(min(0.35, max(0.15, 0.15 + 0.20 * co_ratio)), 4)
    w_rec = round(min(0.25, max(0.10, 0.10 + 0.12 * rec_ratio)), 4)
    return RiskWeights(
        file_mapping=w_file,
        co_failure=w_co,
        recent_failure=w_rec,
        defect_history=0.10,
        flakiness_penalty=0.22,
        duration_bonus=0.05,
    )


class RiskSelectionAgent:
    """Agent 3: Deterministic risk-based test selection with strict causality and safety nets."""

    def __init__(
        self,
        *,
        universe: Sequence[RiskTestMetadata],
        history: Sequence[TestHistoryRecord] = (),
        weights: RiskWeights | None = None,
        knowledge_store: KnowledgeStore | None = None,
        llm: LLMAdapter | None = None,
        full_run_interval: int = 10,
        min_confidence: float = 0.25,
        flaky_window: int = 10,
        flaky_flip_threshold: float = 0.25,
    ) -> None:
        self._universe = list(universe)
        self._history = list(history)
        self._weights = weights or RiskWeights()
        self._knowledge_store = knowledge_store
        self._llm = llm
        self._full_run_interval = max(1, full_run_interval)
        self._min_confidence = min_confidence
        self._flaky_window = max(3, flaky_window)
        self._flaky_flip_threshold = flaky_flip_threshold

    def _causal_history(self, current_commit_index: int | None) -> list[TestHistoryRecord]:
        if current_commit_index is None:
            return sorted(self._history, key=lambda r: r.commit_index)
        return sorted(
            (r for r in self._history if r.commit_index < current_commit_index),
            key=lambda r: r.commit_index,
        )

    def select(self, request: RiskSelectionRequest) -> RiskSelectionResult:
        """Rank tests deterministically by risk and apply budget + safety-net rules."""
        tracer = get_tracer("healtriage.risk_selection")
        diff_hash = hashlib.sha256(",".join(sorted(request.changed_files)).encode()).hexdigest()[
            :12
        ]
        with tracer.start_as_current_span("healtriage.risk_select") as span:
            span.set_attribute("diff_hash", diff_hash)
            span.set_attribute("changed_file_count", len(request.changed_files))
            result = self._select_impl(request)
            span.set_attribute("total_tests", result.total_tests)
            span.set_attribute("selected_count", result.selected_count)
            span.set_attribute("fallback_triggered", result.fallback_triggered)
            span.set_attribute("time_saved_pct", result.estimated_time_saved_pct)
            return result

    def _select_impl(self, request: RiskSelectionRequest) -> RiskSelectionResult:
        t0 = time.perf_counter()
        causal_hist = self._causal_history(request.current_commit_index)
        changed_set = set(request.changed_files)
        all_node_ids = [t.node_id for t in self._universe]
        total_tests = len(self._universe)

        # Estimate per-test duration from latest observed duration or baseline
        est_durations: dict[str, float] = {t.node_id: t.base_duration_s for t in self._universe}
        for rec in causal_hist:
            for nid, dur in rec.durations_s.items():
                if dur > 0.0:
                    est_durations[nid] = float(dur)
        full_duration_s = round(sum(est_durations.values()), 3)

        # Safety Net 1 & 2: Cold start or Periodic full-run schedule
        if not causal_hist:
            return self._full_suite_result(
                request=request,
                est_durations=est_durations,
                full_duration_s=full_duration_s,
                fallback_reason="cold_start",
                reason_text="Cold start (zero prior run history): running full suite safely.",
                t0=t0,
            )
        if request.run_number > 0 and (request.run_number % self._full_run_interval == 0):
            return self._full_suite_result(
                request=request,
                est_durations=est_durations,
                full_duration_s=full_duration_s,
                fallback_reason="periodic_full_run",
                reason_text=(
                    f"Periodic full-run interval ({self._full_run_interval}) reached on "
                    f"run #{request.run_number}: running full suite."
                ),
                t0=t0,
            )

        # Build causal file -> non-flaky failure affinity, co-failure, recency & flip rates
        n_hist = len(causal_hist)
        recent_slice = causal_hist[-self._flaky_window :]
        file_fail_counts: dict[tuple[str, str], int] = {}
        file_seen_counts: dict[str, int] = {}
        recency_acc: dict[str, float] = {}
        real_fail_counts: dict[str, int] = {}
        flaky_suspected: set[str] = set()
        flip_rates: dict[str, float] = {}

        # First compute flip rates from recent pass/fail status sequences
        for meta in self._universe:
            nid = meta.node_id
            outcomes_seq = [
                (nid not in rec.failed_tests and nid not in rec.flaky_tests) for rec in recent_slice
            ]
            fr = compute_flip_rate(outcomes_seq)
            flip_rates[nid] = fr
            explicit_flaky = sum(1 for rec in recent_slice if nid in rec.flaky_tests)
            # Only classify as chronic flaky noise when flipping or repeatedly labeled flaky
            if fr >= self._flaky_flip_threshold or explicit_flaky >= 2:
                flaky_suspected.add(nid)

        for pos, rec in enumerate(causal_hist):
            age = (n_hist - 1) - pos
            decay = 0.85**age
            rec_flaky = set(rec.flaky_tests)
            for fpath in rec.changed_files:
                file_seen_counts[fpath] = file_seen_counts.get(fpath, 0) + 1
            for nid in rec.failed_tests:
                if nid in rec_flaky or nid in flaky_suspected:
                    continue
                real_fail_counts[nid] = real_fail_counts.get(nid, 0) + 1
                recency_acc[nid] = recency_acc.get(nid, 0.0) + decay
                for fpath in rec.changed_files:
                    key = (fpath, nid)
                    file_fail_counts[key] = file_fail_counts.get(key, 0) + 1

        max_real_fails = max(real_fail_counts.values(), default=1)
        max_recency = max(recency_acc.values(), default=1.0)
        max_dur = max(est_durations.values(), default=1.0)

        scored: list[SelectedTest] = []
        w = self._weights
        for meta in self._universe:
            nid = meta.node_id
            covered = set(meta.covered_files)
            static_overlap = (
                len(changed_set & covered) / max(1, len(covered))
                if changed_set and covered
                else 0.0
            )
            learned_co = 0.0
            if changed_set:
                co_vals = [
                    file_fail_counts.get((cf, nid), 0) / max(1, file_seen_counts.get(cf, 0))
                    for cf in changed_set
                ]
                learned_co = max(co_vals, default=0.0)

            recency_sig = recency_acc.get(nid, 0.0) / max(1e-6, max_recency)
            defect_sig = real_fail_counts.get(nid, 0) / max(1, max_real_fails)
            is_flaky = nid in flaky_suspected
            flaky_pen = flip_rates[nid] if is_flaky else 0.0
            dur_s = est_durations[nid]
            dur_bonus = max(0.0, 1.0 - (dur_s / max(0.1, max_dur)))

            raw_score = (
                w.file_mapping * static_overlap
                + w.co_failure * learned_co
                + w.recent_failure * recency_sig
                + w.defect_history * defect_sig
                + w.duration_bonus * dur_bonus
                - w.flakiness_penalty * flaky_pen
            )
            # Small deterministic baseline boost if directly mapped by static coverage
            if static_overlap > 0.0:
                raw_score = max(raw_score, 0.45)
            score = round(min(1.0, max(0.0, raw_score)), 4)

            reasons: list[str] = []
            if meta.is_smoke:
                reasons.append("smoke safety-net")
            if static_overlap > 0.0:
                reasons.append(f"file_map={static_overlap:.2f}")
            if learned_co > 0.0:
                reasons.append(f"co_fail={learned_co:.2f}")
            if defect_sig > 0.0:
                reasons.append(f"recent_fail={recency_sig:.2f}")
            if is_flaky:
                reasons.append(f"flaky_suppressed(flip={flip_rates[nid]:.2f})")
            if not reasons:
                reasons.append("baseline_low_risk")

            scored.append(
                SelectedTest(
                    node_id=nid,
                    risk_score=score,
                    selected=False,
                    is_smoke=meta.is_smoke,
                    is_flaky_suspected=is_flaky,
                    flip_rate=flip_rates[nid],
                    estimated_duration_s=dur_s,
                    reason=", ".join(reasons),
                )
            )

        # Deterministic ranking: score desc, node_id asc
        scored.sort(key=lambda item: (-item.risk_score, item.node_id))

        # Safety Net 3: fall back when changed_files present but top non-smoke score is low
        non_smoke_max = max((s.risk_score for s in scored if not s.is_smoke), default=0.0)
        if changed_set and non_smoke_max < self._min_confidence:
            return self._full_suite_result(
                request=request,
                est_durations=est_durations,
                full_duration_s=full_duration_s,
                fallback_reason="low_confidence",
                reason_text=(
                    f"Low risk confidence ({non_smoke_max:.2f} < {self._min_confidence:.2f}) "
                    f"for changed files {sorted(changed_set)[:3]}; running full suite."
                ),
                t0=t0,
                pre_scored=scored,
            )

        # Safety Net 4: Always select smoke tests, then greedy fill up to budget
        selected_set: set[str] = {s.node_id for s in scored if s.is_smoke}
        elapsed_budget = sum(s.estimated_duration_s for s in scored if s.node_id in selected_set)

        if request.budget_tests is None and request.budget_seconds is None:
            selected_set = set(all_node_ids)
        else:
            max_tests = request.budget_tests if request.budget_tests is not None else total_tests
            max_secs = request.budget_seconds if request.budget_seconds is not None else 1e12
            for item in scored:
                if item.node_id in selected_set:
                    continue
                if len(selected_set) >= max_tests:
                    break
                if elapsed_budget + item.estimated_duration_s > max_secs and len(selected_set) > 0:
                    continue
                selected_set.add(item.node_id)
                elapsed_budget += item.estimated_duration_s

        final_ranked: list[SelectedTest] = []
        selected_ids: list[str] = []
        sel_duration_s = 0.0
        for item in scored:
            is_sel = item.node_id in selected_set
            final_ranked.append(item.model_copy(update={"selected": is_sel}))
            if is_sel:
                selected_ids.append(item.node_id)
                sel_duration_s += item.estimated_duration_s

        sel_duration_s = round(sel_duration_s, 3)
        saved_pct = (
            round(max(0.0, (1.0 - (sel_duration_s / full_duration_s)) * 100.0), 2)
            if full_duration_s > 0.0
            else 0.0
        )

        # LLM may ONLY write narrative summary (never alters scores or selection)
        narrative = self._maybe_llm_narrative(
            diff_ref=request.diff_ref,
            changed_files=sorted(changed_set),
            selected_count=len(selected_ids),
            total_tests=total_tests,
            saved_pct=saved_pct,
        )

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        explainability = ExplainabilityRecord(
            decision_id=f"risk-{uuid.uuid4().hex[:10]}",
            agent_name="risk_selection",
            decision="risk_select",
            why=narrative,
            evidence=[
                EvidencePointer(
                    source="git_diff",
                    summary=(
                        f"{len(changed_set)} changed file(s): "
                        f"{', '.join(sorted(changed_set)[:5]) or 'none'}"
                    ),
                ),
                EvidencePointer(
                    source="causal_history",
                    summary=(
                        f"Scored {total_tests} tests using {n_hist} prior runs; "
                        f"suppressed {len(flaky_suspected)} chronic flaky test(s)."
                    ),
                ),
            ],
            confidence=round(non_smoke_max, 4),
            recommendation=(
                f"Execute {len(selected_ids)}/{total_tests} selected tests "
                f"(estimated {saved_pct:.1f}% time saved)"
            ),
            model="deterministic-risk-linear-v1",
            prompt_version="none",
            latency_ms=latency_ms,
        )
        if self._knowledge_store is not None:
            self._knowledge_store.record_decision(explainability)

        return RiskSelectionResult(
            ranked_tests=final_ranked,
            selected_node_ids=selected_ids,
            total_tests=total_tests,
            selected_count=len(selected_ids),
            estimated_duration_s=sel_duration_s,
            full_suite_duration_s=full_duration_s,
            estimated_time_saved_pct=saved_pct,
            fallback_triggered=False,
            fallback_reason=None,
            narrative_summary=narrative,
            explainability=explainability,
        )

    def _full_suite_result(
        self,
        *,
        request: RiskSelectionRequest,
        est_durations: dict[str, float],
        full_duration_s: float,
        fallback_reason: str,
        reason_text: str,
        t0: float,
        pre_scored: list[SelectedTest] | None = None,
    ) -> RiskSelectionResult:
        if pre_scored is not None:
            ranked = [s.model_copy(update={"selected": True}) for s in pre_scored]
        else:
            ranked = [
                SelectedTest(
                    node_id=t.node_id,
                    risk_score=1.0 if t.is_smoke else 0.5,
                    selected=True,
                    is_smoke=t.is_smoke,
                    estimated_duration_s=est_durations[t.node_id],
                    reason=f"fallback:{fallback_reason}",
                )
                for t in self._universe
            ]
        selected_ids = [s.node_id for s in ranked]
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        explainability = ExplainabilityRecord(
            decision_id=f"risk-{uuid.uuid4().hex[:10]}",
            agent_name="risk_selection",
            decision=f"full_suite_{fallback_reason}",
            why=reason_text,
            evidence=[
                EvidencePointer(
                    source="safety_net",
                    summary=f"Safety fallback triggered: {fallback_reason}",
                )
            ],
            confidence=0.2 if fallback_reason == "low_confidence" else 1.0,
            recommendation="Run full test suite to guarantee zero escape risk",
            model="deterministic-risk-linear-v1",
            prompt_version="none",
            latency_ms=latency_ms,
        )
        if self._knowledge_store is not None:
            self._knowledge_store.record_decision(explainability)

        return RiskSelectionResult(
            ranked_tests=ranked,
            selected_node_ids=selected_ids,
            total_tests=len(ranked),
            selected_count=len(selected_ids),
            estimated_duration_s=full_duration_s,
            full_suite_duration_s=full_duration_s,
            estimated_time_saved_pct=0.0,
            fallback_triggered=True,
            fallback_reason=fallback_reason,
            narrative_summary=reason_text,
            explainability=explainability,
        )

    def _maybe_llm_narrative(
        self,
        *,
        diff_ref: str,
        changed_files: list[str],
        selected_count: int,
        total_tests: int,
        saved_pct: float,
    ) -> str:
        default_text = (
            f"Selected {selected_count}/{total_tests} tests for diff {diff_ref} "
            f"({len(changed_files)} changed files), saving {saved_pct:.1f}% runtime."
        )
        if self._llm is None:
            return default_text
        try:
            resp = self._llm.complete(
                LLMRequest(
                    prompt_version="risk_narrative_v1",
                    system_prompt="Summarize the deterministic test selection concisely.",
                    user_prompt=default_text,
                    temperature=0.0,
                )
            )
            return resp.content.strip() or default_text
        except Exception:
            return default_text


def write_selected_tests_file(selected_node_ids: Sequence[str], output_path: Path) -> Path:
    """Write selected pytest node IDs (one per line) to ``output_path``."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        "\n".join(selected_node_ids) + ("\n" if selected_node_ids else ""), encoding="utf-8"
    )
    return out
