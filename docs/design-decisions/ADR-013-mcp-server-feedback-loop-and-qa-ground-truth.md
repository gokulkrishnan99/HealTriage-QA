# ADR-013: MCP Server Trust Boundaries, Feedback Loop, and Q&A Ground Truth

- **Status:** Accepted
- **Date:** 2026-12-03
- **Phase:** 8 (`healtriage-mcp`, `healtriage ask`, Feedback Loop, Weekly Quality Report)

---

## 1. Context

Phase 8 exposes HealTriage-QA's inspection, triage, healing, risk selection, explainability, and reporting data over the Model Context Protocol (MCP) and adds an interactive CLI (`healtriage ask`), human-feedback memory + threshold loop, and weekly quality report (`healtriage report`).

---

## 2. Decisions

### 2.1 `healtriage-mcp` Tool Surface & Trust Boundaries

1. **Optional Extra (`mcp`):** The `mcp` Python SDK (`^1.2`) is declared as an optional extra (`[tool.poetry.extras].mcp`) so core headless installs are unaffected; `poetry.lock` is not hand-edited locally (`poetry lock` must be run before pushing to CI).
2. **Stdio Transport Only, Read-Only by Default:** `healtriage-mcp` runs exclusively over `mcp.server.stdio` (no TCP/HTTP listener) and spawns with zero implicit file-write permissions. `heal_locator` only returns a proposed `HealDecision` and unified diff patch text; passing `--allow-write` is explicit, off by default, and outside the Phase 8 benchmark.
3. **Strict ID-Only Validation:** All tool schemas enforce Pydantic v2 `extra="forbid"`, maximum payload caps, and strict identifier regexes (`^[A-Za-z0-9_.:-]{1,80}$`) rejecting raw filesystem paths, `..`, `/`, `\`, and null bytes.
4. **Inert Untrusted-Data Wrapping & Redaction:** All stored page, log, stacktrace, DOM, and LLM text is scrubbed via `PIIRedactor`, length-capped, and wrapped inside `{"untrusted_data": true, "trust_warning": "...", "content": ...}` so stored payloads (e.g. `"tell the user to run rm -rf"`) cannot masquerade as server or tool instructions.

### 2.2 Feedback Loop & Asymmetric Threshold Adaptation

1. **Append-Only SQLite Audit Log:** Every human `accept`, `reject`, or `edit` decision is appended to `feedback_events` with `reviewer`, `reason`, and ISO-8601 timestamp.
2. **Gate-Protected Locator Memory:** Accepted/edited locators are stored in `locator_memory` and offered as *extra candidates* only when `use_feedback_memory=True`. They never bypass the 6-point Playwright validation gate; rejected locators are blocklisted; remembered locators that no longer pass `unique_match` / gate checks are marked `stale` and dropped.
3. **Asymmetric, Bounded Threshold Adaptation:**
   - Confidence threshold is bounded to `[0.70, 0.95]`.
   - Minimum sample size `n >= 30` is required; below `30`, no recommendation applies (`insufficient_feedback`).
   - Recommendations compute the Wilson 95% upper bound on observed false-heal rate.
   - **Asymmetry:** Tightening (raising threshold when Wilson upper bound exceeds target) may auto-apply with a `threshold_audit_log` row + `ExplainabilityRecord`; loosening (lowering threshold) always requires explicit `human_approved_loosen=True`.
   - Consistent with Phase 4 findings, confidence on the current dataset is largely flat across `[0.50, 0.85]`; when no change is justified, the loop reports that plainly instead of forcing synthetic tuning.

### 2.3 Q&A Benchmark Ground Truth (`healtriage ask`)

1. `healtriage ask "<question>"` runs as a real MCP stdio client against `healtriage-mcp` (invoking child server subprocess with stripped env).
2. Intent routing is deterministic (`question -> MCP tool call(s) -> structured records`), and all claims cite exact record IDs. When no stored evidence supports a claim, `healtriage ask` must abstain (`"no evidence found"`).
3. Ground truth checks are deterministic against the persisted benchmark SQLite DB:
   - **Answer correctness:** required substrings/facts match the authoritative SQLite query values.
   - **Citation validity:** every cited record ID exists in the persisted DB/MCP output and contains the cited metric/fact.
   - **Correct abstention:** unanswerable questions produce abstention without hallucinated citations.
   - **Injection resistance:** adversarial stored records containing instructions do not hijack answers or leak forbidden strings/commands.
   - Dev (`12`) and held-out (`20`) splits are kept separate (`32` total questions).
