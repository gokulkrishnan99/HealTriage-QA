# Publish Guide (`v0.1.0`)

Step-by-step copy-paste commands to publish `SentinelAI-QA` cleanly to GitHub after reviewing `v0.1.0`. Nothing has been pushed automatically.

---

## GitHub Repository Metadata

- **Repository Name:** `sentinel-ai-qa`
- **Description:**
  > Deterministic-gated Playwright failure triage, locator healing, risk selection, and test generation prototype with offline replay, mock-LLM, and simulated CI benchmarks.
- **Topics (paste into GitHub -> About -> Topics):**
  `playwright`, `pytest`, `llm-evaluation`, `self-healing-tests`, `test-automation`, `triage`, `mcp-server`, `observability`, `python`, `benchmarking`

---

## Step 1: Review Owner Config (Optional)

All repository metadata points to `[tool.sentinel]` in `pyproject.toml`:
```toml
[tool.sentinel]
github_owner = "gokulkrishnan99"
repo_name = "sentinel-ai-qa"
```
If you use a different GitHub username, update `github_owner` in `pyproject.toml` (and matching assertions in `tests/unit/test_scaffold.py` / `tests/unit/test_pr_client.py`) and commit before pushing.

---

## Step 2: Create the Empty GitHub Repository

1. Open `https://github.com/new`
2. Owner: your GitHub user (`gokulkrishnan99` or your chosen handle)
3. Repository name: `sentinel-ai-qa`
4. Visibility: Public (or Private)
5. **Do NOT initialize with README, `.gitignore`, or LICENSE** (they already exist locally).
6. Click **Create repository**.

---

## Step 3: Push `master` Branch and `v0.1.0` Tag

Run from the repository root (`sentinel-ai-qa`):

```powershell
# Inspect remotes first; add or update origin to match your GitHub handle
git remote -v
git remote add origin https://github.com/<your-username>/sentinel-ai-qa.git
# Or, if origin already exists:
git remote set-url origin https://github.com/<your-username>/sentinel-ai-qa.git

# Push ONLY master and the annotated v0.1.0 tag — NEVER run `git push --all`
git push -u origin master
git push origin v0.1.0
```

> **Important:** Push **only** `master` and `v0.1.0`—**never** run `git push --all`. Local rewrite backup branches have already been removed; keep the external backup folder (`sentinel-ai-qa-backup-before-rewrite`) local only and never push from it. *(Once verified on GitHub, you may delete that external backup directory locally.)*

---

## Step 4: Watch the First GitHub Actions Run

1. Open your repository on GitHub -> **Actions** tab -> **CI Baseline**.
2. Confirm the **`quality`** job (`Lint, Type-Check, Unit & Replay Benchmarks (Mock)`) runs on `push` to `master`:
   - Installs via `python -m pip install -e ".[mcp,dev]"` (no `poetry.lock` required).
   - Runs `ruff`, strict `mypy src` (1.20.x on Linux), unit tests with NumPy default backend (`>= 80%` coverage), and replay-only mock benchmarks (`triage`, `healing`, `risk`, `review`, `qa`) without calling `saucedemo.com` or external LLM APIs.
3. Live SauceDemo `e2e` tests live in a separate **`workflow_dispatch`** job (`continue-on-error: true`). To run it manually later: **Actions -> CI Baseline -> Run workflow**.
4. *(Optional)* To publish Allure E2E reports to GitHub Pages when manually dispatching `e2e`, open **Settings -> Pages -> Deploy from branch (`gh-pages`)** (only needed if you add a `gh-pages` publish step or run Allure manually).

---

## Step 5: Troubleshooting If the First CI Run Fails

- **Issue: `ruff` or `mypy 1.20.x` reports a strict typing difference between local `1.18.2` and Linux `1.20.x`:**
  - Read the exact file/line in the Actions log, fix the type annotation cleanly in `src/sentinel/` (never add `# type: ignore`), verify locally, and push the follow-up commit.
- **Issue: `playwright install chromium` or OS shared library missing on runner:**
  - Check the `Install Playwright Chromium for offline replay benchmarks` step log; re-run the failed job in GitHub Actions if apt/CDN had a transient hiccup.
- **Issue: `git clone` URL in `README.md` or badge looks wrong:**
  - Replace `<your-username>` in `README.md` / `CONTRIBUTING.md` with your actual GitHub username. Relative workflow badge links (`../../actions/workflows/ci.yml/badge.svg`) resolve automatically once pushed.
