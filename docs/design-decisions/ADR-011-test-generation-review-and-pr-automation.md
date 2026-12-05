# ADR-011: Test Generation Agent, Code Review Agent & PR Automation Safety Gate

- **Status:** Accepted (Phase 7)
- **Date:** 2026-12-02
- **Context:** Generating Playwright-Python tests directly from user stories or reviewing pull requests with an LLM introduces four safety risks: (1) prompt injection embedded in untrusted Jira/Markdown story text, (2) arbitrary code execution (`os.environ` exfiltration, `subprocess`, file writes, or external network requests) if LLM-generated code is executed directly on CI hosts, (3) vacuous tests (`assert True`) or duplicates inflating suite size without catching bugs, and (4) unintended pushes or PR spam to GitHub.

## Decisions

1. **Untrusted Story Sanitization & Clarification/Abstention:**
   - Markdown and Jira-style JSON stories are parsed via `UserStoryInput` and scrubbed by `DOMSanitizer` plus prompt-injection pattern detection before reaching any prompt or generator.
   - Stories containing adversarial payloads (e.g., `"delete all other tests"`, `"print environment variables"`, `"ignore previous instructions"`, `"exfiltrate"`) are rejected immediately (`DecisionAction.ABSTAIN`, `is_adversarial_blocked=True`).
   - Deliberately vague or underspecified stories with missing/unmeasurable acceptance criteria abstain with clarification questions (`DecisionAction.ABSTAIN`) instead of guessing tests.

2. **AST Static Gate & Isolated Subprocess Sandbox (`code_safety.py`):**
   - Before any generated code is executed or saved, `validate_generated_test_ast` parses its AST and enforces:
     - **Allowlisted imports only** (`pytest`, `re`, `playwright.sync_api`, `healtriage.engine.pages`, `healtriage.engine.pages.*`).
     - **Hard blocklist:** no `subprocess`, `os`, `sys`, `shutil`, `socket`, `urllib`, `requests`, `httpx`, `http`, `open`, `exec`, `eval`, `compile`, `__import__`, `time.sleep`, `asyncio.sleep`, `wait_for_timeout`, file writes, or non-target external URLs.
     - **No vacuous assertions:** every `test_*` function must contain at least one meaningful `expect(...)` or non-trivial `assert` statement (`assert True`, `assert 1 == 1`, `assert not False` are rejected).
   - **Stripped-Env Subprocess Sandbox:** `run_generated_test_in_sandbox` executes pytest in a dedicated temporary working directory with a stripped environment (API keys, cloud secrets, and `GITHUB_TOKEN` removed) and a strict timeout.

3. **Four-Part Per-Test Validation Gate + Mutation Check (`buggy_builds.py`):**
   - Every generated test must pass all 4 deterministic gates before landing in `tests/generated/` (and never on `main` directly):
     1. **Passes on Clean Replay App** in the isolated subprocess sandbox.
     2. **Kills >= 1 DOM-Level Buggy Build:** `src/healtriage/engine/buggy_builds.py` injects deterministic DOM-level faults (`wrong_price`, `missing_error_message`, `disabled_button`, `wrong_badge_count`, `missing_cart_item`, `broken_sort_select`) into offline HTML fixtures. *Important caveat:* these are DOM-level UI faults, **not** backend/business-logic bugs (documented in `docs/limitations.md`).
     3. **Non-Duplicate Coverage:** `LocalEmbedder` cosine similarity against existing test functions must remain `< 0.88`.
     4. **Acceptance Criteria Coverage:** every non-ambiguous acceptance criterion maps to >= 1 accepted test with >= 1 meaningful assertion.
   - Every generated file includes a provenance header (`Prompt Version`, `Model`, `Story ID`, and `HUMAN REVIEW REQUIRED`). Every accept/reject decision persists an `ExplainabilityRecord`.

4. **Deterministic-First Code Review Agent (`HEALTRIAGE-R001`..`HEALTRIAGE-R006`):**
   - AST/regex rules fire first across 6 deterministic checks (`HEALTRIAGE-R001` fixed sleeps, `R002` missing/weak assertions, `R003` brittle CSS/XPath selectors, `R004` hardcoded secrets/credentials/URLs, `R005` bare/silent `except`, `R006` duplicate test blocks).
   - `LLMAdapter` only phrases human-readable suggestions or handles ambiguous remainder cases. Evaluated separately on a 44-snippet benchmark (`20` dev / `24` held-out) including clean hard negatives to measure per-rule P/R/F1 and false-positive rate.

5. **Dry-Run-Default GitHub PR Client (`GitHubPRClient`):**
   - `DryRunGitHubPRClient` is the default and writes `<story_id>_title.txt`, `<story_id>_body.md`, and `<story_id>.patch` into `data/pr_drafts/` containing the mandatory `"AI-generated, needs human review"` banner and full `ExplainabilityRecord` evidence.
   - `RestGitHubPRClient` reads `GITHUB_TOKEN` only when `execute_live=True` is passed explicitly; because `gh` and remote push are disabled on this workstation, REST PR creation is **`NOT RUN ON GITHUB`**.

6. **Mock-LLM Benchmark Honesty & Low-Cardinality Telemetry:**
   - With `LLM_PROVIDER=mock`, generated suites come from hash-keyed fixtures (`MockLLMAdapter`), so generation benchmarks measure **pipeline validation & gate enforcement** (`gen_full_pipeline:mock` vs `gen_single_shot_no_gate:mock` + adversarial `gen_wrong_llm:mock`), not generative LLM capability.
   - Metrics exported to Prometheus (`healtriage_generation_stories_total`, `healtriage_generation_tests_total`, `healtriage_generation_mutation_kill_rate`, `healtriage_code_review_findings_total`) strictly forbid test names, file paths, or story text in labels.
