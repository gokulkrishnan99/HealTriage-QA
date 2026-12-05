# Architecture at a Glance (1-Page Overview)

```
+-------------------------------------------------------------------------+
| 1. FAILURE INTAKE & SANITIZATION                                        |
| Playwright Runner / Chaos Mutator -> FailureBundle -> PIIRedactor +     |
| DOMSanitizer (<untrusted_data> XML fencing + script/handler stripping)  |
+-----------------------------------+-------------------------------------+
                                    v
+-------------------------------------------------------------------------+
| 2. DETERMINISTIC-FIRST AGENTS (Direct Python Orchestration)             |
|                                                                         |
|  - FailureTriageAgent: Rules-first -> KnowledgeStore recall -> LLM      |
|  - LocatorHealingAgent: LKG Fingerprint + Embeddings -> Top-3 LLM       |
|  - RiskSelectionAgent: Diff-to-test scoring + flaky penalty -> @argfile |
|  - TestGenerationAgent: Story firewall -> AST + subprocess + MutantGate |
|  - CodeReviewAgent: 6 AST/regex checks (HEALTRIAGE-R001..R006)            |
+-----------------------------------+-------------------------------------+
                                    v
+-------------------------------------------------------------------------+
| 3. VERIFICATION GATES (Safety Boundary Before Patch / Report)           |
|                                                                         |
|  - Heal Gate (6 mandatory checks): unique_match -> visible -> enabled   |
|    -> actionable -> action_succeeds -> post_action_state_matches        |
|  - Code Gate: AST whitelist + stripped-env subprocess + buggy-build kill|
|  - Memory Gate: Blocklists stale/failed heals before reuse              |
+-----------------------------------+-------------------------------------+
                                    v
+-------------------------------------------------------------------------+
| 4. AUDITABLE OUTPUTS & INTERFACES                                       |
|  - SQLite KnowledgeStore + NumPy/FAISS vector recall (`data/*.db`)      |
|  - Unified git diffs (`suggest_patch`) & `DryRunGitHubPRClient`         |
|  - FastAPI `/metrics` + OTel `data/traces.jsonl` + Explainability HTML  |
|  - `healtriage` CLI (`select`, `ask`, `report`) + stdio `healtriage-mcp`    |
+-------------------------------------------------------------------------+
```

| Layer | Primary Modules | Core Guarantee |
| :--- | :--- | :--- |
| **Sanitization** | `src/healtriage/validation/sanitizer.py`, `code_safety.py` | PII redacted; untrusted DOM isolated; AST & env stripped in subprocesses |
| **Triage** | `src/healtriage/agents/triage.py`, `kafka_plugin.py` | Known patterns classified deterministically before routing ambiguous cases |
| **Healing** | `src/healtriage/agents/healing.py`, `validation/gate.py` | Candidate cannot patch unless all 6 Playwright checks pass (`0` leaks) |
| **Selection & Gen** | `src/healtriage/agents/risk_selection.py`, `test_generation.py`, `code_review.py` | Emits `@argfile` test slices, mutation-verified tests, and static findings |
| **Access & Audit** | `src/healtriage/mcp/server.py`, `ask.py`, `reporting/` | Read-only SQLite/MCP inspection, cited answers, abstention on out-of-scope |
