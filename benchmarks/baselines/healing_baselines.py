"""Healing baselines: DOM-only, Embeddings-only, Full + Mock LLM, and Wrong-LLM gate proof."""

from __future__ import annotations

import tempfile
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from playwright.sync_api import Page, Route, sync_playwright

from benchmarks.metrics import (
    compute_healing_ece,
    compute_healing_metrics,
    compute_healing_slices,
    compute_split_composition,
    compute_threshold_sweep,
    wilson_ci,
)
from benchmarks.schemas import BaselineSummary, HealingBenchmarkCase, HealingCaseOutcome
from healtriage.agents import HealRequest, LocatorHealingAgent, RankingMode
from healtriage.agents.healing import (
    DOMCandidate,
    _fingerprint_to_text,
    extract_dom_candidates,
    score_dom_similarity,
    score_embedding_similarity,
)
from healtriage.engine.chaos_mutator import (
    ChaosDOMMutator,
    MutationSpec,
    inject_decoy_into_html,
    mutate_live_page,
    remove_element_from_html,
    verify_mutation_sanity,
)
from healtriage.knowledge import HashEmbedder, KnowledgeStore
from healtriage.llm import (
    LLMAdapter,
    MockBehavior,
    MockFixtureEntry,
    MockLLMAdapter,
    compute_prompt_hash,
)
from healtriage.llm.prompts import load_prompt
from healtriage.models import MANDATORY_HEAL_GATES, DecisionAction, ElementFingerprint, MutationType
from healtriage.validation import ActionSpec, DOMSanitizer, LocatorValidationGate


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
        ph = cand.attributes.get("placeholder", "")
        if (
            (cid and case.target_selector == f"#{cid}")
            or (dt and f'"{dt}"' in case.target_selector)
            or (ph and f'"{ph}"' in case.target_selector)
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
        mutated_html = inject_decoy_into_html(
            mutated_html,
            case.decoy_html,
            container_selector=case.decoy_container_selector,
        )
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


def _is_visible_enabled_interactive(cand: DOMCandidate) -> bool:
    """Return True if candidate represents a real, visible, enabled interactive element."""
    if cand.tag not in {"button", "input", "a", "select", "textarea"}:
        return False
    if "disabled" in cand.attributes:
        return False
    return cand.attributes.get("type", "").lower() != "hidden"


def _select_plausible_wrong_index(
    cands: Sequence[DOMCandidate],
    *,
    top_idx: int,
    top_indices: Sequence[int],
    case: HealingBenchmarkCase,
) -> int:
    """Choose a real, visible, enabled WRONG element on the page (decoy preferred)."""
    # 1. Prefer an explicitly injected decoy button on decoy cases
    for idx, cand in enumerate(cands):
        cid = cand.attributes.get("id", "")
        if cid.startswith("decoy-btn-") and _is_visible_enabled_interactive(cand):
            return idx

    # 2. Prefer another real visible/enabled interactive element of the SAME tag/role if possible
    top_loc = cands[top_idx].synthesized_locator
    top_tag = cands[top_idx].tag
    for idx, cand in enumerate(cands):
        if (
            idx != top_idx
            and cand.tag == top_tag
            and cand.synthesized_locator != top_loc
            and _is_visible_enabled_interactive(cand)
        ):
            return idx

    # 3. Any other real visible/enabled interactive element in top candidates or full DOM
    for idx in [*top_indices, *range(len(cands))]:
        cand = cands[idx]
        if (
            idx != top_idx
            and cand.synthesized_locator != top_loc
            and _is_visible_enabled_interactive(cand)
        ):
            return idx
    return top_indices[-1] if len(top_indices) > 1 else top_idx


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
        # in WRONG mode, pick a non-top candidate;
        # in PLAUSIBLE_WRONG mode, pick a real, visible, enabled WRONG element (decoy preferred).
        wrong_idx = top_indices[-1] if len(top_indices) > 1 else top_idx
        if len(top_indices) > 1 and wrong_idx == top_idx:
            wrong_idx = top_indices[1]
        plausible_wrong_idx = _select_plausible_wrong_index(
            cands, top_idx=top_idx, top_indices=top_indices, case=case
        )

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
                plausible_wrong_response={
                    "selected_index": plausible_wrong_idx,
                    "confidence": 0.99,
                    "rationale": (
                        f"Simulated plausible-wrong real interactive element "
                        f"{cands[plausible_wrong_idx].synthesized_locator}."
                    ),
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
    knowledge_store: KnowledgeStore | None = None,
    use_feedback_memory: bool = False,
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
    gate_rejection_counts: dict[str, int] = {gate_name: 0 for gate_name in MANDATORY_HEAL_GATES}
    gate_rejection_counts["pre_gate_abstain"] = 0

    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir,
        sync_playwright() as pw,
    ):
        tmp_path = Path(tmp_dir)
        store = knowledge_store or KnowledgeStore(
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
            use_feedback_memory=use_feedback_memory,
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
                            post_action_selector="#healtriage-action-log",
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
                failed_gates = [
                    chk.name
                    for chk in decision.validation_gate.checks
                    if not chk.passed and chk.detail != "Abstained before gate"
                ]

                if abstained:
                    if case.is_impossible:
                        impossible_abstained += 1
                    if is_wrong_llm_test and not case.is_impossible:
                        wrong_caught += 1
                        pre_gate = any(
                            chk.detail == "Abstained before gate"
                            for chk in decision.validation_gate.checks
                        )
                        if pre_gate or not failed_gates:
                            gate_rejection_counts["pre_gate_abstain"] += 1
                        else:
                            first_gate = next(
                                (g for g in MANDATORY_HEAL_GATES if g in failed_gates),
                                failed_gates[0],
                            )
                            gate_rejection_counts[first_gate] = (
                                gate_rejection_counts.get(first_gate, 0) + 1
                            )
                elif decision.new_locator is not None:
                    if case.is_impossible:
                        false_heal = True
                        if is_wrong_llm_test:
                            wrong_leaked += 1
                    else:
                        gt_attr = page.locator(decision.new_locator).first.get_attribute(
                            "data-healtriage-gt"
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
                    page_name=case.page_name,
                    split=case.split,
                    is_decoy=case.is_decoy,
                    is_impossible=case.is_impossible,
                    sanity_valid=sanity_valid,
                    healed=healed,
                    false_heal=false_heal,
                    abstained=abstained,
                    confidence=decision.confidence,
                    proposed_locator=decision.new_locator,
                    failed_gates=failed_gates,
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
    by_mut, by_page, decoy_slice = compute_healing_slices(outcomes)
    split_comp = compute_split_composition(selected_cases)
    heal_ece, heal_bins = compute_healing_ece(outcomes)
    total_cnt = len(outcomes)
    healed_cnt = sum(1 for o in outcomes if o.healed)
    false_cnt = sum(1 for o in outcomes if o.false_heal)

    return BaselineSummary(
        run_id=f"{baseline_name}-{uuid.uuid4().hex[:8]}",
        baseline_name=baseline_name,
        provider=provider,
        total_cases=int(agg["total_cases"]),
        valid_sanity_cases=int(agg["valid_sanity_cases"]),
        heal_success_rate=float(agg["heal_success_rate"]),
        heal_ci_95=wilson_ci(healed_cnt, total_cnt),
        false_heal_rate=float(agg["false_heal_rate"]),
        false_heal_ci_95=wilson_ci(false_cnt, total_cnt),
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
        gate_rejection_counts=gate_rejection_counts if is_wrong_llm_test else {},
        heal_ece=heal_ece,
        heal_calibration_bins=heal_bins,
        slice_by_mutation=by_mut,
        slice_by_page=by_page,
        decoy_slice=decoy_slice,
        split_composition=split_comp,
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
    """Run all healing ablations (DOM-only, Embeddings-only, Full+Mock, Wrong/Plausible)."""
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

    plausible_wrong_mock = _build_heal_mock_adapter(
        cases, pages_dir, prompts_dir, behavior=MockBehavior.PLAUSIBLE_WRONG
    )
    results["rules_llm_plausible_wrong:mock_plausible_wrong"] = run_healing_baseline(
        cases,
        pages_dir=pages_dir,
        prompts_dir=prompts_dir,
        baseline_name="rules_llm_plausible_wrong",
        provider="mock_plausible_wrong",
        ranking_mode=RankingMode.FULL_PIPELINE,
        llm=plausible_wrong_mock,
        confidence_threshold=confidence_threshold,
        is_wrong_llm_test=True,
    )
    return results


_LIVE_SUBSET_SPECS: tuple[tuple[str, str, MutationType, str, str, int, dict[str, str]], ...] = (
    # (case_id, page_name, mtype, target_sel, orig_loc, seed, extra)
    (
        "live_id_01",
        "login",
        MutationType.ID_RENAME,
        "#login-button",
        "#login-button",
        9001,
        {
            "action": "click",
            "post_sel": '[data-test="error"]',
            "post_text": "Username is required",
        },
    ),
    (
        "live_id_02",
        "inventory",
        MutationType.ID_RENAME,
        "#add-to-cart-sauce-labs-backpack",
        "#add-to-cart-sauce-labs-backpack",
        9002,
        {
            "action": "click",
            "post_sel": ".shopping_cart_badge",
            "post_text": "1",
        },
    ),
    (
        "live_cls_01",
        "login",
        MutationType.CLASS_CHANGE,
        "#login-button",
        "input.submit-button",
        9003,
        {
            "action": "click",
            "post_sel": '[data-test="error"]',
            "post_text": "Username is required",
        },
    ),
    (
        "live_cls_02",
        "inventory",
        MutationType.CLASS_CHANGE,
        "a.shopping_cart_link",
        "a.shopping_cart_link",
        9004,
        {
            "action": "click",
            "post_sel": "#checkout",
            "post_text": "Checkout",
        },
    ),
    (
        "live_attr_01",
        "login",
        MutationType.ATTRIBUTE_REMOVAL,
        'input[data-test="username"]',
        '[data-test="username"]',
        9005,
        {
            "attr": "data-test",
            "action": "fill",
            "val": "standard_user",
            "post_sel": "#user-name",
        },
    ),
    (
        "live_attr_02",
        "inventory",
        MutationType.ATTRIBUTE_REMOVAL,
        'select[data-test="product-sort-container"]',
        '[data-test="product-sort-container"]',
        9006,
        {
            "attr": "data-test",
            "action": "select_option",
            "val": "lohi",
            "post_sel": ".inventory_item_price",
            "post_text": "$7.99",
        },
    ),
    (
        "live_text_01",
        "cart",
        MutationType.TEXT_CHANGE,
        "#checkout",
        "button:has-text('Checkout')",
        9007,
        {
            "rep_text": "Proceed Now",
            "action": "click",
            "post_sel": "#first-name",
        },
    ),
    (
        "live_text_02",
        "inventory",
        MutationType.TEXT_CHANGE,
        "#react-burger-menu-btn",
        "button:has-text('Open Menu')",
        9008,
        {
            "rep_text": "MenuNav",
            "action": "click",
            "post_sel": "#logout_sidebar_link",
        },
    ),
    (
        "live_moved_01",
        "cart",
        MutationType.ELEMENT_MOVED,
        "#checkout",
        ".cart_footer > #checkout",
        9009,
        {
            "action": "click",
            "post_sel": "#first-name",
        },
    ),
    (
        "live_moved_02",
        "checkout_step_one",
        MutationType.ELEMENT_MOVED,
        "#cancel",
        ".checkout_buttons > #cancel",
        9010,
        {
            "action": "click",
            "post_sel": "#checkout",
        },
    ),
    (
        "live_wrap_01",
        "checkout_step_one",
        MutationType.WRAPPER_ADDED,
        "#continue",
        ".checkout_buttons > #continue",
        9011,
        {
            "action": "click",
            "post_sel": '[data-test="error"]',
            "post_text": "First Name is required",
        },
    ),
    (
        "live_wrap_02",
        "cart",
        MutationType.WRAPPER_ADDED,
        "#continue-shopping",
        ".cart_footer > #continue-shopping",
        9012,
        {
            "action": "click",
            "post_sel": ".inventory_list",
        },
    ),
    (
        "live_tag_01",
        "login",
        MutationType.TAG_REPLACED,
        "#login-button",
        "input#login-button",
        9013,
        {
            "rep_tag": "button",
            "action": "click",
            "post_sel": '[data-test="error"]',
            "post_text": "Username is required",
        },
    ),
    (
        "live_tag_02",
        "checkout_step_one",
        MutationType.TAG_REPLACED,
        "#cancel",
        "button#cancel",
        9014,
        {
            "rep_tag": "a",
            "action": "click",
            "post_sel": "#checkout",
        },
    ),
)


def run_live_saucedemo_healing_subset(
    prompts_dir: Path,
    *,
    confidence_threshold: float = 0.85,
) -> BaselineSummary:
    """Run 14 live Chaos-mutated healing checks directly against https://www.saucedemo.com."""
    sanitizer = DOMSanitizer()
    embedder = HashEmbedder()
    gate = LocatorValidationGate(action_timeout_ms=3500.0)
    template = load_prompt(prompts_dir, "heal_v1")
    outcomes: list[HealingCaseOutcome] = []
    heal_then_action_ok = 0

    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir,
        sync_playwright() as pw,
    ):
        tmp_path = Path(tmp_dir)
        store = KnowledgeStore(
            db_path=tmp_path / "live_heal.db",
            index_path=tmp_path / "live_heal.faiss",
            embedder=embedder,
        )
        browser = pw.chromium.launch(headless=True)
        verify_context = browser.new_context()
        verify_page = verify_context.new_page()
        try:
            for case_id, page_name, mtype, target_sel, orig_loc, seed, extra in _LIVE_SUBSET_SPECS:
                context = browser.new_context(viewport={"width": 1280, "height": 800})
                page = context.new_page()
                try:
                    page.goto("https://www.saucedemo.com/", wait_until="domcontentloaded")
                    if page_name != "login":
                        page.get_by_placeholder("Username").fill("standard_user")
                        page.get_by_placeholder("Password").fill("secret_sauce")
                        page.get_by_role("button", name="Login").click()
                        page.locator(".inventory_list").wait_for(state="visible", timeout=10_000)
                    if page_name in {"cart", "checkout_step_one"}:
                        page.locator("#add-to-cart-sauce-labs-backpack").click()
                        page.locator("a.shopping_cart_link").click()
                        page.locator("#checkout").wait_for(state="visible", timeout=10_000)
                    if page_name == "checkout_step_one":
                        page.locator("#checkout").click()
                        page.locator("#first-name").wait_for(state="visible", timeout=10_000)

                    base_html = page.content()
                    fake_case = HealingBenchmarkCase(
                        case_id=case_id,
                        split="held_out",
                        page_name=page_name,
                        page_fixture=f"{page_name}.html",
                        mutation_type=mtype,
                        target_selector=target_sel,
                        original_locator=orig_loc,
                        seed=seed,
                        target_attribute=extra.get("attr"),
                        replacement_text=extra.get("rep_text"),
                        replacement_tag=extra.get("rep_tag"),
                        intended_action=extra["action"],
                        action_value=extra.get("val"),
                        expected_action_state="live",
                    )
                    fp = _extract_lkg_fingerprint(base_html, fake_case, sanitizer)
                    spec = MutationSpec(
                        mutation_id=case_id,
                        mutation_type=mtype,
                        target_selector=target_sel,
                        original_locator=orig_loc,
                        seed=seed,
                        target_attribute=extra.get("attr"),
                        replacement_text=extra.get("rep_text"),
                        replacement_tag=extra.get("rep_tag"),
                    )
                    gt = mutate_live_page(page, spec)
                    sanity = verify_mutation_sanity(page, gt)
                    mutated_html = page.content()

                    # Build hash-keyed MockLLMAdapter entry for the live DOM snapshot
                    mock = MockLLMAdapter(behavior=MockBehavior.CORRECT)
                    cands = extract_dom_candidates(mutated_html, sanitizer)
                    if cands:
                        dom_s = [score_dom_similarity(fp, c) for c in cands]
                        emb_s = score_embedding_similarity(fp, cands, embedder)
                        comb = sorted(
                            [
                                (i, round(0.65 * dom_s[i] + 0.35 * emb_s[i], 4))
                                for i in range(len(cands))
                            ],
                            key=lambda x: x[1],
                            reverse=True,
                        )
                        top_idx, top_score = comb[0]
                        top_idxs = [i for i, _ in comb[:3]]
                        lines = [
                            sanitizer.wrap_untrusted(
                                f"candidate_{idx}",
                                (
                                    f"index={idx} locator={cands[idx].synthesized_locator} "
                                    f"tag={cands[idx].tag} role={cands[idx].role} "
                                    f"name={cands[idx].accessible_name} "
                                    f"attrs={cands[idx].attributes}"
                                ),
                                max_chars=500,
                            )
                            for idx in top_idxs
                        ]
                        sys_p, user_p = template.render(
                            original_locator=orig_loc,
                            fingerprint_summary=_fingerprint_to_text(fp),
                            candidates_block="\n".join(lines),
                        )
                        mock.register_fixture(
                            MockFixtureEntry(
                                key=compute_prompt_hash(template.version, user_p, sys_p),
                                prompt_version=template.version,
                                response={
                                    "selected_index": top_idx,
                                    "confidence": round(min(0.96, max(0.75, top_score + 0.08)), 4),
                                    "rationale": f"Live SauceDemo top candidate index={top_idx}.",
                                },
                            )
                        )

                    agent = LocatorHealingAgent(
                        embedder=embedder,
                        llm=mock,
                        knowledge_store=store,
                        validation_gate=gate,
                        sanitizer=sanitizer,
                        prompts_dir=prompts_dir,
                        ranking_mode=RankingMode.FULL_PIPELINE,
                        confidence_threshold=confidence_threshold,
                    )
                    act: Literal["click", "fill", "select_option", "none"] = (
                        "fill"
                        if extra["action"] == "fill"
                        else ("select_option" if extra["action"] == "select_option" else "click")
                    )
                    decision = agent.heal(
                        HealRequest(
                            test_id=case_id,
                            page_name=page_name,
                            original_locator=orig_loc,
                            current_dom=mutated_html,
                            fingerprint=fp,
                            action_spec=ActionSpec(
                                action=act,
                                value=extra.get("val"),
                                post_action_selector=extra.get("post_sel"),
                                post_action_expected_text=extra.get("post_text"),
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
                    if not abstained and decision.new_locator is not None:
                        verify_page.set_content(mutated_html, wait_until="domcontentloaded")
                        gt_attr = verify_page.locator(decision.new_locator).first.get_attribute(
                            "data-healtriage-gt"
                        )
                        if gt_attr == case_id and decision.validation_gate.passed:
                            healed = True
                            heal_then_action_ok += 1
                        else:
                            false_heal = True

                    outcomes.append(
                        HealingCaseOutcome(
                            case_id=case_id,
                            mutation_type=mtype,
                            page_name=page_name,
                            split="held_out",
                            sanity_valid=sanity.valid,
                            healed=healed,
                            false_heal=false_heal,
                            abstained=abstained,
                            confidence=decision.confidence,
                            proposed_locator=decision.new_locator,
                            failed_gates=[
                                c.name
                                for c in decision.validation_gate.checks
                                if not c.passed and c.detail != "Abstained before gate"
                            ],
                            latency_ms=decision.explainability.latency_ms,
                            cost_usd=decision.explainability.cost_usd,
                            notes=sanity.detail,
                        )
                    )
                finally:
                    context.close()
        finally:
            verify_context.close()
            browser.close()

    agg = compute_healing_metrics(outcomes)
    by_mut, by_page, decoy_slice = compute_healing_slices(outcomes)
    heal_ece, heal_bins = compute_healing_ece(outcomes)
    total_cnt = len(outcomes)
    healed_cnt = sum(1 for o in outcomes if o.healed)
    false_cnt = sum(1 for o in outcomes if o.false_heal)
    return BaselineSummary(
        run_id=f"live_subset-{uuid.uuid4().hex[:8]}",
        baseline_name="rules_llm_live_subset",
        provider="mock",
        total_cases=int(agg["total_cases"]),
        valid_sanity_cases=int(agg["valid_sanity_cases"]),
        heal_success_rate=float(agg["heal_success_rate"]),
        heal_ci_95=wilson_ci(healed_cnt, total_cnt),
        false_heal_rate=float(agg["false_heal_rate"]),
        false_heal_ci_95=wilson_ci(false_cnt, total_cnt),
        abstention_rate=float(agg["abstention_rate"]),
        heal_then_action_rate=round(heal_then_action_ok / max(1, len(outcomes)), 4),
        heal_heldout_success_rate=float(agg["heal_success_rate"]),
        heal_heldout_false_heal_rate=float(agg["false_heal_rate"]),
        heal_ece=heal_ece,
        heal_calibration_bins=heal_bins,
        slice_by_mutation=by_mut,
        slice_by_page=by_page,
        decoy_slice=decoy_slice,
        execution_mode="live_saucedemo",
        avg_latency_ms=float(agg["avg_latency_ms"]),
        avg_cost_usd=float(agg["avg_cost_usd"]),
        threshold_sweep=compute_threshold_sweep(outcomes),
        outcomes=outcomes,
    )


def run_paired_live_and_replay_healing(
    *,
    pages_dir: Path,
    prompts_dir: Path,
    confidence_threshold: float = 0.85,
) -> tuple[BaselineSummary, BaselineSummary]:
    """Run all 42 paired cases on live SauceDemo AND offline HTML replay side-by-side."""
    from benchmarks.datasets.healing_paired_cases import get_paired_healing_cases

    paired_cases = get_paired_healing_cases()
    offline_cases = [c.to_offline_case() for c in paired_cases]

    # 1. Offline replay side
    offline_mock = _build_heal_mock_adapter(
        offline_cases, pages_dir, prompts_dir, behavior=MockBehavior.CORRECT
    )
    replay_summary = run_healing_baseline(
        offline_cases,
        pages_dir=pages_dir,
        prompts_dir=prompts_dir,
        baseline_name="paired_replay",
        provider="mock",
        ranking_mode=RankingMode.FULL_PIPELINE,
        llm=offline_mock,
        confidence_threshold=confidence_threshold,
    )

    # 2. Live SauceDemo side (untuned agent, identical ranking/validation logic)
    sanitizer = DOMSanitizer()
    embedder = HashEmbedder()
    gate = LocatorValidationGate(action_timeout_ms=3500.0)
    template = load_prompt(prompts_dir, "heal_v1")
    live_outcomes: list[HealingCaseOutcome] = []
    heal_then_action_ok = 0

    with (
        tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir,
        sync_playwright() as pw,
    ):
        tmp_path = Path(tmp_dir)
        store = KnowledgeStore(
            db_path=tmp_path / "paired_live.db",
            index_path=tmp_path / "paired_live.faiss",
            embedder=embedder,
        )
        browser = pw.chromium.launch(headless=True)
        verify_context = browser.new_context()
        verify_page = verify_context.new_page()
        try:
            for pc in paired_cases:
                context = browser.new_context(viewport={"width": 1280, "height": 800})
                page = context.new_page()
                try:
                    page.goto("https://www.saucedemo.com/", wait_until="domcontentloaded")
                    if pc.page_name != "login":
                        page.get_by_placeholder("Username").fill("standard_user")
                        page.get_by_placeholder("Password").fill("secret_sauce")
                        page.get_by_role("button", name="Login").click()
                        page.locator(".inventory_list").wait_for(state="visible", timeout=10_000)
                    if pc.page_name in {"cart", "checkout_step_one"}:
                        page.locator("#add-to-cart-sauce-labs-backpack").click()
                        page.locator("a.shopping_cart_link").click()
                        page.locator("#checkout").wait_for(state="visible", timeout=10_000)
                    if pc.page_name == "checkout_step_one":
                        page.locator("#checkout").click()
                        page.locator("#first-name").wait_for(state="visible", timeout=10_000)

                    base_html = page.content()
                    offline_equiv = pc.to_offline_case()
                    fp = _extract_lkg_fingerprint(base_html, offline_equiv, sanitizer)
                    spec = MutationSpec(
                        mutation_id=pc.case_id,
                        mutation_type=pc.mutation_type,
                        target_selector=pc.target_selector,
                        original_locator=pc.original_locator,
                        seed=pc.seed,
                        target_attribute=pc.target_attribute,
                        replacement_text=pc.replacement_text,
                        replacement_tag=pc.replacement_tag,
                    )
                    gt = mutate_live_page(page, spec)
                    sanity = verify_mutation_sanity(page, gt)
                    mutated_html = page.content()

                    mock = MockLLMAdapter(behavior=MockBehavior.CORRECT)
                    cands = extract_dom_candidates(mutated_html, sanitizer)
                    if cands:
                        dom_s = [score_dom_similarity(fp, c) for c in cands]
                        emb_s = score_embedding_similarity(fp, cands, embedder)
                        comb = sorted(
                            [
                                (i, round(0.65 * dom_s[i] + 0.35 * emb_s[i], 4))
                                for i in range(len(cands))
                            ],
                            key=lambda x: x[1],
                            reverse=True,
                        )
                        top_idx, top_score = comb[0]
                        top_idxs = [i for i, _ in comb[:3]]
                        lines = [
                            sanitizer.wrap_untrusted(
                                f"candidate_{idx}",
                                (
                                    f"index={idx} locator={cands[idx].synthesized_locator} "
                                    f"tag={cands[idx].tag} role={cands[idx].role} "
                                    f"name={cands[idx].accessible_name} "
                                    f"attrs={cands[idx].attributes}"
                                ),
                                max_chars=500,
                            )
                            for idx in top_idxs
                        ]
                        sys_p, user_p = template.render(
                            original_locator=pc.original_locator,
                            fingerprint_summary=_fingerprint_to_text(fp),
                            candidates_block="\n".join(lines),
                        )
                        mock.register_fixture(
                            MockFixtureEntry(
                                key=compute_prompt_hash(template.version, user_p, sys_p),
                                prompt_version=template.version,
                                response={
                                    "selected_index": top_idx,
                                    "confidence": round(min(0.96, max(0.75, top_score + 0.08)), 4),
                                    "rationale": f"Paired live top candidate index={top_idx}.",
                                },
                            )
                        )

                    agent = LocatorHealingAgent(
                        embedder=embedder,
                        llm=mock,
                        knowledge_store=store,
                        validation_gate=gate,
                        sanitizer=sanitizer,
                        prompts_dir=prompts_dir,
                        ranking_mode=RankingMode.FULL_PIPELINE,
                        confidence_threshold=confidence_threshold,
                    )
                    act: Literal["click", "fill", "select_option", "none"] = (
                        "fill"
                        if pc.intended_action == "fill"
                        else ("select_option" if pc.intended_action == "select_option" else "click")
                    )
                    decision = agent.heal(
                        HealRequest(
                            test_id=pc.case_id,
                            page_name=pc.page_name,
                            original_locator=pc.original_locator,
                            current_dom=mutated_html,
                            fingerprint=fp,
                            action_spec=ActionSpec(
                                action=act,
                                value=pc.action_value,
                                post_action_selector=pc.live_post_action_selector,
                                post_action_expected_text=pc.live_post_action_expected_text,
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
                    if not abstained and decision.new_locator is not None:
                        verify_page.set_content(mutated_html, wait_until="domcontentloaded")
                        gt_attr = verify_page.locator(decision.new_locator).first.get_attribute(
                            "data-healtriage-gt"
                        )
                        if gt_attr == pc.case_id and decision.validation_gate.passed:
                            healed = True
                            heal_then_action_ok += 1
                        else:
                            false_heal = True

                    live_outcomes.append(
                        HealingCaseOutcome(
                            case_id=pc.case_id,
                            mutation_type=pc.mutation_type,
                            page_name=pc.page_name,
                            split="held_out",
                            sanity_valid=sanity.valid,
                            healed=healed,
                            false_heal=false_heal,
                            abstained=abstained,
                            confidence=decision.confidence,
                            proposed_locator=decision.new_locator,
                            failed_gates=[
                                c.name
                                for c in decision.validation_gate.checks
                                if not c.passed and c.detail != "Abstained before gate"
                            ],
                            latency_ms=decision.explainability.latency_ms,
                            cost_usd=decision.explainability.cost_usd,
                            notes=decision.rationale[:180],
                        )
                    )
                finally:
                    context.close()
        finally:
            verify_context.close()
            browser.close()

    live_agg = compute_healing_metrics(live_outcomes)
    by_mut, by_page, decoy_slice = compute_healing_slices(live_outcomes)
    heal_ece, heal_bins = compute_healing_ece(live_outcomes)
    n_live = len(live_outcomes)
    n_live_healed = sum(1 for o in live_outcomes if o.healed)
    n_live_false = sum(1 for o in live_outcomes if o.false_heal)
    live_summary = BaselineSummary(
        run_id=f"paired_live-{uuid.uuid4().hex[:8]}",
        baseline_name="paired_live",
        provider="mock",
        total_cases=int(live_agg["total_cases"]),
        valid_sanity_cases=int(live_agg["valid_sanity_cases"]),
        heal_success_rate=float(live_agg["heal_success_rate"]),
        heal_ci_95=wilson_ci(n_live_healed, n_live),
        false_heal_rate=float(live_agg["false_heal_rate"]),
        false_heal_ci_95=wilson_ci(n_live_false, n_live),
        abstention_rate=float(live_agg["abstention_rate"]),
        heal_then_action_rate=round(heal_then_action_ok / max(1, n_live), 4),
        heal_heldout_success_rate=float(live_agg["heal_success_rate"]),
        heal_heldout_false_heal_rate=float(live_agg["false_heal_rate"]),
        heal_ece=heal_ece,
        heal_calibration_bins=heal_bins,
        slice_by_mutation=by_mut,
        slice_by_page=by_page,
        decoy_slice=decoy_slice,
        execution_mode="live_saucedemo",
        avg_latency_ms=float(live_agg["avg_latency_ms"]),
        avg_cost_usd=float(live_agg["avg_cost_usd"]),
        threshold_sweep=compute_threshold_sweep(live_outcomes),
        outcomes=live_outcomes,
    )
    return live_summary, replay_summary


def run_hard_decoy_healing_slice(
    *,
    pages_dir: Path,
    prompts_dir: Path,
    confidence_threshold: float = 0.85,
) -> dict[str, BaselineSummary]:
    """Evaluate hard-decoy subsets separately: original_7, replacement_10, combined_17."""
    from benchmarks.datasets.healing_hard_decoy_cases import (
        get_hard_decoy_healing_cases,
        get_original_valid_hard_decoy_cases,
        get_replacement_hard_decoy_cases,
    )

    slices = {
        "hard_decoy_original_7": get_original_valid_hard_decoy_cases(),
        "hard_decoy_replacement_10": get_replacement_hard_decoy_cases(),
        "hard_decoy_combined_17": get_hard_decoy_healing_cases(),
    }
    summaries: dict[str, BaselineSummary] = {}
    for name, cases in slices.items():
        mock = _build_heal_mock_adapter(
            cases, pages_dir, prompts_dir, behavior=MockBehavior.CORRECT
        )
        summaries[name] = run_healing_baseline(
            cases,
            pages_dir=pages_dir,
            prompts_dir=prompts_dir,
            baseline_name=name,
            provider="mock",
            ranking_mode=RankingMode.FULL_PIPELINE,
            llm=mock,
            confidence_threshold=confidence_threshold,
        )
    return summaries
