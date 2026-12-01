# ADR-002: Deterministic 6-Point Validation Gate and Patch-Only Healing

- **Status:** Accepted
- **Date:** 2026-12-01

## Context
The primary failure mode of naive "self-healing" test tools is **false healing**: silently updating a broken locator to a different clickable element on the page, causing a test to pass falsely while masking a real UI bug.

## Decision
1. Every candidate locator proposed by the Locator Healing Agent must pass all six deterministic Playwright checks in `ValidationGateResult`:
   `unique_match`, `visible`, `enabled`, `actionable`, `action_succeeds`, and `post_action_state_matches`.
2. If any gate fails OR confidence is below `heal_confidence_threshold` (default `0.85`), the agent **abstains** from patching and queues a human-review item.
3. Validated heals are emitted as a `git diff` patch / PR suggestion—never silently overwritten inside running test source files.

## Consequences
- **Positive:** Drives false-heal rate toward `0%`, preserves test suite integrity, and creates an auditable PR trail.
- **Negative:** Higher abstention rate on complex multi-step UI changes, which is an intentional safety trade-off.

## Alternatives Considered
- **In-place runtime locator rewriting:** Rejected because unreviewed edits erode suite trust and hide product regressions.
