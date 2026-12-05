# LinkedIn Launch Draft

Confidence `0.99` didn't stop a wrong self-healing locator fix—a 6-step deterministic browser gate did.

While building **HealTriage-QA** (a Playwright triage, locator-healing, risk-selection, and test-generation prototype), I stress-tested the healing pipeline by forcing the mock reranker to return plausible wrong DOM buttons (visible, enabled decoys) at `0.99` confidence (`n=110` valid mutated cases). Confidence thresholding alone would have shipped bad selector patches. Running every proposal through a 6-point Playwright check—especially verifying post-action DOM/state transitions—blocked **110/110** wrong targets (`0` leaked; `87` stopped at post-action verification).

Equally useful were the things that did *not* work as hoped, which I documented alongside the wins:
- **Offline HTML replay (`92.9%` on `n=42`) overstated live SPA healing (`61.9%` on `n=42`, ECE `0.3374` vs `0.0204`)**—mostly because injecting DOM mutations into live SauceDemo detached React handlers (`15/16` live abstentions). Zero wrong heals shipped in either mode.
- **Ask-the-Run Q&A dropped from `100.0%` (`32/32` verbatim template triggers) to `43.8%` (`7/16`) on blind paraphrased/typo/multi-hop questions**, exposing the exact ceiling of deterministic keyword routing before real-model tool calling.
- **Confidence scores (`0.50`–`0.85`) stayed flat at `86.7%` heal rate (`n=120`)**, so our feedback loop honestly kept the threshold unchanged (`no_change`) instead of overfitting.

Scope note: `v0.1.0` validates the deterministic architecture, safety sandboxes, and benchmark harness using `LLM_PROVIDER=mock` and a simulated 64-commit risk history (`is_simulated=True`); live Anthropic/Ollama runs (`--real-model` with hard `$` cost cap) and Docker Compose/Grafana stacks remain unverified until I run them on a key-configured Docker host.

Repo (`v0.1.0`, MIT): https://github.com/gokulkrishnan99/healtriage-qa *(owner/repo configured under `[tool.healtriage]` in `pyproject.toml`)*
