"""Phase 0/1 pytest tests for core contracts, configuration, logging, and scaffold."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from healtriage import __version__
from healtriage.config import HealTriageSettings, load_app_profile, load_repo_metadata
from healtriage.models import (
    MANDATORY_HEAL_GATES,
    AppAuthProfile,
    AppProfile,
    DecisionAction,
    ElementFingerprint,
    EvidencePointer,
    ExplainabilityRecord,
    FailureCategory,
    GeneratedTestReview,
    HealDecision,
    HealMode,
    LLMProvider,
    MutationType,
    RiskSelectionResult,
    RiskTestItem,
    TriageResult,
    ValidationCheckResult,
    ValidationGateResult,
)
from healtriage.observability.logging import configure_logging, get_logger

REPO_ROOT = Path(__file__).resolve().parents[2]


def _sample_explainability(agent_name: str = "test_agent") -> ExplainabilityRecord:
    return ExplainabilityRecord(
        decision_id="dec-001",
        agent_name=agent_name,
        decision="classify_locator",
        why="Playwright locator timed out with 0 matching nodes while network returned HTTP 200.",
        evidence=[
            EvidencePointer(
                source="dom",
                summary="Button id changed from login-button to auth-submit",
            )
        ],
        confidence=0.92,
        recommendation="Propose role-based locator patch",
        model="mock-llm-v1",
        prompt_version="triage_v1",
        tokens_in=120,
        tokens_out=45,
        cost_usd=0.0,
        latency_ms=4.2,
    )


def test_version_present() -> None:
    assert __version__ == "0.1.0"


def test_settings_defaults_and_env_overrides() -> None:
    defaults = HealTriageSettings.from_env({})
    assert defaults.llm_provider == LLMProvider.MOCK
    assert defaults.storage_url == "sqlite:///data/healtriage.db"
    assert defaults.heal_confidence_threshold == 0.85
    assert defaults.heal_mode == HealMode.SUGGEST_PATCH
    assert defaults.redact_pii is True

    custom = HealTriageSettings.from_env(
        {
            "HEALTRIAGE_LLM_PROVIDER": "anthropic",
            "HEALTRIAGE_HEAL_CONFIDENCE_THRESHOLD": "0.90",
            "HEALTRIAGE_HEAL_MODE": "human_review",
            "HEALTRIAGE_REDACT_PII": "false",
            "OTEL_EXPORTER_OTLP_ENDPOINT": "http://localhost:4317",
            "KAFKA_BOOTSTRAP_SERVERS": "localhost:19092",
        }
    )
    assert custom.llm_provider == LLMProvider.ANTHROPIC
    assert custom.heal_confidence_threshold == 0.90
    assert custom.heal_mode == HealMode.HUMAN_REVIEW
    assert custom.redact_pii is False
    assert custom.otel_endpoint == "http://localhost:4317"
    assert custom.kafka_bootstrap_servers == "localhost:19092"


def test_settings_rejects_invalid_bool() -> None:
    with pytest.raises(ValueError, match="Invalid boolean"):
        HealTriageSettings.from_env({"HEALTRIAGE_REDACT_PII": "maybe"})


def test_validation_gate_passes_only_when_all_mandatory_gates_pass() -> None:
    all_pass = [
        ValidationCheckResult(name=gate, passed=True, detail="ok") for gate in MANDATORY_HEAL_GATES
    ]
    result = ValidationGateResult.from_checks(all_pass)
    assert result.passed is True
    assert result.rejection_reasons == []

    one_failed = [
        ValidationCheckResult(
            name=gate,
            passed=(gate != "post_action_state_matches"),
            detail="state mismatch" if gate == "post_action_state_matches" else "ok",
        )
        for gate in MANDATORY_HEAL_GATES
    ]
    rejected = ValidationGateResult.from_checks(one_failed)
    assert rejected.passed is False
    assert "post_action_state_matches" in rejected.rejection_reasons[0]

    incomplete = ValidationGateResult.from_checks(all_pass[:-1])
    assert incomplete.passed is False
    assert any("missing required gate" in r for r in incomplete.rejection_reasons)


def test_validation_gate_invariant_blocks_inconsistent_state() -> None:
    with pytest.raises(ValidationError):
        ValidationGateResult(checks=[], passed=True, rejection_reasons=[])

    with pytest.raises(ValidationError):
        ValidationGateResult(
            checks=[ValidationCheckResult(name="unique_match", passed=False)],
            passed=True,
            rejection_reasons=[],
        )

    with pytest.raises(ValidationError):
        ValidationGateResult(
            checks=[ValidationCheckResult(name="unique_match", passed=True)],
            passed=True,
            rejection_reasons=["non-empty"],
        )


def test_explainability_confidence_bounds() -> None:
    record = _sample_explainability()
    assert record.confidence == 0.92
    with pytest.raises(ValidationError):
        ExplainabilityRecord(
            decision_id="bad",
            agent_name="triage",
            decision="x",
            why="y",
            confidence=1.5,
            recommendation="z",
            model="mock",
            prompt_version="v1",
        )


def test_agent_output_contracts() -> None:
    explain = _sample_explainability("failure_triage")
    triage = TriageResult(
        category=FailureCategory.LOCATOR,
        confidence=0.95,
        used_llm=False,
        evidence=explain.evidence,
        recommended_action="Invoke Locator Healing Agent",
        similar_failure_ids=["fail-102"],
        explainability=explain,
    )
    assert triage.category == FailureCategory.LOCATOR

    fp = ElementFingerprint(
        role="button",
        accessible_name="Login",
        text="Login",
        tag="input",
        attributes={"data-test": "login-button"},
        neighbors=["#password"],
    )
    assert fp.role == "button"

    gate = ValidationGateResult.from_checks(
        [ValidationCheckResult(name=g, passed=True) for g in MANDATORY_HEAL_GATES]
    )
    heal = HealDecision(
        original_locator="#login-button",
        proposed_locator="role=button[name='Login']",
        confidence=0.94,
        rationale="Matched accessible role and label",
        validation_gate=gate,
        action=DecisionAction.AUTO_PATCH,
        git_diff_patch="--- a/login_page.py\n+++ b/login_page.py",
        explainability=explain,
    )
    assert heal.action == DecisionAction.AUTO_PATCH

    risk = RiskSelectionResult(
        selected_tests=[
            RiskTestItem(
                test_id="tests/e2e/test_login.py::test_standard_user_login",
                risk_score=0.98,
                reasons=["smoke_test", "touched_auth_module"],
                is_smoke=True,
            )
        ],
        skipped_count=12,
        estimated_time_saved_pct=68.5,
        explainability=explain,
    )
    assert risk.skipped_count == 12

    gen = GeneratedTestReview(
        test_file_path="tests/e2e/test_generated_cart.py",
        passed_app_run=True,
        failed_mutated_build=True,
        max_duplicate_similarity=0.31,
        review_issues=[],
        approved_for_pr=True,
        explainability=explain,
    )
    assert gen.approved_for_pr is True


def test_app_profile_loader_and_repo_metadata(tmp_path: Path) -> None:
    assert len(list(MutationType)) == 7
    profile = load_app_profile(REPO_ROOT / "apps" / "saucedemo.yaml")
    assert profile.name == "saucedemo"
    assert profile.base_url == "https://www.saucedemo.com"
    assert profile.healing.confidence_threshold == 0.85
    assert len(profile.chaos_mutator.enabled_mutations) == 7

    repo_meta = load_repo_metadata(REPO_ROOT / "pyproject.toml")
    assert repo_meta.github_owner == "gokulkrishnan99"
    assert repo_meta.repo_name == "healtriage-qa"
    assert repo_meta.remote_url == "https://github.com/gokulkrishnan99/healtriage-qa.git"
    assert repo_meta.pages_url == "https://gokulkrishnan99.github.io/healtriage-qa/"

    bad_yaml = tmp_path / "bad.yaml"
    bad_yaml.write_text("- not-a-dict\n", encoding="utf-8")
    with pytest.raises(ValueError, match="mapping"):
        load_app_profile(bad_yaml)

    with pytest.raises(FileNotFoundError):
        load_app_profile(REPO_ROOT / "apps" / "does_not_exist.yaml")

    with pytest.raises(FileNotFoundError):
        load_repo_metadata(tmp_path / "missing.toml")

    bad_toml = tmp_path / "pyproject.toml"
    bad_toml.write_text("[project]\nname='x'\n", encoding="utf-8")
    with pytest.raises(ValueError, match="tool.healtriage"):
        load_repo_metadata(bad_toml)

    manual = AppProfile(
        name="custom",
        base_url="https://example.test",
        auth=AppAuthProfile(
            username_env="USER_ENV",
            password_env="PASS_ENV",
            default_username="demo",
        ),
    )
    assert manual.name == "custom"


def test_structured_logging_initializes() -> None:
    configure_logging(json_logs=False, log_level="DEBUG")
    configure_logging(json_logs=True, log_level="INFO")
    log = get_logger("test_scaffold", phase=1)
    assert log is not None


def test_required_files_exist_and_non_empty() -> None:
    required_files = [
        "pyproject.toml",
        ".gitignore",
        ".env.example",
        ".pre-commit-config.yaml",
        "Makefile",
        "scripts/tasks.ps1",
        "docker/Dockerfile",
        "docker-compose.yml",
        ".github/workflows/ci.yml",
        "README.md",
        "apps/saucedemo.yaml",
        "docs/architecture.md",
        "docs/threat-model.md",
        "docs/limitations.md",
        "docs/risks.md",
        "docs/design-decisions/ADR-001-rules-first-triage-and-pluggable-llm.md",
        "docs/design-decisions/ADR-002-deterministic-validation-gate-and-patch-only-healing.md",
        "docs/design-decisions/ADR-003-local-first-memory-sqlite-faiss-and-feedback-loop.md",
        "docs/design-decisions/ADR-004-chaos-dom-mutator-and-reproducible-benchmarks.md",
        "docs/design-decisions/ADR-005-untrusted-dom-prompt-injection-and-redaction.md",
        "docs/design-decisions/ADR-006-versioned-prompts-and-explainability-contract.md",
        "docs/design-decisions/ADR-007-pluggable-embeddings-hash-vs-sentence-transformers.md",
        "docs/design-decisions/ADR-008-locator-candidate-ranking-and-validation-gate.md",
        "prompts/README.md",
        "prompts/triage_v1.md",
        "prompts/heal_v1.md",
        "benchmarks/README.md",
        "dashboards/README.md",
    ]
    for rel_path in required_files:
        full_path = REPO_ROOT / rel_path
        assert full_path.is_file(), f"Missing required file: {rel_path}"
        assert full_path.stat().st_size > 0, f"Required file is empty: {rel_path}"


def test_readme_does_not_contain_fabricated_metrics() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert "<!-- BENCHMARK_TABLE_START -->" in readme
    assert "<!-- BENCHMARK_TABLE_END -->" in readme
    assert "not yet measured" in readme
    assert "docs/limitations.md" in readme
