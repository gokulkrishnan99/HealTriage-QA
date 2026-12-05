# Security Policy

## Reporting a Vulnerability

Please do not open a public GitHub issue for security vulnerabilities or leaked credentials. Open a private GitHub Security Advisory on this repository or contact the maintainer listed under `[tool.healtriage]` in [pyproject.toml](pyproject.toml) with reproduction steps and affected commit SHA.

## Security Model & Controls Implemented in HealTriage-QA

HealTriage-QA processes untrusted web DOM content, third-party stories, and LLM outputs. Because these surfaces are common prompt-injection and code-execution vectors, the codebase enforces the following controls (see `docs/threat-model.md` for full design details):

1. **Untrusted DOM & Story Prompt-Injection Defense (`src/healtriage/validation/sanitizer.py`)**
   - HTML scripts, comments, event handlers, and control instructions are stripped before prompt rendering (`DOMSanitizer`).
   - All untrusted inputs are wrapped in explicit `<untrusted_data>` XML-style delimiters paired with instruction-ignoring prompt templates (`prompts/*.md`).
   - User-story intake includes a deterministic pre-LLM prompt-injection firewall checking for instruction-override and command-execution strings (`tests/unit/test_test_generation.py`).

2. **PII & Credential Redaction (`PIIRedactor`)**
   - API keys (`sk-ant-...`, `ghp_...`, bearer tokens), passwords, and email patterns are redacted before persistence in SQLite (`KnowledgeStore`), HTML explainability reports (`explainability_html.py`), weekly reports (`weekly_report.py`), Prometheus metric labels (`observability/metrics.py`), and opt-in real LLM payloads (`--real-model`).

3. **AST Safety & Stripped-Env Execution Sandbox (`src/healtriage/validation/code_safety.py`)**
   - Generated Playwright test code is never `eval()`/`exec()`-ed in the parent process.
   - AST validation blocks dangerous imports (`os`, `subprocess`, `socket`, `ctypes`, `shutil`), builtins (`eval`, `exec`, `open`, `compile`), dunder reflection attributes, and vacuous assertions (`assert True`).
   - Subprocess execution strips sensitive environment variables (`ANTHROPIC_API_KEY`, `GITHUB_TOKEN`, etc.; verified by `test_stripped_sandbox_env_and_subprocess_execution`).

4. **Read-Only MCP & Safe Diff Defaults**
   - `healtriage-mcp` runs exclusively over local stdio (no listening TCP port) and keeps `heal_locator` read-only by default (returning a unified diff proposal without modifying `src/` or `tests/`).
   - `DryRunGitHubPRClient` writes local artifacts to `data/pr_drafts/`; remote GitHub API operations require explicit `execute_live=True` and a scoped `GITHUB_TOKEN`.
   - Opt-in `--real-model` benchmarks enforce a hard dollar cap (`HEALTRIAGE_MAX_COST_USD`, default `$5.00`) and abort loudly rather than silently retrying or falling back.

5. **Out-of-Scope Targets**
   - Automated bypassing of CAPTCHAs, anti-bot gates, or OS/Windows Application Control policies is explicitly out of scope.
