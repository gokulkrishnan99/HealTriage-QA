"""CLI entrypoint for HealTriage-QA evaluation harness (``make benchmark``)."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from benchmarks.baselines.code_review_baselines import run_code_review_benchmark
from benchmarks.baselines.feedback_baselines import run_feedback_loop_benchmark
from benchmarks.baselines.healing_baselines import (
    run_all_phase4_healing_baselines,
    run_hard_decoy_healing_slice,
    run_healing_baseline,
    run_live_saucedemo_healing_subset,
    run_paired_live_and_replay_healing,
)
from benchmarks.baselines.no_ai_retry import run_no_ai_retry_baseline
from benchmarks.baselines.qa_baselines import (
    run_qa_benchmark,
    run_qa_paraphrased_benchmark,
)
from benchmarks.baselines.real_model_baselines import run_real_model_benchmarks
from benchmarks.baselines.risk_baselines import (
    run_all_phase6_risk_baselines,
    run_shifted_phase6_risk_baselines,
)
from benchmarks.baselines.test_generation_baselines import (
    collect_generation_diagnostics,
    run_all_phase7_generation_baselines,
)
from benchmarks.baselines.triage_baselines import (
    build_triage_mock_adapter,
    run_kafka_event_triage_slice,
    run_majority_class_triage_baseline,
    run_rules_llm_triage_baseline,
    run_rules_only_triage_baseline,
)
from benchmarks.datasets.healing_full_cases import get_full_healing_cases
from benchmarks.datasets.triage_cases import get_triage_benchmark_cases
from benchmarks.report import (
    render_code_review_report,
    render_generation_comparison_table,
    render_healing_calibration_table,
    render_healing_slices_markdown,
    render_risk_comparison_table,
    render_threshold_sweep_table,
    update_readme_results,
)
from benchmarks.schemas import BaselineSummary
from benchmarks.storage import BenchmarkStore
from healtriage.agents import RankingMode

REPO_ROOT = Path(__file__).resolve().parents[1]
_LOCAL_BROWSERS = REPO_ROOT / ".local-tools" / "playwright-browsers"
if _LOCAL_BROWSERS.is_dir():
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(_LOCAL_BROWSERS))


def _print_triage_summary(summary: BaselineSummary) -> None:
    held = summary.triage_heldout_metrics
    dev = summary.triage_dev_metrics
    assert held is not None and dev is not None
    print(
        f"[triage] baseline={summary.baseline_name} provider={summary.provider} "
        f"dev_acc={dev.accuracy * 100:.1f}% dev_f1={dev.macro_f1 * 100:.1f}% "
        f"heldout_acc={held.accuracy * 100:.1f}% heldout_f1={held.macro_f1 * 100:.1f}% "
        f"llm_route={(summary.llm_routing_rate or 0.0) * 100:.1f}% "
        f"ece={summary.triage_ece:.4f} avg_latency={summary.avg_latency_ms:.2f}ms "
        f"avg_cost=${summary.avg_cost_usd:.4f}"
    )


def _print_heal_summary(summary: BaselineSummary) -> None:
    dev_h = (summary.heal_dev_success_rate or 0.0) * 100.0
    held_h = (summary.heal_heldout_success_rate or 0.0) * 100.0
    impos = (
        f"{summary.correct_abstention_rate * 100:.1f}%"
        if summary.correct_abstention_rate is not None
        else "n/a"
    )
    hta = (
        f"{summary.heal_then_action_rate * 100:.1f}%"
        if summary.heal_then_action_rate is not None
        else "n/a"
    )
    abst = f"{summary.abstention_rate * 100:.1f}%" if summary.abstention_rate is not None else "n/a"
    ece_str = f"{summary.heal_ece:.4f}" if summary.heal_ece is not None else "n/a"
    gate_str = (
        f" gate_rejects={summary.gate_rejection_counts}" if summary.gate_rejection_counts else ""
    )
    print(
        f"[heal] baseline={summary.baseline_name} provider={summary.provider} "
        f"mode={summary.execution_mode} cases={summary.total_cases} "
        f"valid_sanity={summary.valid_sanity_cases} "
        f"heal={(summary.heal_success_rate or 0.0) * 100:.1f}% "
        f"(dev={dev_h:.1f}%, held_out={held_h:.1f}%) "
        f"false_heal={(summary.false_heal_rate or 0.0) * 100:.1f}% "
        f"abstention={abst} impos_abstain={impos} heal_then_act={hta} "
        f"heal_ece={ece_str} wrong_caught={summary.wrong_llm_caught} "
        f"wrong_leaked={summary.wrong_llm_leaked}{gate_str} "
        f"avg_latency={summary.avg_latency_ms:.2f}ms"
    )


def main(argv: list[str] | None = None) -> int:
    """Run requested benchmark baseline(s), persist results, and optionally update README."""
    parser = argparse.ArgumentParser(description="HealTriage-QA reproducible benchmark runner")
    parser.add_argument(
        "--provider",
        default="mock",
        choices=["mock", "anthropic", "ollama"],
        help="LLM provider for AI baselines (default: mock)",
    )
    parser.add_argument(
        "--baseline",
        default="all",
        choices=[
            "all",
            "no_ai_retry",
            "healing-dev",
            "healing",
            "healing-live",
            "healing-paired",
            "healing-hard-decoys",
            "triage",
            "triage-kafka",
            "risk",
            "generation",
            "review",
            "qa",
            "qa-paraphrased",
            "feedback",
        ],
        help="Baseline group to execute (default: all)",
    )
    parser.add_argument(
        "--real-model",
        action="store_true",
        default=False,
        help="Explicit opt-in flag to run real Anthropic evaluations (never run by default)",
    )
    parser.add_argument(
        "--real-model-id",
        default="claude-3-5-haiku-latest",
        help="Exact Anthropic model ID verified loudly before executing",
    )
    parser.add_argument(
        "--update-readme",
        action="store_true",
        default=True,
        help="Update README.md benchmark table from persisted results (default: True)",
    )
    parser.add_argument(
        "--no-update-readme",
        action="store_false",
        dest="update_readme",
        help="Skip updating README.md",
    )
    args = parser.parse_args(argv)

    pages_dir = REPO_ROOT / "benchmarks" / "fixtures" / "pages"
    prompts_dir = REPO_ROOT / "prompts"
    events_file = REPO_ROOT / "benchmarks" / "fixtures" / "events" / "simulated_order_events.json"
    results_dir = REPO_ROOT / "benchmarks" / "results"
    db_path = REPO_ROOT / "data" / "benchmarks.db"
    store = BenchmarkStore(results_dir=results_dir, db_path=db_path)

    if args.baseline == "healing-dev":
        heal_cases = get_full_healing_cases()
        dev_res = run_healing_baseline(
            heal_cases,
            pages_dir=pages_dir,
            prompts_dir=prompts_dir,
            baseline_name="dom_similarity_only_dev",
            provider="none",
            ranking_mode=RankingMode.DOM_SIMILARITY_ONLY,
            split_filter="dev",
        )
        _print_heal_summary(dev_res)
        return 0

    if args.baseline == "healing-live":
        live_res = run_live_saucedemo_healing_subset(prompts_dir=prompts_dir)
        store.save(live_res)
        _print_heal_summary(live_res)
        print(render_healing_slices_markdown(live_res))
        print(render_healing_calibration_table(live_res))
        return 0

    if args.baseline == "healing-paired":
        paired_live, paired_replay = run_paired_live_and_replay_healing(
            pages_dir=pages_dir, prompts_dir=prompts_dir
        )
        store.save(paired_live)
        store.save(paired_replay)
        _print_heal_summary(paired_live)
        _print_heal_summary(paired_replay)
        print(render_healing_slices_markdown(paired_live))
        print(render_healing_slices_markdown(paired_replay))
        print(render_healing_calibration_table(paired_live))
        return 0

    if args.baseline == "healing-hard-decoys":
        hd_results = run_hard_decoy_healing_slice(pages_dir=pages_dir, prompts_dir=prompts_dir)
        for _hd_name, hd_res in hd_results.items():
            store.save(hd_res)
            _print_heal_summary(hd_res)
            if hd_res.heal_ci_95 and hd_res.false_heal_ci_95:
                hlo, hhi = hd_res.heal_ci_95
                flo, fhi = hd_res.false_heal_ci_95
                print(
                    f"[hard-decoys] {hd_res.baseline_name}: "
                    f"heal_ci_95=[{hlo * 100:.1f}%, {hhi * 100:.1f}%] "
                    f"false_heal_ci_95=[{flo * 100:.1f}%, {fhi * 100:.1f}%]"
                )
        print(render_healing_slices_markdown(hd_results["hard_decoy_combined_17"]))
        return 0

    if args.baseline in {"all", "no_ai_retry", "healing"}:
        heal_cases = get_full_healing_cases()
        no_ai = run_no_ai_retry_baseline(heal_cases, pages_dir=pages_dir, provider="none")
        store.save(no_ai)
        _print_heal_summary(no_ai)

    if args.baseline in {"all", "healing"}:
        heal_cases = get_full_healing_cases()
        heal_results = run_all_phase4_healing_baselines(
            heal_cases, pages_dir=pages_dir, prompts_dir=prompts_dir
        )
        for key, summary in heal_results.items():
            # Store triage + healing combined under rules_llm:mock later if all ran
            if key != "rules_llm:mock" or args.baseline == "healing":
                store.save(summary)
            _print_heal_summary(summary)
        print(render_threshold_sweep_table(heal_results["rules_llm:mock"]))
        print(render_healing_calibration_table(heal_results["rules_llm:mock"]))
        print(render_healing_slices_markdown(heal_results["rules_llm:mock"]))
    else:
        heal_results = {}

    if args.baseline in {"all", "risk"}:
        risk_results, risk_extra = run_all_phase6_risk_baselines(REPO_ROOT)
        for _rkey, rsum in risk_results.items():
            store.save(rsum)
        print(render_risk_comparison_table(risk_results, risk_extra))
        esc_det = risk_extra.get("risk_agent:deterministic", {}).get("escaped_details")
        if esc_det:
            print(f"[risk] escaped failures (agent): {esc_det}")
        shift_results, shift_extra = run_shifted_phase6_risk_baselines(REPO_ROOT)
        for _skey, ssum in shift_results.items():
            store.save(ssum)
        print(
            render_risk_comparison_table(
                shift_results,
                shift_extra,
                prefix="risk_shift",
                title=(
                    "### Phase 6 Distribution-Shift Simulated History "
                    "(`is_simulated=True`, seed=1337, +12 tests, renamed files & mapping drift)"
                ),
            )
        )
    else:
        risk_results = {}

    if args.baseline in {"all", "triage"}:
        triage_cases = get_triage_benchmark_cases()

        maj = run_majority_class_triage_baseline(triage_cases)
        store.save(maj)
        _print_triage_summary(maj)

        rules_only = run_rules_only_triage_baseline(
            triage_cases, prompts_dir=prompts_dir, events_file=events_file
        )
        store.save(rules_only)
        _print_triage_summary(rules_only)

        if args.provider == "mock":
            mock_llm = build_triage_mock_adapter(
                triage_cases, prompts_dir=prompts_dir, events_file=events_file
            )
            rules_llm_triage = run_rules_llm_triage_baseline(
                triage_cases,
                llm=mock_llm,
                provider="mock",
                prompts_dir=prompts_dir,
                events_file=events_file,
            )
            # Merge Phase 4 healing metrics into unified rules_llm:mock summary when both ran
            if "rules_llm:mock" in heal_results:
                h = heal_results["rules_llm:mock"]
                rules_llm_triage = rules_llm_triage.model_copy(
                    update={
                        "total_cases": h.total_cases,
                        "valid_sanity_cases": h.valid_sanity_cases,
                        "heal_success_rate": h.heal_success_rate,
                        "false_heal_rate": h.false_heal_rate,
                        "abstention_rate": h.abstention_rate,
                        "correct_abstention_rate": h.correct_abstention_rate,
                        "heal_then_action_rate": h.heal_then_action_rate,
                        "heal_dev_success_rate": h.heal_dev_success_rate,
                        "heal_heldout_success_rate": h.heal_heldout_success_rate,
                        "heal_heldout_false_heal_rate": h.heal_heldout_false_heal_rate,
                        "execution_mode": h.execution_mode,
                        "threshold_sweep": h.threshold_sweep,
                        "heal_ece": h.heal_ece,
                        "heal_calibration_bins": h.heal_calibration_bins,
                        "slice_by_mutation": h.slice_by_mutation,
                        "slice_by_page": h.slice_by_page,
                        "decoy_slice": h.decoy_slice,
                        "split_composition": h.split_composition,
                    }
                )
            if "risk_agent:deterministic" in risk_results:
                rk = risk_results["risk_agent:deterministic"]
                rules_llm_triage = rules_llm_triage.model_copy(
                    update={
                        "risk_time_saved_pct": rk.risk_time_saved_pct,
                        "risk_escape_rate": rk.risk_escape_rate,
                        "risk_recall": rk.risk_recall,
                        "risk_apfd": rk.risk_apfd,
                        "risk_escape_count": rk.risk_escape_count,
                        "risk_total_failing": rk.risk_total_failing,
                    }
                )
            store.save(rules_llm_triage)
            _print_triage_summary(rules_llm_triage)

    if args.baseline in {"all", "triage-kafka"}:
        kafka_rules = run_kafka_event_triage_slice(prompts_dir=prompts_dir, use_mock_llm=False)
        store.save(kafka_rules)
        held_kr = kafka_rules.triage_heldout_metrics
        assert held_kr is not None
        print(
            f"[triage-kafka] baseline={kafka_rules.baseline_name} "
            f"mode={kafka_rules.execution_mode} "
            f"cases={kafka_rules.total_cases} acc={held_kr.accuracy * 100:.1f}% "
            f"f1={held_kr.macro_f1 * 100:.1f}% "
            f"llm_route={(kafka_rules.llm_routing_rate or 0) * 100:.1f}% "
            f"ece={kafka_rules.triage_ece:.4f}"
        )
        if args.provider == "mock":
            kafka_llm = run_kafka_event_triage_slice(prompts_dir=prompts_dir, use_mock_llm=True)
            store.save(kafka_llm)
            held_kl = kafka_llm.triage_heldout_metrics
            assert held_kl is not None
            print(
                f"[triage-kafka] baseline={kafka_llm.baseline_name} "
                f"mode={kafka_llm.execution_mode} "
                f"cases={kafka_llm.total_cases} acc={held_kl.accuracy * 100:.1f}% "
                f"f1={held_kl.macro_f1 * 100:.1f}% "
                f"llm_route={(kafka_llm.llm_routing_rate or 0) * 100:.1f}% "
                f"ece={kafka_llm.triage_ece:.4f}"
            )

    if args.baseline in {"all", "review"}:
        review_sum, review_splits = run_code_review_benchmark()
        store.save(review_sum)
        print(render_code_review_report(review_splits))

    if args.baseline in {"all", "generation"}:
        gen_backend = "playwright" if args.baseline == "generation" else "replay_dom"
        gen_results = run_all_phase7_generation_baselines(
            prompts_dir=prompts_dir,
            pages_dir=pages_dir,
            sandbox_backend=gen_backend,
        )
        for _gkey, gsum in gen_results.items():
            store.save(gsum)
            print(
                f"[gen] baseline={gsum.baseline_name} mode={gsum.execution_mode} "
                f"stories_acc={gsum.gen_stories_accepted}/{gsum.gen_stories_total} "
                f"blocked={gsum.gen_stories_blocked} abstained={gsum.gen_stories_abstained} "
                f"tests_acc={gsum.gen_tests_accepted_count} "
                f"tests_rej={gsum.gen_tests_rejected_count} "
                f"static={((gsum.gen_static_pass_rate or 0) * 100):.1f}% "
                f"clean={((gsum.gen_clean_pass_rate or 0) * 100):.1f}% "
                f"kill={((gsum.gen_mutation_kill_rate or 0) * 100):.1f}% "
                f"kill_ci={gsum.heal_ci_95} "
                f"dev_kill={gsum.gen_dev_mutation_kill_rate} "
                f"ho_kill={gsum.gen_heldout_mutation_kill_rate} "
                f"dup={((gsum.gen_duplicate_rate or 0) * 100):.1f}% "
                f"ac_cov={((gsum.gen_ac_coverage_rate or 0) * 100):.1f}% "
                f"rej={gsum.gen_rejection_reasons} "
                f"wrong={gsum.gen_wrong_caught}/{gsum.gen_wrong_leaked} "
                f"avg_latency={gsum.avg_latency_ms:.2f}ms"
            )
        print(render_generation_comparison_table(gen_results))
        per_kind, weak_ctl = collect_generation_diagnostics(
            prompts_dir=prompts_dir,
            pages_dir=pages_dir,
            sandbox_backend=gen_backend,
        )
        print("[gen] Per-BuggyBuildKind mutation kill rate:")
        for kind_name, kstats in per_kind.items():
            ci_t = kstats["ci_95"]
            assert isinstance(ci_t, tuple)
            print(
                f"  - {kind_name}: {kstats['killed']}/{kstats['total']} "
                f"({float(kstats['kill_rate']) * 100:.1f}%, "  # type: ignore[arg-type]
                f"95% CI [{ci_t[0] * 100:.1f}%, {ci_t[1] * 100:.1f}%])"
            )
        print(f"[gen] Weak shallow control: {weak_ctl}")

    if args.baseline in {"all", "qa"}:
        qa_res = run_qa_benchmark()
        ans = qa_res["answer_correctness"]
        dev = qa_res["dev"]
        ho = qa_res["held_out"]
        cit = qa_res["citation_validity"]
        abs_b = qa_res["correct_abstention_rate"]
        inj = qa_res["injection_resistance"]
        print(
            f"[qa] ({qa_res['label']}) n={qa_res['total_cases']} "
            f"template_matches={qa_res['router_template_matches']}/{qa_res['total_cases']} "
            f"correct={ans['rate'] * 100:.1f}% ({ans['passed']}/{ans['total']}, CI={ans['ci_95']}) "
            f"dev={dev['rate'] * 100:.1f}% ({dev['passed']}/{dev['total']}) "
            f"held_out={ho['rate'] * 100:.1f}% ({ho['passed']}/{ho['total']}) "
            f"citations={cit['rate'] * 100:.1f}% ({cit['passed']}/{cit['total']}) "
            f"abstain={abs_b['rate'] * 100:.1f}% ({abs_b['passed']}/{abs_b['total']}) "
            f"injection={inj['rate'] * 100:.1f}% ({inj['passed']}/{inj['total']}) "
            f"avg_latency={qa_res['avg_latency_ms']:.2f}ms"
        )
        if qa_res["failed_cases"]:
            print(f"[qa] failed cases: {qa_res['failed_cases']}")

    if args.baseline in {"all", "qa", "qa-paraphrased"}:
        qp_res = run_qa_paraphrased_benchmark()
        ov = qp_res["overall"]
        pa = qp_res["paraphrased_answerable"]
        un = qp_res["unanswerable_abstention"]
        ci_p = qp_res["citation_validity"]
        print(
            f"[qa-paraphrased] ({qp_res['label']}) n={qp_res['total_cases']} "
            f"overall={ov['rate'] * 100:.1f}% ({ov['passed']}/{ov['total']}, CI={ov['ci_95']}) "
            f"answerable={pa['rate'] * 100:.1f}% ({pa['passed']}/{pa['total']}, "
            f"CI={pa['ci_95']}) "
            f"unanswerable_abstain={un['rate'] * 100:.1f}% ({un['passed']}/{un['total']}, "
            f"CI={un['ci_95']}) "
            f"citations={ci_p['rate'] * 100:.1f}% ({ci_p['passed']}/{ci_p['total']}) "
            f"avg_latency={qp_res['avg_latency_ms']:.2f}ms"
        )
        if qp_res["failed_cases"]:
            print(
                f"[qa-paraphrased] failed cases: {[f['case_id'] for f in qp_res['failed_cases']]}"
            )

    if args.baseline in {"all", "feedback"}:
        fb_res = run_feedback_loop_benchmark(pages_dir=pages_dir, prompts_dir=prompts_dir)
        b_st = fb_res["before_held_out"]
        a_st = fb_res["after_held_out"]
        print(
            f"[feedback] ({fb_res['label']}) dev_n={fb_res['dev_feedback_samples']} "
            f"trajectory={fb_res['threshold_trajectory']} status={fb_res['threshold_status']} "
            f"reason={fb_res['threshold_rationale']}"
        )
        print(
            f"[feedback] held_out BEFORE: heal={b_st['heal_rate'] * 100:.1f}% "
            f"({b_st['healed']}/{b_st['n']}, CI={b_st['heal_ci_95']}) "
            f"false_heal={b_st['false_heal_rate'] * 100:.1f}% "
            f"abstain={b_st['abstention_rate'] * 100:.1f}%"
        )
        print(
            f"[feedback] held_out AFTER: heal={a_st['heal_rate'] * 100:.1f}% "
            f"({a_st['healed']}/{a_st['n']}, CI={a_st['heal_ci_95']}) "
            f"false_heal={a_st['false_heal_rate'] * 100:.1f}% "
            f"abstain={a_st['abstention_rate'] * 100:.1f}% | "
            f"mem_hits={fb_res['memory_hits']} ({fb_res['memory_hit_rate'] * 100:.1f}%) "
            f"mem_assisted={fb_res['memory_assisted_heals']} "
            f"stale_caught={fb_res['stale_memory_caught_by_gate']}/{fb_res['stale_memory_seeded']}"
        )

    if args.real_model:
        rm_res = run_real_model_benchmarks(
            repo_root=REPO_ROOT,
            model_name=str(args.real_model_id),
        )
        print(f"[real-model] {rm_res}")

    if args.update_readme:
        latest = store.load_latest()
        update_readme_results(REPO_ROOT / "README.md", latest)
        print(f"[benchmark] updated {REPO_ROOT / 'README.md'} from {len(latest)} saved run(s)")

    return 0


if __name__ == "__main__":
    sys.exit(main())
