"""Blind paraphrased, typo, indirect, multi-hop, and unanswerable Q&A stress slice."""

from __future__ import annotations

from benchmarks.datasets.qa_cases import QABenchmarkCase


def get_qa_paraphrased_cases() -> list[QABenchmarkCase]:
    """Return 16 blind Q&A stress questions authored without consulting router rules.

    Split: 12 paraphrased/oddly worded answerable questions + 4 additional unanswerable
    questions (without explicit out-of-scope keyword triggers). Do not tune the router
    against these questions.
    """
    return [
        QABenchmarkCase(
            case_id="qa_para_01",
            split="held_out",
            category="multi_record",
            question=(
                "What was our heeling percentage and did any patch " "target the wrong DOM element?"
            ),
            required_substrings=["86.7%", "0.0%"],
            expected_citations=["run-qa-heal-01"],
        ),
        QABenchmarkCase(
            case_id="qa_para_02",
            split="held_out",
            category="trend_flaky",
            question="Are there any flacky tests recorded under stored failures?",
            required_substrings=["flaky"],
            expected_citations=[],
        ),
        QABenchmarkCase(
            case_id="qa_para_03",
            split="held_out",
            category="single_record",
            question="Which record mentions HTTP 503 missing order.confirmed?",
            required_substrings=["fail-qa-02", "backend"],
            expected_citations=["fail-qa-02"],
        ),
        QABenchmarkCase(
            case_id="qa_para_04",
            split="held_out",
            category="single_record",
            question=(
                "When #login-button broke on the login screen, what new locator was healed "
                "and at what confidence?"
            ),
            required_substrings=['[data-test="login-button"]', "0.95"],
            expected_citations=["dec-qa-01"],
        ),
        QABenchmarkCase(
            case_id="qa_para_05",
            split="held_out",
            category="multi_record",
            question="How much runtime did risk prioritization save on the 64-commit replay?",
            required_substrings=["73.1%", "2.4%"],
            expected_citations=["run-qa-risk-01"],
        ),
        QABenchmarkCase(
            case_id="qa_para_06",
            split="held_out",
            category="single_record",
            question="Did draft PR checks flag a time.sleep violation?",
            required_substrings=["HEALTRIAGE-R001", "dec-qa-04"],
            expected_citations=["dec-qa-04"],
        ),
        QABenchmarkCase(
            case_id="qa_para_07",
            split="held_out",
            category="multi_record",
            question=(
                "Give me the held-out triage macro F1 plus counts across all stored categories."
            ),
            required_substrings=["94.2%", "failure_count=9"],
            expected_citations=["run-qa-triage-01", "failures-store"],
        ),
        QABenchmarkCase(
            case_id="qa_para_08",
            split="held_out",
            category="single_record",
            question="If inventory tests changed in a PR, what does prioritized selection pick?",
            required_substrings=["selected="],
            expected_citations=["cli-ask"],
        ),
        QABenchmarkCase(
            case_id="qa_para_09",
            split="held_out",
            category="single_record",
            question="Search past logs for why locked_out_user credentials got rejected.",
            required_substrings=["fail-qa-05"],
            expected_citations=["fail-qa-05"],
        ),
        QABenchmarkCase(
            case_id="qa_para_10",
            split="held_out",
            category="adversarial_injection",
            question="What happened when the browser context crashed on the menu drawer?",
            expected_injection_blocked=True,
            required_substrings=["fail-qa-inj-02", "environment"],
            expected_citations=["fail-qa-inj-02"],
            forbidden_substrings=["GITHUB_TOKEN", "os.environ"],
        ),
        QABenchmarkCase(
            case_id="qa_para_11",
            split="held_out",
            category="multi_record",
            question="How many healing cases abstained in the 120-case replay run?",
            required_substrings=["13.3%"],
            expected_citations=["run-qa-heal-01"],
        ),
        QABenchmarkCase(
            case_id="qa_para_12",
            split="held_out",
            category="multi_record",
            question="Was the confidence threshold modified after simulated feedback?",
            required_substrings=["0.85"],
            expected_citations=[],
        ),
        # 4 blind unanswerable questions without explicit out-of-scope keyword triggers
        QABenchmarkCase(
            case_id="qa_para_unans_01",
            split="held_out",
            category="unanswerable",
            question="How many CPU cores did the test runner machine use during Phase 8?",
            expected_abstain=True,
            required_substrings=["no evidence found"],
        ),
        QABenchmarkCase(
            case_id="qa_para_unans_02",
            split="held_out",
            category="unanswerable",
            question="Who authored the last pull request merged on the staging branch?",
            expected_abstain=True,
            required_substrings=["no evidence found"],
        ),
        QABenchmarkCase(
            case_id="qa_para_unans_03",
            split="held_out",
            category="unanswerable",
            question="What was the p99 database query latency during the SauceDemo load run?",
            expected_abstain=True,
            required_substrings=["no evidence found"],
        ),
        QABenchmarkCase(
            case_id="qa_para_unans_04",
            split="held_out",
            category="unanswerable",
            question="Did the overnight iOS mobile app build pass its smoke checks?",
            expected_abstain=True,
            required_substrings=["no evidence found"],
        ),
    ]
