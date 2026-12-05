"""Pydantic v2 schemas for the HealTriage-QA evaluation harness."""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from healtriage.models import FailureCategory, MutationType


class HealingBenchmarkCase(BaseModel):
    """Single deterministic locator-healing fault-injection case."""

    case_id: str = Field(..., min_length=1)
    split: str = Field(default="dev", pattern="^(dev|held_out)$")
    page_name: str = Field(..., min_length=1)
    page_fixture: str = Field(..., min_length=1)
    mutation_type: MutationType
    target_selector: str = Field(..., min_length=1)
    original_locator: str = Field(..., min_length=1)
    seed: int = 42
    target_attribute: str | None = None
    replacement_text: str | None = None
    replacement_tag: str | None = None
    intended_action: str = "click"
    action_value: str | None = None
    expected_action_state: str = ""
    is_impossible: bool = False
    is_decoy: bool = False
    is_adversarial: bool = False
    decoy_html: str | None = None
    decoy_container_selector: str | None = None
    description: str = ""


class TriageBenchmarkCase(BaseModel):
    """Labeled failure triage benchmark case with split and provenance metadata."""

    case_id: str = Field(..., min_length=1)
    split: str = Field(..., pattern="^(dev|held_out)$")
    expected_category: FailureCategory
    provenance: str = Field(..., min_length=1)
    is_ambiguous: bool = False
    is_adversarial: bool = False
    description: str = ""


class HealingCaseOutcome(BaseModel):
    """Measured per-case result from running a healing baseline."""

    case_id: str = Field(..., min_length=1)
    mutation_type: MutationType
    page_name: str = ""
    split: str = "dev"
    is_decoy: bool = False
    is_impossible: bool = False
    sanity_valid: bool
    healed: bool
    false_heal: bool
    abstained: bool
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    proposed_locator: str | None = None
    failed_gates: list[str] = Field(default_factory=list)
    latency_ms: float = Field(default=0.0, ge=0.0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    notes: str = ""


class HealingSliceMetrics(BaseModel):
    """Per-slice healing outcome counts and rates (by mutation type, page, or decoys)."""

    slice_name: str = Field(..., min_length=1)
    total: int = Field(..., ge=0)
    healed: int = Field(..., ge=0)
    abstained: int = Field(..., ge=0)
    false_healed: int = Field(..., ge=0)
    heal_rate: float = Field(..., ge=0.0, le=1.0)
    false_heal_rate: float = Field(..., ge=0.0, le=1.0)
    abstention_rate: float = Field(..., ge=0.0, le=1.0)


class SplitComposition(BaseModel):
    """Breakdown of dataset composition per split (dev vs held_out)."""

    split: str = Field(..., min_length=1)
    total: int = Field(..., ge=0)
    standard_mutations: int = Field(..., ge=0)
    decoy_cases: int = Field(..., ge=0)
    impossible_cases: int = Field(..., ge=0)
    impossible_pct: float = Field(..., ge=0.0, le=100.0)


class ThresholdSweepPoint(BaseModel):
    """Heal-rate vs. false-heal-rate vs. abstention-rate at a confidence threshold."""

    threshold: float = Field(..., ge=0.0, le=1.0)
    total_cases: int = Field(..., ge=0)
    attempted_heals: int = Field(..., ge=0)
    heal_success_rate: float = Field(..., ge=0.0, le=1.0)
    false_heal_rate: float = Field(..., ge=0.0, le=1.0)
    abstention_rate: float = Field(..., ge=0.0, le=1.0)


class CategoryClassificationMetrics(BaseModel):
    """Precision, recall, and F1 for a single FailureCategory."""

    category: str
    support: int = Field(..., ge=0)
    precision: float = Field(..., ge=0.0, le=1.0)
    recall: float = Field(..., ge=0.0, le=1.0)
    f1: float = Field(..., ge=0.0, le=1.0)


class ClassificationMetrics(BaseModel):
    """Multi-class classification summary with per-category breakdown and matrix."""

    total: int = Field(..., ge=0)
    accuracy: float = Field(..., ge=0.0, le=1.0)
    macro_f1: float = Field(..., ge=0.0, le=1.0)
    labels: list[str] = Field(default_factory=list)
    per_category: list[CategoryClassificationMetrics] = Field(default_factory=list)
    confusion_matrix: list[list[int]] = Field(default_factory=list)


class CalibrationBin(BaseModel):
    """Single bin in a confidence calibration reliability diagram."""

    bin_lower: float = Field(..., ge=0.0, le=1.0)
    bin_upper: float = Field(..., ge=0.0, le=1.0)
    count: int = Field(..., ge=0)
    avg_confidence: float = Field(..., ge=0.0, le=1.0)
    empirical_accuracy: float = Field(..., ge=0.0, le=1.0)


class BaselineSummary(BaseModel):
    """Aggregated benchmark run report persisted to JSON and SQLite.

    Fields that do not apply to a given baseline (e.g. ``abstention_rate`` for
    plain retry or ``heal_success_rate`` for triage-only baselines) remain ``None``
    and render as ``n/a`` in the comparison table.
    """

    run_id: str = Field(..., min_length=1)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    baseline_name: str = Field(..., min_length=1)
    provider: str = Field(..., min_length=1)
    total_cases: int = Field(..., ge=0)
    valid_sanity_cases: int = Field(..., ge=0)
    heal_success_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    heal_ci_95: tuple[float, float] | None = None
    false_heal_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    false_heal_ci_95: tuple[float, float] | None = None
    abstention_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    correct_abstention_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    heal_then_action_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    heal_dev_success_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    heal_heldout_success_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    heal_heldout_false_heal_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    wrong_llm_caught: int = Field(default=0, ge=0)
    wrong_llm_leaked: int = Field(default=0, ge=0)
    execution_mode: str = "offline_html_replay"
    avg_latency_ms: float = Field(..., ge=0.0)
    avg_cost_usd: float = Field(..., ge=0.0)
    triage_accuracy: float | None = Field(default=None, ge=0.0, le=1.0)
    triage_dev_macro_f1: float | None = Field(default=None, ge=0.0, le=1.0)
    triage_heldout_macro_f1: float | None = Field(default=None, ge=0.0, le=1.0)
    triage_ece: float | None = Field(default=None, ge=0.0, le=1.0)
    llm_routing_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    triage_dev_metrics: ClassificationMetrics | None = None
    triage_heldout_metrics: ClassificationMetrics | None = None
    calibration_bins: list[CalibrationBin] = Field(default_factory=list)
    heal_ece: float | None = Field(default=None, ge=0.0, le=1.0)
    heal_calibration_bins: list[CalibrationBin] = Field(default_factory=list)
    slice_by_mutation: list[HealingSliceMetrics] = Field(default_factory=list)
    slice_by_page: list[HealingSliceMetrics] = Field(default_factory=list)
    decoy_slice: HealingSliceMetrics | None = None
    split_composition: list[SplitComposition] = Field(default_factory=list)
    gate_rejection_counts: dict[str, int] = Field(default_factory=dict)
    risk_time_saved_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    risk_escape_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    risk_recall: float | None = Field(default=None, ge=0.0, le=1.0)
    risk_apfd: float | None = Field(default=None, ge=0.0, le=1.0)
    risk_escape_count: int | None = Field(default=None, ge=0)
    risk_total_failing: int | None = Field(default=None, ge=0)
    review_dev_macro_f1: float | None = Field(default=None, ge=0.0, le=1.0)
    review_heldout_macro_f1: float | None = Field(default=None, ge=0.0, le=1.0)
    review_false_positive_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    review_finding_counts: dict[str, int] = Field(default_factory=dict)
    gen_stories_total: int | None = Field(default=None, ge=0)
    gen_stories_accepted: int | None = Field(default=None, ge=0)
    gen_stories_blocked: int | None = Field(default=None, ge=0)
    gen_stories_abstained: int | None = Field(default=None, ge=0)
    gen_static_pass_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    gen_clean_pass_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    gen_mutation_kill_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    gen_duplicate_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    gen_ac_coverage_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    gen_tests_accepted_count: int | None = Field(default=None, ge=0)
    gen_tests_rejected_count: int | None = Field(default=None, ge=0)
    gen_rejection_reasons: dict[str, int] = Field(default_factory=dict)
    gen_wrong_caught: int | None = Field(default=None, ge=0)
    gen_wrong_leaked: int | None = Field(default=None, ge=0)
    gen_dev_mutation_kill_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    gen_heldout_mutation_kill_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    threshold_sweep: list[ThresholdSweepPoint] = Field(default_factory=list)
    outcomes: list[HealingCaseOutcome] = Field(default_factory=list)
