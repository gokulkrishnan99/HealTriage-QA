"""Core Pydantic v2 domain contracts for HealTriage-QA.

All agent outputs, validation gates, explainability records, and target
application profiles flow through these typed contracts so every decision is
auditable, serializable, and schema-validated.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Self

from pydantic import BaseModel, Field, model_validator


class LLMProvider(StrEnum):
    """Supported pluggable LLM backends."""

    MOCK = "mock"
    ANTHROPIC = "anthropic"
    OLLAMA = "ollama"


class FailureCategory(StrEnum):
    """Deterministic taxonomy for test failure triage."""

    LOCATOR = "locator"
    BACKEND = "backend"
    ENVIRONMENT = "environment"
    DATA = "data"
    ASSERTION = "assertion"
    PRODUCT_DEFECT = "product_defect"
    FLAKY = "flaky"


class MutationType(StrEnum):
    """Supported Chaos DOM Mutator breakage categories."""

    ID_RENAME = "id_rename"
    CLASS_CHANGE = "class_change"
    ATTRIBUTE_REMOVAL = "attribute_removal"
    TEXT_CHANGE = "text_change"
    ELEMENT_MOVED = "element_moved"
    WRAPPER_ADDED = "wrapper_added"
    TAG_REPLACED = "tag_replaced"


class HealMode(StrEnum):
    """Safety policy controlling how validated heals are surfaced."""

    OFF = "off"
    SUGGEST_PATCH = "suggest_patch"
    HUMAN_REVIEW = "human_review"


class DecisionAction(StrEnum):
    """Actionable outcome recommended by an agent."""

    AUTO_PATCH = "auto_patch"
    HUMAN_REVIEW = "human_review"
    ABSTAIN = "abstain"
    ESCALATE_BUG = "escalate_bug"
    RETRY_FLAKY = "retry_flaky"


MANDATORY_HEAL_GATES: tuple[str, ...] = (
    "unique_match",
    "visible",
    "enabled",
    "actionable",
    "action_succeeds",
    "post_action_state_matches",
)


class EvidencePointer(BaseModel):
    """Reference to an artifact or deterministic signal backing a decision."""

    source: str = Field(..., min_length=1, description="Signal source, e.g. har, dom, stacktrace")
    summary: str = Field(..., min_length=1, description="Concise factual summary of the evidence")
    artifact_path: str | None = Field(
        default=None, description="Relative path to screenshot, HAR, trace, or DOM snapshot"
    )
    snippet: str | None = Field(default=None, description="Redacted relevant excerpt")


class ValidationCheckResult(BaseModel):
    """Single deterministic check executed inside a validation gate."""

    name: str = Field(..., min_length=1)
    passed: bool
    detail: str = ""


class ValidationGateResult(BaseModel):
    """Aggregated deterministic validation gate result.

    Invariants enforced at validation time: ``passed`` may only be ``True``
    when at least one check ran, every check passed, and ``rejection_reasons``
    is empty.
    """

    checks: list[ValidationCheckResult] = Field(default_factory=list)
    passed: bool = False
    rejection_reasons: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _enforce_gate_invariant(self) -> Self:
        if self.passed:
            if not self.checks:
                raise ValueError("ValidationGateResult cannot pass with zero checks")
            failed = [c.name for c in self.checks if not c.passed]
            if failed:
                raise ValueError(
                    f"ValidationGateResult marked passed=True despite failed checks: {failed}"
                )
            if self.rejection_reasons:
                raise ValueError(
                    "ValidationGateResult marked passed=True despite non-empty rejection_reasons"
                )
        return self

    @classmethod
    def from_checks(
        cls,
        checks: list[ValidationCheckResult],
        required_gates: tuple[str, ...] = MANDATORY_HEAL_GATES,
    ) -> ValidationGateResult:
        """Build a ValidationGateResult and verify all required gates are present and green."""
        check_map = {check.name: check for check in checks}
        reasons: list[str] = []

        for gate in required_gates:
            if gate not in check_map:
                reasons.append(f"missing required gate: {gate}")

        for check in checks:
            if not check.passed:
                detail_suffix = f" ({check.detail})" if check.detail else ""
                reasons.append(f"gate failed: {check.name}{detail_suffix}")

        return cls(
            checks=checks,
            passed=bool(checks) and len(reasons) == 0,
            rejection_reasons=reasons,
        )


class ExplainabilityRecord(BaseModel):
    """Auditable decision record emitted by every HealTriage-QA agent."""

    decision_id: str = Field(..., min_length=1)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    agent_name: str = Field(..., min_length=1)
    decision: str = Field(..., min_length=1)
    why: str = Field(..., min_length=1)
    evidence: list[EvidencePointer] = Field(default_factory=list)
    confidence: float = Field(..., ge=0.0, le=1.0)
    validation_results: ValidationGateResult | None = None
    recommendation: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    prompt_version: str = Field(..., min_length=1)
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    latency_ms: float = Field(default=0.0, ge=0.0)


class TriageResult(BaseModel):
    """Structured output of the Failure Triage Agent."""

    category: FailureCategory
    confidence: float = Field(..., ge=0.0, le=1.0)
    used_llm: bool = False
    evidence: list[EvidencePointer] = Field(default_factory=list)
    recommended_action: str = Field(..., min_length=1)
    similar_failure_ids: list[str] = Field(default_factory=list)
    explainability: ExplainabilityRecord


class ElementFingerprint(BaseModel):
    """Captured semantic & structural fingerprint of a last-known-good element."""

    role: str | None = None
    accessible_name: str | None = None
    text: str | None = None
    tag: str = Field(..., min_length=1)
    attributes: dict[str, str] = Field(default_factory=dict)
    neighbors: list[str] = Field(default_factory=list)
    bounding_box: dict[str, float] | None = None


class RejectedCandidate(BaseModel):
    """Candidate locator considered and rejected during healing."""

    locator: str = Field(..., min_length=1)
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    reason: str = Field(..., min_length=1)


class HealDecision(BaseModel):
    """Structured output of the Locator Healing Agent after validation gating."""

    original_locator: str = Field(..., min_length=1)
    proposed_locator: str | None = None
    confidence: float = Field(..., ge=0.0, le=1.0)
    rationale: str = Field(..., min_length=1)
    validation_gate: ValidationGateResult
    action: DecisionAction
    rejected_candidates: list[RejectedCandidate] = Field(default_factory=list)
    human_review_required: bool = False
    git_diff_patch: str | None = None
    patch_file_path: str | None = None
    explainability: ExplainabilityRecord

    @property
    def new_locator(self) -> str | None:
        """Alias for ``proposed_locator`` matching Phase 4 specification."""
        return self.proposed_locator


class RiskTestItem(BaseModel):
    """Single test prioritized by the Risk-Based Test Selection Agent."""

    test_id: str = Field(..., min_length=1)
    risk_score: float = Field(..., ge=0.0, le=1.0)
    reasons: list[str] = Field(default_factory=list)
    is_smoke: bool = False


class RiskSelectionResult(BaseModel):
    """Ranked suite selection output with time-saved estimate."""

    selected_tests: list[RiskTestItem] = Field(default_factory=list)
    skipped_count: int = Field(..., ge=0)
    estimated_time_saved_pct: float = Field(..., ge=0.0, le=100.0)
    explainability: ExplainabilityRecord


class GeneratedTestReview(BaseModel):
    """Verification & review gate output for AI-generated Playwright tests."""

    test_file_path: str = Field(..., min_length=1)
    passed_app_run: bool
    failed_mutated_build: bool
    max_duplicate_similarity: float = Field(..., ge=0.0, le=1.0)
    review_issues: list[str] = Field(default_factory=list)
    approved_for_pr: bool
    explainability: ExplainabilityRecord


class AppAuthProfile(BaseModel):
    """Authentication configuration for a target application profile."""

    username_env: str = Field(..., min_length=1)
    password_env: str = Field(..., min_length=1)
    default_username: str = Field(..., min_length=1)
    locked_username: str | None = None
    problem_username: str | None = None


class AppHealingConfig(BaseModel):
    """Target-specific healing policy embedded in an AppProfile."""

    confidence_threshold: float = Field(default=0.85, ge=0.0, le=1.0)
    mode: HealMode = HealMode.SUGGEST_PATCH
    locator_priority: list[str] = Field(
        default_factory=lambda: ["role", "label", "text", "testid", "css"]
    )


class AppChaosMutatorConfig(BaseModel):
    """Chaos DOM Mutator toggles for deterministic fault injection."""

    enabled_mutations: list[MutationType] = Field(default_factory=lambda: list(MutationType))


class AppRedactionConfig(BaseModel):
    """Regex patterns redacted from snapshots before any LLM call."""

    patterns: list[str] = Field(default_factory=list)


class AppProfile(BaseModel):
    """Swappable target application profile loaded from ``apps/*.yaml``."""

    name: str = Field(..., min_length=1)
    base_url: str = Field(..., min_length=1)
    auth: AppAuthProfile
    routes: dict[str, str] = Field(default_factory=dict)
    smoke_tests: list[str] = Field(default_factory=list)
    healing: AppHealingConfig = Field(default_factory=AppHealingConfig)
    chaos_mutator: AppChaosMutatorConfig = Field(default_factory=AppChaosMutatorConfig)
    redaction: AppRedactionConfig = Field(default_factory=AppRedactionConfig)
