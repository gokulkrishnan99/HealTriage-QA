# Contributing to HealTriage-QA

Thank you for helping improve HealTriage-QA. Every change is expected to preserve deterministic safety gates, benchmark reproducibility, and honest reporting.

## Local Setup

### Linux / macOS
```bash
git clone https://github.com/gokulkrishnan99/healtriage-qa.git
cd healtriage-qa
# Or via Poetry on a host where poetry.lock is updated:
poetry install --extras mcp
poetry run playwright install chromium
cp .env.example .env
```

### Windows PowerShell (without `poetry.exe`)
```powershell
.\scripts\tasks.ps1 setup
copy .env.example .env
```

## Required Pre-Merge Checks (5 Gates in One Session)

1. `.\scripts\tasks.ps1 lint` (or `make lint`): `ruff check` + `ruff format --check` with zero warnings.
2. `.\scripts\tasks.ps1 typecheck` (or `make typecheck`): strict `mypy` across `src/healtriage` with zero errors and no added `# type: ignore`.
3. `.\scripts\tasks.ps1 test-unit` (or `make test-unit`): unit tests passing with >= 80% coverage.
4. `.\scripts\tasks.ps1 benchmark` (or `make benchmark`): mock LLM benchmark suite exits 0 without API keys.
5. `.\scripts\tasks.ps1 test-e2e` (or `make test-e2e`): Playwright E2E suite exits 0.

## Benchmark & Held-Out Hygiene Rules

- Never tune heuristics, router keywords, or prompts on held-out cases after seeing held-out outputs. If any held-out dataset or downstream code changes after evaluation, explicitly downgrade that split from `pristine` to `not pristine` in `docs/limitations.md`.
- Keep all real-provider calls (`--real-model`) opt-in, cost-capped via `HEALTRIAGE_MAX_COST_USD`, and excluded from default CI `benchmark` targets.
- Never commit API keys, local user paths, or fabricated outputs.
