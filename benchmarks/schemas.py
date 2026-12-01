"""Pydantic v2 schemas for the SentinelAI-QA evaluation harness."""

from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from sentinel.models import FailureCategory, MutationType


class HealingBenchmarkCase(BaseModel):
    """Single deterministic locator-healing fault-injection case."""

    case_id: str = Field(..., min_length=1)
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
    description: str = ""


class TriageBenchmarkCase(BaseModel):
    """Labeled failure triage benchmark case (used starting Phase 3)."""

    case_id: str = Field(..., min_length=1)
    expected_category: FailureCategory
    bundle_path: str = Field(..., min_length=1)
    description: str = ""


class HealingCaseOutcome(BaseModel):
    """Measured per-case result from running a healing baseline."""

    case_id: str = Field(..., min_length=1)
    mutation_type: MutationType
    sanity_valid: bool
    healed: bool
    false_heal: bool
    abstained: bool
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    proposed_locator: str | None = None
    latency_ms: float = Field(default=0.0, ge=0.0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    notes: str = ""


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


class BaselineSummary(BaseModel):
    """Aggregated benchmark run report persisted to JSON and SQLite."""

    run_id: str = Field(..., min_length=1)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    baseline_name: str = Field(..., min_length=1)
    provider: str = Field(..., min_length=1)
    total_cases: int = Field(..., ge=0)
    valid_sanity_cases: int = Field(..., ge=0)
    heal_success_rate: float = Field(..., ge=0.0, le=1.0)
    false_heal_rate: float = Field(..., ge=0.0, le=1.0)
    abstention_rate: float = Field(..., ge=0.0, le=1.0)
    avg_latency_ms: float = Field(..., ge=0.0)
    avg_cost_usd: float = Field(..., ge=0.0)
    triage_macro_f1: float | None = Field(default=None, ge=0.0, le=1.0)
    risk_time_saved_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    risk_escape_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    threshold_sweep: list[ThresholdSweepPoint] = Field(default_factory=list)
    outcomes: list[HealingCaseOutcome] = Field(default_factory=list)
