"""Unit tests for RiskSelectionAgent causality, safety nets, flaky separation, CLI & replay."""

from __future__ import annotations

import json
from pathlib import Path

import yaml
from benchmarks.baselines.risk_baselines import (
    compute_apfd,
    run_all_phase6_risk_baselines,
    run_shifted_phase6_risk_baselines,
)
from benchmarks.datasets.risk_replay_history import (
    generate_shifted_simulated_change_history,
    generate_simulated_change_history,
)

from healtriage.agents.risk_selection import (
    RiskSelectionAgent,
    RiskSelectionRequest,
    RiskTestMetadata,
    TestHistoryRecord,
    compute_flip_rate,
    fit_risk_weights,
)
from healtriage.cli import discover_repo_test_universe, parse_budget_spec
from healtriage.cli import main as cli_main
from healtriage.knowledge.store import KnowledgeStore
from healtriage.llm import MockLLMAdapter
from healtriage.models import LLMProvider

REPO_ROOT = Path(__file__).resolve().parents[2]


def _sample_universe() -> list[RiskTestMetadata]:
    return [
        RiskTestMetadata(
            node_id="tests/smoke/test_smoke_login.py::test_smoke",
            is_smoke=True,
            covered_files=["src/login.py"],
            base_duration_s=2.0,
        ),
        RiskTestMetadata(
            node_id="tests/e2e/test_cart.py::test_checkout_real_regression",
            is_smoke=False,
            covered_files=["src/cart.py"],
            base_duration_s=2.0,
        ),
        RiskTestMetadata(
            node_id="tests/e2e/test_cart.py::test_chronic_flaky",
            is_smoke=False,
            covered_files=["src/other.py"],
            base_duration_s=2.0,
        ),
        RiskTestMetadata(
            node_id="tests/e2e/test_inventory.py::test_unrelated",
            is_smoke=False,
            covered_files=["src/inv.py"],
            base_duration_s=5.0,
        ),
    ]


def test_causal_no_future_leakage_invariant() -> None:
    """Mutating future commits (index >= t) must produce bit-for-bit identical decisions at t."""
    universe = _sample_universe()
    past_only = [
        TestHistoryRecord(
            commit_index=i,
            commit_id=f"c{i}",
            changed_files=["src/cart.py"],
            failed_tests=["tests/e2e/test_cart.py::test_checkout_real_regression"],
            durations_s={u.node_id: u.base_duration_s for u in universe},
        )
        for i in range(4)
    ]
    corrupted_future = [
        *past_only,
        TestHistoryRecord(
            commit_index=10,
            commit_id="c10_future",
            changed_files=["src/inv.py"],
            failed_tests=["tests/e2e/test_inventory.py::test_unrelated"],
        ),
        TestHistoryRecord(
            commit_index=11,
            commit_id="c11_future",
            changed_files=["src/cart.py"],
            failed_tests=["tests/e2e/test_cart.py::test_chronic_flaky"],
        ),
    ]
    req = RiskSelectionRequest(
        diff_ref="c4",
        changed_files=["src/cart.py"],
        budget_tests=2,
        run_number=5,
        current_commit_index=4,
    )
    res_past = RiskSelectionAgent(
        universe=universe, history=past_only, full_run_interval=99
    ).select(req)
    res_future = RiskSelectionAgent(
        universe=universe, history=corrupted_future, full_run_interval=99
    ).select(req)

    assert res_past.selected_node_ids == res_future.selected_node_ids
    assert [t.risk_score for t in res_past.ranked_tests] == [
        t.risk_score for t in res_future.ranked_tests
    ]


def test_safety_nets_smoke_cold_start_periodic_and_low_confidence() -> None:
    universe = _sample_universe()

    # 1. Cold start -> selects all
    cold = RiskSelectionAgent(universe=universe, history=[]).select(
        RiskSelectionRequest(changed_files=["src/cart.py"], budget_tests=2)
    )
    assert cold.fallback_triggered is True and cold.fallback_reason == "cold_start"
    assert cold.selected_count == len(universe)

    hist = [
        TestHistoryRecord(
            commit_index=0,
            commit_id="c0",
            changed_files=["src/cart.py"],
            failed_tests=["tests/e2e/test_cart.py::test_checkout_real_regression"],
        )
    ]

    # 2. Periodic full-run interval
    periodic = RiskSelectionAgent(universe=universe, history=hist, full_run_interval=5).select(
        RiskSelectionRequest(changed_files=["src/cart.py"], budget_tests=2, run_number=5)
    )
    assert periodic.fallback_triggered is True
    assert periodic.fallback_reason == "periodic_full_run"
    assert periodic.selected_count == len(universe)

    # 3. Low confidence on unknown changed file
    low_conf = RiskSelectionAgent(
        universe=universe, history=hist, min_confidence=0.35, full_run_interval=99
    ).select(RiskSelectionRequest(changed_files=["src/brand_new_module.py"], budget_tests=2))
    assert low_conf.fallback_triggered is True
    assert low_conf.fallback_reason == "low_confidence"
    assert low_conf.selected_count == len(universe)

    # 4. Always includes smoke even under tight budget=1
    smoke_forced = RiskSelectionAgent(
        universe=universe, history=hist, min_confidence=0.10, full_run_interval=99
    ).select(RiskSelectionRequest(changed_files=["src/cart.py"], budget_tests=1, run_number=2))
    assert "tests/smoke/test_smoke_login.py::test_smoke" in smoke_forced.selected_node_ids


def test_flaky_separation_and_llm_never_modifies_selection(tmp_path: Path) -> None:
    universe = _sample_universe()
    # Alternate pass/fail 8 times on flaky test (uncorrelated with src/cart.py)
    hist = [
        TestHistoryRecord(
            commit_index=i,
            commit_id=f"c{i}",
            changed_files=["src/cart.py"],
            failed_tests=(
                ["tests/e2e/test_cart.py::test_checkout_real_regression"]
                + (["tests/e2e/test_cart.py::test_chronic_flaky"] if i % 2 == 0 else [])
            ),
            flaky_tests=(["tests/e2e/test_cart.py::test_chronic_flaky"] if i % 2 == 0 else []),
        )
        for i in range(8)
    ]
    assert compute_flip_rate([True, False, True, False]) == 1.0

    weights = fit_risk_weights(hist, universe)
    store = KnowledgeStore(db_path=tmp_path / "k.db", index_path=tmp_path / "k.faiss")
    req = RiskSelectionRequest(
        changed_files=["src/cart.py"], budget_tests=2, run_number=2, current_commit_index=8
    )

    no_llm = RiskSelectionAgent(
        universe=universe,
        history=hist,
        weights=weights,
        knowledge_store=store,
        full_run_interval=99,
    ).select(req)
    with_llm = RiskSelectionAgent(
        universe=universe,
        history=hist,
        weights=weights,
        llm=MockLLMAdapter(),
        full_run_interval=99,
    ).select(req)

    # LLM may ONLY write narrative, never alter score or selected tests
    assert no_llm.selected_node_ids == with_llm.selected_node_ids
    assert [t.risk_score for t in no_llm.ranked_tests] == [
        t.risk_score for t in with_llm.ranked_tests
    ]

    flaky_row = next(t for t in no_llm.ranked_tests if "test_chronic_flaky" in t.node_id)
    real_row = next(t for t in no_llm.ranked_tests if "test_checkout_real_regression" in t.node_id)
    assert flaky_row.is_flaky_suspected is True
    assert real_row.risk_score > flaky_row.risk_score
    assert real_row.selected is True
    assert store.get_decision(no_llm.explainability.decision_id) is not None


def test_cli_select_and_static_pr_workflow(tmp_path: Path) -> None:
    assert parse_budget_spec("40") == (40, None)
    assert parse_budget_spec("2m") == (None, 120.0)
    assert parse_budget_spec("45s") == (None, 45.0)

    universe_file = tmp_path / "universe.json"
    universe_file.write_text(
        json.dumps([u.model_dump(mode="json") for u in _sample_universe()]),
        encoding="utf-8",
    )
    empty_hist = tmp_path / "empty_hist.json"
    empty_hist.write_text("[]", encoding="utf-8")
    out_file = tmp_path / "selected.txt"
    rc = cli_main(
        [
            "select",
            "--diff",
            "HEAD~1..HEAD",
            "--budget",
            "2",
            "--changed-files",
            "src/cart.py",
            "--universe-json",
            str(universe_file),
            "--history-json",
            str(empty_hist),
            "--output",
            str(out_file),
        ]
    )
    assert rc == 0
    lines = [ln for ln in out_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 4  # Cold start with empty history safely emits full universe

    # With real repo git history, budget=2 selects smoke + matched regression test
    out_git = tmp_path / "selected_git.txt"
    rc_git = cli_main(
        [
            "select",
            "--diff",
            "HEAD~1..HEAD",
            "--budget",
            "2",
            "--run-number",
            "2",
            "--changed-files",
            "src/cart.py",
            "--universe-json",
            str(universe_file),
            "--output",
            str(out_git),
        ]
    )
    assert rc_git == 0
    git_lines = [ln for ln in out_git.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(git_lines) == 2

    ci_cfg = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    )
    steps = ci_cfg["jobs"]["e2e"]["steps"]
    assert any("healtriage select" in str(st.get("run", "")) for st in steps)
    assert LLMProvider.MOCK == "mock"

    discovered = discover_repo_test_universe(test_paths=("tests/unit/test_scaffold.py",))
    assert len(discovered) >= 10
    assert any("tests/unit/test_scaffold.py::" in item.node_id for item in discovered)


def test_simulated_108_test_64_commit_history_and_shifted_risk_baselines() -> None:
    specs, history = generate_simulated_change_history(REPO_ROOT, seed=42)
    assert len(specs) >= 100
    assert len(history) >= 60
    assert all(c.is_simulated for c in history)
    assert compute_apfd(["a", "b", "c"], ["a"]) > 0.7

    results, extra = run_all_phase6_risk_baselines(REPO_ROOT, dev_cutoff=36, budget_tests=32)
    assert {
        "risk_run_all:none",
        "risk_random:none",
        "risk_smoke_only:none",
        "risk_path_heuristic:none",
        "risk_recently_failed:none",
        "risk_agent:deterministic",
    } <= set(results)
    agent_sum = results["risk_agent:deterministic"]
    rand_sum = results["risk_random:none"]
    assert (agent_sum.risk_time_saved_pct or 0.0) > 50.0
    assert (agent_sum.risk_recall or 0.0) >= (rand_sum.risk_recall or 0.0)
    assert (agent_sum.risk_apfd or 0.0) > (rand_sum.risk_apfd or 0.0)
    assert extra["risk_agent:deterministic"]["avg_selected"] <= 32

    s_specs, s_history = generate_shifted_simulated_change_history(REPO_ROOT, seed=1337)
    assert len(s_specs) == 120
    assert len(s_history) == 64
    assert all(c.is_simulated for c in s_history)
    s_results, _ = run_shifted_phase6_risk_baselines(REPO_ROOT, dev_cutoff=36, budget_tests=32)
    assert (s_results["risk_shift_agent:deterministic"].risk_recall or 0.0) > (
        s_results["risk_shift_path_heuristic:none"].risk_recall or 0.0
    )
