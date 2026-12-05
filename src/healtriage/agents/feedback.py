"""Human feedback log, gate-protected memory, and asymmetric threshold adaptation."""

from __future__ import annotations

import math
import time
import uuid

from pydantic import BaseModel, Field

from healtriage.knowledge.store import (
    FeedbackEventRecord,
    KnowledgeStore,
    ThresholdAuditRecord,
)
from healtriage.models import EvidencePointer, ExplainabilityRecord

THRESHOLD_MIN = 0.70
THRESHOLD_MAX = 0.95
MIN_FEEDBACK_SAMPLES = 30
TARGET_FALSE_HEAL_UPPER = 0.05


def wilson_upper_bound(successes: int, total: int, z: float = 1.96) -> float:
    """Compute the upper bound of a two-sided Wilson score 95% confidence interval."""
    if total <= 0:
        return 1.0
    p = max(0.0, min(1.0, successes / total))
    denom = 1.0 + (z * z) / total
    center = p + (z * z) / (2.0 * total)
    margin = z * math.sqrt((p * (1.0 - p) + (z * z) / (4.0 * total)) / total)
    return min(1.0, (center + margin) / denom)


class HumanFeedbackInput(BaseModel):
    """Validated human feedback payload for accept / reject / edit actions."""

    target_type: str = Field(..., pattern="^(heal|triage)$")
    decision_id: str = Field(..., min_length=1, max_length=120)
    action: str = Field(..., pattern="^(accept|reject|edit)$")
    reviewer: str = Field(..., min_length=1, max_length=80)
    reason: str = Field(default="", max_length=500)
    original_locator: str = Field(default="", max_length=300)
    proposed_locator: str = Field(default="", max_length=300)
    edited_locator: str = Field(default="", max_length=300)
    triage_label: str = Field(default="", max_length=64)
    page_name: str = Field(default="", max_length=80)
    false_heal_observed: bool = False
    confidence_at_decision: float | None = Field(default=None, ge=0.0, le=1.0)


class ThresholdEvaluationResult(BaseModel):
    """Structured outcome of asymmetric confidence-threshold evaluation."""

    previous_threshold: float = Field(..., ge=THRESHOLD_MIN, le=THRESHOLD_MAX)
    recommended_threshold: float = Field(..., ge=THRESHOLD_MIN, le=THRESHOLD_MAX)
    applied_threshold: float = Field(..., ge=THRESHOLD_MIN, le=THRESHOLD_MAX)
    direction: str = Field(..., pattern="^(tighten|loosen|hold)$")
    status: str = Field(
        ...,
        pattern="^(auto_applied|pending_approval|approved|no_change|insufficient_feedback)$",
    )
    auto_applied: bool
    human_approved: bool
    sample_size: int = Field(..., ge=0)
    observed_false_heal_rate: float = Field(..., ge=0.0, le=1.0)
    wilson_upper_bound: float = Field(..., ge=0.0, le=1.0)
    rationale: str = Field(..., min_length=1)
    audit_record: ThresholdAuditRecord
    explainability: ExplainabilityRecord


class FeedbackLoopManager:
    """Append-only feedback collector and bounded asymmetric threshold adapter."""

    def __init__(self, knowledge_store: KnowledgeStore) -> None:
        self._store = knowledge_store

    def record_feedback(self, item: HumanFeedbackInput) -> FeedbackEventRecord:
        """Append one human decision cleanly into SQLite and locator memory."""
        event = FeedbackEventRecord(
            feedback_id=f"fb-{uuid.uuid4().hex[:12]}",
            target_type=item.target_type,
            decision_id=item.decision_id,
            action=item.action,
            original_locator=item.original_locator,
            proposed_locator=item.proposed_locator,
            edited_locator=item.edited_locator,
            triage_label=item.triage_label,
            page_name=item.page_name,
            reviewer=item.reviewer,
            reason=item.reason,
            false_heal_observed=item.false_heal_observed,
            confidence_at_decision=item.confidence_at_decision,
        )
        return self._store.append_feedback_event(event)

    def evaluate_threshold(
        self,
        current_threshold: float,
        *,
        min_samples: int = MIN_FEEDBACK_SAMPLES,
        target_false_heal_upper: float = TARGET_FALSE_HEAL_UPPER,
        human_approved_loosen: bool = False,
        step_size: float = 0.05,
    ) -> ThresholdEvaluationResult:
        """Recommend (and selectively auto-apply) asymmetric threshold updates.

        Rules enforced deterministically:
        1. Threshold is always clamped to ``[0.70, 0.95]``.
        2. Fewer than ``min_samples`` (default 30) heal feedback events ->
           ``insufficient_feedback`` and zero change.
        3. Uses Wilson 95% upper bound on observed false heals (or rejected heals)
           to tighten automatically, whereas loosening requires explicit
           ``human_approved_loosen=True`` AND zero observed false heals.
        4. Every recommendation and change emits an ``ExplainabilityRecord`` and
           an immutable ``threshold_audit_log`` row.
        """
        t0 = time.perf_counter()
        bounded_curr = round(max(THRESHOLD_MIN, min(THRESHOLD_MAX, current_threshold)), 4)
        events = self._store.list_feedback_events(target_type="heal", limit=2000)
        n = len(events)
        false_heals = sum(1 for e in events if e.false_heal_observed)
        observed_rate = round((false_heals / n) if n > 0 else 0.0, 4)
        upper = round(wilson_upper_bound(false_heals, n), 4)

        if n < min_samples:
            direction = "hold"
            recommended = bounded_curr
            applied = bounded_curr
            status = "insufficient_feedback"
            auto_applied = False
            human_approved = False
            rationale = (
                f"insufficient feedback: observed n={n} heal feedback events "
                f"(< minimum {min_samples}); threshold held at {bounded_curr:.2f}."
            )
        elif upper > target_false_heal_upper and false_heals > 0:
            # Unsafe upper bound with real false heals -> tighten automatically
            direction = "tighten"
            recommended = round(min(THRESHOLD_MAX, bounded_curr + step_size), 4)
            if recommended > bounded_curr:
                applied = recommended
                status = "auto_applied"
                auto_applied = True
                human_approved = False
                rationale = (
                    f"Tightened threshold {bounded_curr:.2f} -> {applied:.2f}: "
                    f"observed false heals={false_heals}/{n} ({observed_rate * 100:.1f}%, "
                    f"Wilson upper={upper * 100:.1f}% > {target_false_heal_upper * 100:.1f}%)."
                )
            else:
                direction = "hold"
                applied = bounded_curr
                status = "no_change"
                auto_applied = False
                human_approved = False
                rationale = (
                    f"Threshold already at ceiling {THRESHOLD_MAX:.2f}; cannot tighten further "
                    f"(false heals={false_heals}/{n}, Wilson upper={upper * 100:.1f}%)."
                )
        else:
            # Check if confidence variation actually distinguishes outcomes before loosening
            confs = [
                e.confidence_at_decision for e in events if e.confidence_at_decision is not None
            ]
            accept_cnt = sum(1 for e in events if e.action == "accept")
            spread = (max(confs) - min(confs)) if len(confs) >= 2 else 0.0
            can_consider_loosen = (
                false_heals == 0
                and upper <= target_false_heal_upper
                and bounded_curr > THRESHOLD_MIN
                and spread >= 0.10
                and accept_cnt >= min_samples
            )
            if can_consider_loosen and any(
                (e.confidence_at_decision or 1.0) < bounded_curr
                for e in events
                if e.action == "accept"
            ):
                direction = "loosen"
                recommended = round(max(THRESHOLD_MIN, bounded_curr - step_size), 4)
                if human_approved_loosen:
                    applied = recommended
                    status = "approved"
                    auto_applied = False
                    human_approved = True
                    rationale = (
                        f"Human approved loosening threshold {bounded_curr:.2f} -> {applied:.2f} "
                        f"(n={n}, 0 false heals, Wilson upper={upper * 100:.1f}%)."
                    )
                else:
                    applied = bounded_curr
                    status = "pending_approval"
                    auto_applied = False
                    human_approved = False
                    rationale = (
                        f"Recommend loosening {bounded_curr:.2f} -> {recommended:.2f} "
                        f"(n={n}, 0 false heals, Wilson upper={upper * 100:.1f}%); "
                        "explicit human approval required before applying."
                    )
            else:
                direction = "hold"
                recommended = bounded_curr
                applied = bounded_curr
                status = "no_change"
                auto_applied = False
                human_approved = False
                rationale = (
                    f"No threshold change justified at {bounded_curr:.2f} (n={n}, "
                    f"false heals={false_heals}, Wilson upper={upper * 100:.1f}%, "
                    f"confidence spread={spread:.2f}); confidence is not separating safe/unsafe."
                )

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        audit_id = f"th-{uuid.uuid4().hex[:10]}"
        exp_id = f"exp-{uuid.uuid4().hex[:10]}"
        explainability = ExplainabilityRecord(
            decision_id=exp_id,
            agent_name="feedback_threshold_adapter",
            decision=f"{direction}:{status}",
            why=rationale,
            evidence=[
                EvidencePointer(
                    source="feedback_events",
                    summary=(
                        f"n={n} heal feedback events, false_heals={false_heals}, "
                        f"wilson_upper={upper:.4f}"
                    ),
                )
            ],
            confidence=round(max(0.0, min(1.0, 1.0 - upper)), 4),
            recommendation=f"threshold={applied:.2f} ({status})",
            model="deterministic-wilson-policy",
            prompt_version="none",
            latency_ms=latency_ms,
        )
        audit = ThresholdAuditRecord(
            audit_id=audit_id,
            previous_threshold=bounded_curr,
            recommended_threshold=recommended,
            applied_threshold=applied,
            direction=direction,
            status=status,
            auto_applied=auto_applied,
            human_approved=human_approved,
            sample_size=n,
            observed_false_heal_rate=observed_rate,
            wilson_upper_bound=upper,
            reason=rationale,
            explainability_id=exp_id,
        )
        self._store.record_decision(explainability)
        self._store.record_threshold_audit(audit)

        return ThresholdEvaluationResult(
            previous_threshold=bounded_curr,
            recommended_threshold=recommended,
            applied_threshold=applied,
            direction=direction,
            status=status,
            auto_applied=auto_applied,
            human_approved=human_approved,
            sample_size=n,
            observed_false_heal_rate=observed_rate,
            wilson_upper_bound=upper,
            rationale=rationale,
            audit_record=audit,
            explainability=explainability,
        )
