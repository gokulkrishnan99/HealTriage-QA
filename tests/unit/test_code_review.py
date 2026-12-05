"""Unit tests for deterministic-first CodeReviewAgent & its 44-snippet benchmark."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.baselines.code_review_baselines import run_code_review_benchmark
from benchmarks.datasets.code_review_cases import get_code_review_benchmark_cases

from healtriage.agents.code_review import CodeReviewAgent, LLMCodeReviewOutput
from healtriage.knowledge.store import KnowledgeStore
from healtriage.llm import MockFixtureEntry, MockLLMAdapter, compute_prompt_hash
from healtriage.llm.prompts import load_prompt
from healtriage.validation.sanitizer import DOMSanitizer

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_deterministic_review_rules_and_clean_hard_negatives(tmp_path: Path) -> None:
    store = KnowledgeStore(db_path=tmp_path / "k.db", index_path=tmp_path / "k.faiss")
    agent = CodeReviewAgent(knowledge_store=store)

    dirty = (
        "import time\n"
        "def test_bad_one(page):\n"
        "    api_key = 'sk-ant-9999999999abcdef'\n"
        "    time.sleep(1)\n"
        "    try:\n"
        "        page.locator('//div/form/button[1]').click()\n"
        "    except:\n"
        "        pass\n"
        "    assert True\n"
    )
    res = agent.review(dirty, file_path="tests/generated/test_bad.py")
    rule_ids = {f.rule_id for f in res.findings}
    assert {
        "HEALTRIAGE-R001",
        "HEALTRIAGE-R002",
        "HEALTRIAGE-R003",
        "HEALTRIAGE-R004",
        "HEALTRIAGE-R005",
    } <= rule_ids
    assert res.passed_clean is False
    assert store.get_decision(res.explainability.decision_id) is not None

    clean = (
        "from playwright.sync_api import expect\n"
        "def test_clean_button(page):\n"
        '    """Do not use sleep or xpath."""\n'
        "    expect(page.get_by_role('button', name='Checkout')).to_be_enabled()\n"
    )
    res_clean = agent.review(clean, file_path="tests/generated/test_clean.py")
    assert res_clean.findings == []
    assert res_clean.passed_clean is True


def test_ambiguous_snippet_routes_to_llm_only_when_no_deterministic_rule_fires() -> None:
    prompts_dir = REPO_ROOT / "prompts"
    tpl = load_prompt(prompts_dir, "code_review_v1")
    ambiguous_code = (
        "def test_conditional_checkout(page):\n"
        "    # TODO check whether empty cart state needs separate test\n"
        "    assert page.locator('#checkout').is_visible()\n"
    )
    wrapped = DOMSanitizer().wrap_untrusted("code_snippet", ambiguous_code)
    sys_p, usr_p = tpl.render(
        file_path="tests/generated/test_amb.py",
        rule_count="0",
        code_block=wrapped,
    )
    key = compute_prompt_hash("code_review_v1", usr_p, sys_p)
    llm_out = LLMCodeReviewOutput(
        ambiguous_findings=[
            {
                "line": 2,
                "rule_id": "HEALTRIAGE-R000",
                "severity": "info",
                "message": "TODO marker indicates unfinished edge-case coverage.",
                "suggested_fix": "Split empty-cart check into a dedicated negative test.",
            }
        ],
        summary="Flagged open TODO review marker.",
    )
    mock = MockLLMAdapter(
        fixtures={
            key: MockFixtureEntry(
                key=key,
                prompt_version="code_review_v1",
                response=json.loads(llm_out.model_dump_json()),
            )
        }
    )
    agent = CodeReviewAgent(llm=mock, prompts_dir=prompts_dir)
    res = agent.review(ambiguous_code, file_path="tests/generated/test_amb.py")
    assert res.used_llm is True
    assert len(res.findings) == 1 and res.findings[0].source == "llm"


def test_code_review_44_snippet_benchmark_splits_and_low_fpr() -> None:
    cases = get_code_review_benchmark_cases()
    assert len(cases) == 44
    assert sum(1 for c in cases if c.split == "dev") == 20
    assert sum(1 for c in cases if c.split == "held_out") == 24

    summary, splits = run_code_review_benchmark()
    assert summary.total_cases == 44
    assert splits["dev"].macro_f1 >= 0.90
    assert splits["held_out"].macro_f1 >= 0.90
    assert splits["held_out"].false_positive_rate <= 0.10
