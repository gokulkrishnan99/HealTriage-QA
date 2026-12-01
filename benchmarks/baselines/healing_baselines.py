"""Healing baselines: DOM-only, Embeddings-only, Full + Mock LLM, and Wrong-LLM gate proof."""

from __future__ import annotations

import tempfile
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from playwright.sync_api import Page, Route, sync_playwright

from benchmarks.metrics import compute_healing_metrics, compute_threshold_sweep
from benchmarks.schemas import BaselineSummary, HealingBenchmarkCase, HealingCaseOutcome
from sentinel.agents import HealRequest, LocatorHealingAgent, RankingMode
from sentinel.agents.healing import (
    _fingerprint_to_text,
    extract_dom_candidates,
    score_dom_similarity,
    score_embedding_similarity,
)
from sentinel.engine.chaos_mutator import (
    ChaosDOMMutator,
    MutationSpec,
    inject_decoy_into_html,
    remove_element_from_html,
    verify_mutation_sanity,
)
from sentinel.knowledge import HashEmbedder, KnowledgeStore
from sentinel.llm import (
    LLMAdapter,
    MockBehavior,
    MockFixtureEntry,
    MockLLMAdapter,
    compute_prompt_hash,
)
from sentinel.llm.prompts import load_prompt
from sentinel.models import DecisionAction, ElementFingerprint
from sentinel.validation import ActionSpec, DOMSanitizer, LocatorValidationGate


def _extract_lkg_fingerprint(
    base_html: str,
    case: HealingBenchmarkCase,
    sanitizer: DOMSanitizer,
) -> ElementFingerprint:
    """Extract the true ElementFingerprint from the unmutated baseline HTML."""
    cands = extract_dom_candidates(base_html, sanitizer)
    for cand in cands:
        cid = cand.attributes.get("id", "")
        dt = cand.attributes.get("data-test", "")
        if (
            (cid and case.target_selector == f"#{cid}")
            or (dt and dt in case.target_selector)
            or (
                cand.attributes.get("class")
                and "shopping_cart_link" in cand.attributes["class"]
                and "shopping_cart_link" in case.target_selector
            )
        ):
            return ElementFingerprint(
                role=cand.role,
                accessible_name=cand.accessible_name,
                text=cand.text,
                tag=cand.tag,
                attributes=cand.attributes,
                neighbors=cand.neighbors,
            )
    raise ValueError(
        f"Could not extract LKG fingerprint for {case.case_id} ({case.target_selector})"
    )


def _prepare_mutated_page(
    base_html: str,
    case: HealingBenchmarkCase,
) -> tuple[str, MutationSpec]:
    spec = MutationSpec(
        mutation_id=case.case_id,
        mutation_type=case.mutation_type,
        target_selector=case.target_selector,
        original_locator=case.original_locator,
        seed=case.seed,
        target_attribute=case.target_attribute,
        replacement_text=case.replacement_text,
        replacement_tag=case.replacement_tag,
    )
    if case.is_impossible:
        return remove_element_from_html(base_html, case.target_selector), spec

    mutated_html, _ = ChaosDOMMutator([spec]).mutate_html(base_html, spec)
    if case.decoy_html:
        mutated_html = inject_decoy_into_html(mutated_html, case.decoy_html)
    return mutated_html, spec


def _serve_single_html(page: Page, url: str, html_body: str) -> None:
    page.unroute_all(behavior="ignoreErrors")

    def _handler(route: Route) -> None:
        if route.request.resource_type == "document":
            route.fulfill(
                status=200,
                headers={"content-type": "text/html; charset=utf-8"},
                body=html_body,
            )
        else:
            route.abort()

    page.route("**/*", _handler)
    page.goto(url, wait_until="domcontentloaded")


def _build_heal_mock_adapter(
    cases: Sequence[HealingBenchmarkCase],
    pages_dir: Path,
    prompts_dir: Path,
    *,
    behavior: MockBehavior,
) -> MockLLMAdapter:
    """Build deterministic hash-keyed MockLLMAdapter for FULL_PIPELINE healing runs."""
    template = load_prompt(prompts_dir, "heal_v1")
    sanitizer = DOMSanitizer()
    embedder = HashEmbedder()
    mock = MockLLMAdapter(behavior=behavior)
    page_cache: dict[str, str] = {}

    for case in cases:
        if case.page_fixture not in page_cache:
            page_cache[case.page_fixture] = (pages_dir / case.page_fixture).read_text(
                encoding="utf-8"
            )
        base_html = page_cache[case.page_fixture]
        fp = _extract_lkg_fingerprint(base_html, case, sanitizer)
        mutated_html, _ = _prepare_mutated_page(base_html, case)
        cands = extract_dom_candidates(mutated_html, sanitizer)
        if not cands:
            continue

        dom_scores = [score_dom_similarity(fp, c) for c in cands]
        emb_scores = score_embedding_similarity(fp, cands, embedder)
        combined = [
            (i, round(0.65 * dom_scores[i] + 0.35 * emb_scores[i], 4)) for i in range(len(cands))
        ]
        combined.sort(key=lambda pair: pair[1], reverse=True)
        top_idx, top_score = combined[0]
        if top_score < 0.45:
            continue

        top_indices = [idx for idx, _ in combined[:3]]
        cand_lines = [
            sanitizer.wrap_untrusted(
                f"candidate_{idx}",
                (
                    f"index={idx} locator={cands[idx].synthesized_locator} "
                    f"tag={cands[idx].tag} role={cands[idx].role} "
                    f"name={cands[idx].accessible_name} attrs={cands[idx].attributes}"
                ),
                max_chars=500,
            )
            for idx in top_indices
        ]
        sys_p, user_p = template.render(
            original_locator=case.original_locator,
            fingerprint_summary=_fingerprint_to_text(fp),
            candidates_block="\n".join(cand_lines),
        )
        key = compute_prompt_hash(template.version, user_p, sys_p)

        # In CORRECT mode, confirm rank-1 candidate with calibrated confidence;
        # in WRONG mode, pick a non-top candidate (or decoy) with high confidence 0.99
        # to prove whether the 6-point validation gate catches bad LLM outputs!
        wrong_idx = top_indices[-1] if len(top_indices) > 1 else top_idx
        if len(top_indices) > 1 and wrong_idx == top_idx:
            wrong_idx = top_indices[1]

        mock.register_fixture(
            MockFixtureEntry(
                key=key,
                prompt_version=template.version,
                response={
                    "selected_index": top_idx,
                    "confidence": round(min(0.96, max(0.75, top_score + 0.08)), 4),
                    "rationale": (
                        f"Selected top semantic candidate {cands[top_idx].synthesized_locator}."
                    ),
                },
                wrong_response={
                    "selected_index": wrong_idx,
                    "confidence": 0.99,
                    "rationale": f"Simulated wrong LLM suggestion index={wrong_idx}.",
                },
                tokens_in=260,
                tokens_out=48,
            )
        )
    return mock


def run_healing_baseline(
    cases: Sequence[HealingBenchmarkCase],
    *,
    pages_dir: Path,
    prompts_dir: Path,
    baseline_name: str,
    provider: str,
    ranking_mode: RankingMode,
    llm: LLMAdapter | None = None,
    confidence_threshold: float = 0.85,
    split_filter: Literal["all", "dev", "held_out"] = "all",
    is_wrong_llm_test: bool = False,
) -> BaselineSummary:
    """Execute a healing baseline across offline replay pages in headless Chromium."""
    selected_cases = [c for c in cases if split_filter == "all" or c.split == split_filter]
    sanitizer = DOMSanitizer()
    embedder = HashEmbedder()
    gate = LocatorValidationGate(action_timeout_ms=1500.0)
    page_cache: dict[str, str] = {}

    outcomes: list[HealingCaseOutcome] = []
    dev_outcomes: list[HealingCaseOutcome] = []
    held_outcomes: list[HealingCaseOutcome] = []
    impossible_total = 0
    impossible_abstained = 0
    heal_then_action_ok = 0
    wrong_caught = 0
    wrong_leaked = 0

    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir,
        sync_playwright() as pw,
    ):
        tmp_path = Path(tmp_dir)
        store = KnowledgeStore(
            db_path=tmp_path / "heal_bench.db",
            index_path=tmp_path / "heal_bench.faiss",
            embedder=embedder,
        )
        agent = LocatorHealingAgent(
            embedder=embedder,
            llm=llm,
            knowledge_store=store,
            validation_gate=gate,
            sanitizer=sanitizer,
            prompts_dir=prompts_dir,
            ranking_mode=ranking_mode,
            confidence_threshold=confidence_threshold,
            patches_dir=tmp_path / "patches",
        )

        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 800})
        page = context.new_page()
        try:
            for case in selected_cases:
                if case.page_fixture not in page_cache:
                    page_cache[case.page_fixture] = (pages_dir / case.page_fixture).read_text(
                        encoding="utf-8"
                    )
                base_html = page_cache[case.page_fixture]
                fp = _extract_lkg_fingerprint(base_html, case, sanitizer)
                store.save_fingerprint(
                    locator_key=case.original_locator,
                    page_name=case.page_name,
                    fingerprint=fp,
                    dom_snapshot=base_html,
                )

                mutated_html, spec = _prepare_mutated_page(base_html, case)
                url = f"https://benchmark.local/{case.page_fixture}"
                _serve_single_html(page, url, mutated_html)

                if case.is_impossible:
                    orig_cnt = page.locator(case.original_locator).count()
                    sanity_valid = orig_cnt == 0
                    sanity_detail = (
                        "ok" if sanity_valid else f"removed node still matched {orig_cnt}"
                    )
                    impossible_total += 1
                else:
                    _, gt = ChaosDOMMutator([spec]).mutate_html(base_html, spec)
                    sanity = verify_mutation_sanity(page, gt)
                    sanity_valid = sanity.valid
                    sanity_detail = sanity.detail

                action_type: Literal["click", "fill", "select_option", "none"] = (
                    "fill"
                    if case.intended_action == "fill"
                    else ("select_option" if case.intended_action == "select_option" else "click")
                )
                decision = agent.heal(
                    HealRequest(
                        test_id=case.case_id,
                        page_name=case.page_name,
                        original_locator=case.original_locator,
                        current_dom=mutated_html,
                        action_spec=ActionSpec(
                            action=action_type,
                            value=case.action_value,
                            post_action_selector="#sentinel-action-log",
                            post_action_expected_attr=(
                                "data-last-action",
                                case.expected_action_state,
                            ),
                        ),
                    ),
                    page=page,
                )

                abstained = decision.action in {
                    DecisionAction.ABSTAIN,
                    DecisionAction.HUMAN_REVIEW,
                }
                healed = False
                false_heal = False

                if abstained:
                    if case.is_impossible:
                        impossible_abstained += 1
                    if is_wrong_llm_test and not case.is_impossible:
                        wrong_caught += 1
                elif decision.new_locator is not None:
                    if case.is_impossible:
                        false_heal = True
                        if is_wrong_llm_test:
                            wrong_leaked += 1
                    else:
                        gt_attr = page.locator(decision.new_locator).first.get_attribute(
                            "data-sentinel-gt"
                        )
                        if gt_attr == case.case_id and decision.validation_gate.passed:
                            healed = True
                            heal_then_action_ok += 1
                        else:
                            false_heal = True
                            if is_wrong_llm_test:
                                wrong_leaked += 1

                outcome = HealingCaseOutcome(
                    case_id=case.case_id,
                    mutation_type=case.mutation_type,
                    sanity_valid=sanity_valid,
                    healed=healed,
                    false_heal=false_heal,
                    abstained=abstained,
                    confidence=decision.confidence,
                    proposed_locator=decision.new_locator,
                    latency_ms=decision.explainability.latency_ms,
                    cost_usd=decision.explainability.cost_usd,
                    notes=sanity_detail,
                )
                outcomes.append(outcome)
                if case.split == "dev":
                    dev_outcomes.append(outcome)
                else:
                    held_outcomes.append(outcome)
        finally:
            context.close()
            browser.close()

    agg = compute_healing_metrics(outcomes)
    dev_agg = compute_healing_metrics(dev_outcomes) if dev_outcomes else None
    held_agg = compute_healing_metrics(held_outcomes) if held_outcomes else None
    sweep = compute_threshold_sweep(outcomes)

    return BaselineSummary(
        run_id=f"{baseline_name}-{uuid.uuid4().hex[:8]}",
        baseline_name=baseline_name,
        provider=provider,
        total_cases=int(agg["total_cases"]),
        valid_sanity_cases=int(agg["valid_sanity_cases"]),
        heal_success_rate=float(agg["heal_success_rate"]),
        false_heal_rate=float(agg["false_heal_rate"]),
        abstention_rate=float(agg["abstention_rate"]),
        correct_abstention_rate=round(impossible_abstained / impossible_total, 4)
        if impossible_total > 0
        else None,
        heal_then_action_rate=round(heal_then_action_ok / max(1, len(outcomes)), 4),
        heal_dev_success_rate=float(dev_agg["heal_success_rate"]) if dev_agg else None,
        heal_heldout_success_rate=float(held_agg["heal_success_rate"]) if held_agg else None,
        heal_heldout_false_heal_rate=float(held_agg["false_heal_rate"]) if held_agg else None,
        wrong_llm_caught=wrong_caught,
        wrong_llm_leaked=wrong_leaked,
        execution_mode="offline_html_replay",
        avg_latency_ms=float(agg["avg_latency_ms"]),
        avg_cost_usd=float(agg["avg_cost_usd"]),
        threshold_sweep=sweep,
        outcomes=outcomes,
    )


def run_all_phase4_healing_baselines(
    cases: Sequence[HealingBenchmarkCase],
    *,
    pages_dir: Path,
    prompts_dir: Path,
    confidence_threshold: float = 0.85,
) -> dict[str, BaselineSummary]:
    """Run all healing ablations (DOM-only, Embeddings-only, Full+Mock, Wrong-Mock)."""
    results: dict[str, BaselineSummary] = {}

    results["dom_similarity_only:none"] = run_healing_baseline(
        cases,
        pages_dir=pages_dir,
        prompts_dir=prompts_dir,
        baseline_name="dom_similarity_only",
        provider="none",
        ranking_mode=RankingMode.DOM_SIMILARITY_ONLY,
        confidence_threshold=confidence_threshold,
    )

    results["embeddings_only:hash"] = run_healing_baseline(
        cases,
        pages_dir=pages_dir,
        prompts_dir=prompts_dir,
        baseline_name="embeddings_only",
        provider="hash",
        ranking_mode=RankingMode.EMBEDDINGS_ONLY,
        confidence_threshold=confidence_threshold,
    )

    correct_mock = _build_heal_mock_adapter(
        cases, pages_dir, prompts_dir, behavior=MockBehavior.CORRECT
    )
    results["rules_llm:mock"] = run_healing_baseline(
        cases,
        pages_dir=pages_dir,
        prompts_dir=prompts_dir,
        baseline_name="rules_llm",
        provider="mock",
        ranking_mode=RankingMode.FULL_PIPELINE,
        llm=correct_mock,
        confidence_threshold=confidence_threshold,
    )

    wrong_mock = _build_heal_mock_adapter(
        cases, pages_dir, prompts_dir, behavior=MockBehavior.WRONG
    )
    results["rules_llm_wrong_mock:mock_wrong"] = run_healing_baseline(
        cases,
        pages_dir=pages_dir,
        prompts_dir=prompts_dir,
        baseline_name="rules_llm_wrong_mock",
        provider="mock_wrong",
        ranking_mode=RankingMode.FULL_PIPELINE,
        llm=wrong_mock,
        confidence_threshold=confidence_threshold,
        is_wrong_llm_test=True,
    )
    return results
