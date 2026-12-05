"""Automation integrations (GitHub PR drafting and gated REST client)."""

from healtriage.automation.pr_client import (
    DryRunGitHubPRClient,
    GitHubPRClient,
    PRCreationResult,
    PRDraft,
    RestGitHubPRClient,
    build_pr_draft_from_generation,
)

__all__ = [
    "DryRunGitHubPRClient",
    "GitHubPRClient",
    "PRCreationResult",
    "PRDraft",
    "RestGitHubPRClient",
    "build_pr_draft_from_generation",
]
