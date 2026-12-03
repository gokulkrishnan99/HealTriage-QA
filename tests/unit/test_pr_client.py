"""Unit tests for DryRunGitHubPRClient & gated RestGitHubPRClient."""

from __future__ import annotations

from pathlib import Path

import pytest

from sentinel.agents.code_review import CodeReviewResult
from sentinel.agents.test_generation import (
    GeneratedTestCase,
    StoryGenerationResult,
    TestValidationOutcome,
)
from sentinel.automation.pr_client import (
    DryRunGitHubPRClient,
    RestGitHubPRClient,
    build_pr_draft_from_generation,
)
from sentinel.models import DecisionAction, EvidencePointer, ExplainabilityRecord


def _sample_generation_result() -> StoryGenerationResult:
    exp = ExplainabilityRecord(
        decision_id="tgen-sample123",
        agent_name="test_generation",
        decision="human_review",
        why="Validated 1 test with 100% AC coverage and 1 mutant killed.",
        evidence=[
            EvidencePointer(source="sandbox", summary="Passed clean, killed mutant_inv_wrong_price")
        ],
        confidence=0.90,
        recommendation="Open draft PR for human review.",
        model="mock-llm-v1",
        prompt_version="test_gen_v1",
    )
    rev = CodeReviewResult(
        file="tests/generated/test_gen_story_1.py",
        findings=[],
        used_llm=False,
        passed_clean=True,
        explainability=exp,
    )
    return StoryGenerationResult(
        story_id="STORY-1",
        action=DecisionAction.HUMAN_REVIEW,
        accepted_tests=[
            GeneratedTestCase(
                test_name="test_price_check",
                ac_id="AC-1",
                case_kind="positive",
                target_buggy_builds=["mutant_inv_wrong_price"],
                code="def test_price_check(page):\n    assert page.title() != ''\n",
            )
        ],
        outcomes=[
            TestValidationOutcome(
                test_name="test_price_check",
                ac_id="AC-1",
                accepted=True,
                static_safe=True,
                passed_clean_app=True,
                killed_mutants=["mutant_inv_wrong_price"],
                total_mutants_checked=1,
                max_similarity=0.12,
                explainability_id="tgen-item-1",
            )
        ],
        ac_coverage={"AC-1": ["test_price_check"]},
        ac_coverage_rate=1.0,
        review_result=rev,
        generated_file_content="def test_price_check(page):\n    assert page.title() != ''\n",
        explainability=exp,
    )


def test_dry_run_pr_client_writes_files_with_banner_and_rest_client_refuses_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gen_res = _sample_generation_result()
    draft = build_pr_draft_from_generation(gen_res)
    client = DryRunGitHubPRClient(drafts_dir=tmp_path / "pr_drafts")
    out = client.submit_pr(draft)

    assert out.mode == "dry_run"
    assert out.created_remotely is False
    assert len(out.draft_files) == 3

    body_text = (tmp_path / "pr_drafts" / "story_1_body.md").read_text(encoding="utf-8")
    patch_text = (tmp_path / "pr_drafts" / "story_1.patch").read_text(encoding="utf-8")
    assert "AI-generated, needs human review" in body_text
    assert "tgen-sample123" in body_text
    assert "+++ b/tests/generated/test_gen_story_1.py" in patch_text

    # Rest client refuses without execute_live=True
    rest_safe = RestGitHubPRClient(owner="gokulkrishnan99", repo="sentinel-ai-qa")
    with pytest.raises(RuntimeError, match="execute_live=True"):
        rest_safe.submit_pr(draft)

    # Rest client with execute_live=True still requires GITHUB_TOKEN
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    rest_live = RestGitHubPRClient(
        owner="gokulkrishnan99", repo="sentinel-ai-qa", execute_live=True
    )
    with pytest.raises(RuntimeError, match="GITHUB_TOKEN"):
        rest_live.submit_pr(draft)
