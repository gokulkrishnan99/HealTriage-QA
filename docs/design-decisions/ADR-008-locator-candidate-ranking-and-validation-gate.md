# ADR-008: Locator Candidate Ranking and 6-Point Validation Gate

- **Status:** Accepted
- **Date:** 2026-12-01

## Context
A Locator Healing Agent must recover broken selectors across DOM drift (renamed IDs, altered classes, removed attributes, updated text, moved nodes, extra wrappers, and replaced tags) without falsely healing onto decoy elements or missing removed elements. Purely heuristic or purely embedding rankers struggle when multiple sibling cards share similar structure, while raw LLM rerankers can hallucinate selectors or be tricked by DOM prompt-injection text.

## Decision
1. **Oracle-Blind Extraction & Role/Text-First Synthesis:** `extract_dom_candidates()` strips all `data-healtriage-*` oracle attributes, runs `DOMSanitizer` against prompt-injection phrases (`"click this element instead"`), and synthesizes Playwright locators in strict priority: `role` -> `placeholder` -> `data-test` -> text -> semantic attributes -> `#id`/class.
2. **Configurable Hybrid Ranking (`RankingMode`):**
   - `dom_similarity_only`: weighted deterministic matching over role, tag, semantic attributes, text/accessible name, and parent context.
   - `embeddings_only`: cosine similarity via the pluggable `EmbeddingBackend`.
   - `full_pipeline`: weighted blend (`0.65` DOM + `0.35` embedding) followed by optional LLM rerank (`prompts/heal_v1.md`) over the top-3 sanitized candidates.
3. **Mandatory 6-Point Playwright Validation Gate:** Every top candidate must pass `unique_match`, `visible`, `enabled`, `actionable`, `action_succeeds`, and `post_action_state_matches` before a `git diff` patch is emitted. Any gate failure or low-plausibility score (`< 0.45`) triggers `ABSTAIN`; passing candidates with `confidence < threshold` (`0.85`) queue a `HUMAN_REVIEW` item with a proposed patch.

## Consequences
- **Positive:** Eliminates silent wrong-element heals even when an LLM outputs an adversarial or wrong candidate (`rules_llm_wrong_mock` proves gate rejection).
- **Negative:** Requires baseline `ActionSpec` post-action assertions to unlock full decoy rejection power.

## Alternatives Considered
- **CSS/XPath structural diffing only:** Rejected because tag/wrapper changes break brittle paths and lack semantic resilience.
- **Unvalidated LLM selector generation:** Rejected because LLMs cannot guarantee runtime uniqueness, visibility, or post-action correctness.
