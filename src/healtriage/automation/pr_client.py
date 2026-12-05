"""GitHub PR automation client with safe dry-run default (`data/pr_drafts/`).

The real REST implementation reads ``GITHUB_TOKEN`` from the environment ONLY when
``execute_live=True`` is explicitly requested. Because ``gh`` is not installed on
this host and pushing/opening PRs remotely requires explicit user confirmation,
live GitHub PR creation is marked ``NOT RUN ON GITHUB``.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Protocol, runtime_checkable

import httpx
from pydantic import BaseModel, Field

from healtriage.agents.test_generation import StoryGenerationResult


class PRDraft(BaseModel):
    """Structured pull-request payload built from validated generated tests."""

    story_id: str = Field(..., min_length=1)
    title: str = Field(..., min_length=1)
    body_markdown: str = Field(..., min_length=1)
    patch_diff: str = Field(..., min_length=1)
    head_branch: str = Field(..., min_length=1)
    base_branch: str = "main"
    target_file: str = Field(..., min_length=1)


class PRCreationResult(BaseModel):
    """Result returned by ``DryRunGitHubPRClient`` or ``RestGitHubPRClient``."""

    mode: str = Field(..., min_length=1)
    created_remotely: bool = False
    pr_url: str | None = None
    draft_files: list[str] = Field(default_factory=list)
    message: str = ""


@runtime_checkable
class GitHubPRClient(Protocol):
    """Pluggable PR submission interface supporting dry-run files or GitHub REST."""

    def submit_pr(self, draft: PRDraft) -> PRCreationResult:
        """Persist a local PR draft or submit a PR to GitHub."""
        ...


def build_pr_draft_from_generation(
    result: StoryGenerationResult,
    *,
    head_branch: str | None = None,
    base_branch: str = "main",
) -> PRDraft:
    """Render PR title, review-banner body with ExplainabilityRecord, and unified patch."""
    if not result.accepted_tests or not result.generated_file_content:
        raise ValueError(f"Cannot draft PR for {result.story_id}: zero accepted tests")

    slug = result.story_id.lower().replace("-", "_")
    target_file = f"tests/generated/test_gen_{slug}.py"
    branch = head_branch or f"ai/test-gen-{slug}"
    title = f"[AI-Generated — Needs Human Review] Add Playwright tests for {result.story_id}"

    outcome_lines = [
        f"- `{o.test_name}` (`{o.ac_id}`): clean_pass=`{o.passed_clean_app}`, "
        f"killed_mutants=`{o.killed_mutants}`, max_sim=`{o.max_similarity:.2f}`"
        for o in result.outcomes
        if o.accepted
    ]
    review_lines = (
        [f"- `{f.rule_id}` line {f.line}: {f.message}" for f in result.review_result.findings]
        if result.review_result and result.review_result.findings
        else ["- `CodeReviewAgent`: 0 anti-patterns detected (`HEALTRIAGE-R001`..`R006` clean)."]
    )
    ev_lines = [f"- **{e.source}:** {e.summary}" for e in result.explainability.evidence]

    body = "\n".join(
        [
            "> **AI-generated, needs human review** — Validated inside HealTriage-QA sandboxed "
            "gate; do not merge without SDET sign-off.",
            "",
            f"### Summary ({result.story_id})",
            result.explainability.why,
            "",
            "### Explainability & Telemetry",
            f"- **Decision ID:** `{result.explainability.decision_id}`",
            f"- **Model / Prompt:** `{result.explainability.model}` / "
            f"`{result.explainability.prompt_version}`",
            f"- **Confidence:** `{result.explainability.confidence:.2f}`",
            f"- **AC Coverage:** `{result.ac_coverage_rate * 100:.1f}%`",
            "",
            "### Evidence",
            *ev_lines,
            "",
            "### Validation Results",
            *outcome_lines,
            "",
            "### Code Review Findings",
            *review_lines,
            "",
        ]
    )

    content_lines = result.generated_file_content.splitlines()
    patch_lines = [
        "--- /dev/null",
        f"+++ b/{target_file}",
        f"@@ -0,0 +1,{len(content_lines)} @@",
        *[f"+{ln}" for ln in content_lines],
        "",
    ]
    return PRDraft(
        story_id=result.story_id,
        title=title,
        body_markdown=body,
        patch_diff="\n".join(patch_lines),
        head_branch=branch,
        base_branch=base_branch,
        target_file=target_file,
    )


class DryRunGitHubPRClient:
    """Default zero-network PR client writing title, body, and patch into ``data/``."""

    def __init__(self, *, drafts_dir: Path) -> None:
        self._drafts_dir = drafts_dir

    def submit_pr(self, draft: PRDraft) -> PRCreationResult:
        self._drafts_dir.mkdir(parents=True, exist_ok=True)
        slug = draft.story_id.lower().replace("-", "_")
        title_path = self._drafts_dir / f"{slug}_title.txt"
        body_path = self._drafts_dir / f"{slug}_body.md"
        patch_path = self._drafts_dir / f"{slug}.patch"

        title_path.write_text(draft.title + "\n", encoding="utf-8")
        body_path.write_text(draft.body_markdown, encoding="utf-8")
        patch_path.write_text(draft.patch_diff, encoding="utf-8")

        files = [str(title_path), str(body_path), str(patch_path)]
        return PRCreationResult(
            mode="dry_run",
            created_remotely=False,
            pr_url=None,
            draft_files=files,
            message=f"Wrote local PR draft artifacts for {draft.story_id} (NOT pushed to GitHub).",
        )


class RestGitHubPRClient:
    """Live GitHub REST PR client gated behind explicit ``execute_live=True`` flag."""

    def __init__(
        self,
        *,
        owner: str,
        repo: str,
        execute_live: bool = False,
        token_env: str = "GITHUB_TOKEN",
        api_base: str = "https://api.github.com",
    ) -> None:
        self._owner = owner
        self._repo = repo
        self._execute_live = execute_live
        self._token_env = token_env
        self._api_base = api_base.rstrip("/")

    def submit_pr(self, draft: PRDraft) -> PRCreationResult:
        if not self._execute_live:
            raise RuntimeError(
                "RestGitHubPRClient refused live API call: pass execute_live=True explicitly."
            )
        token = os.getenv(self._token_env, "").strip()
        if not token:
            raise RuntimeError(f"Missing GitHub credentials in env var {self._token_env!r}.")

        url = f"{self._api_base}/repos/{self._owner}/{self._repo}/pulls"
        headers = {
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        payload = {
            "title": draft.title,
            "body": draft.body_markdown,
            "head": draft.head_branch,
            "base": draft.base_branch,
        }
        resp = httpx.post(url, headers=headers, json=payload, timeout=15.0)
        resp.raise_for_status()
        data = resp.json()
        return PRCreationResult(
            mode="github_rest",
            created_remotely=True,
            pr_url=str(data.get("html_url", "")),
            message="Pull request created via GitHub REST API.",
        )
