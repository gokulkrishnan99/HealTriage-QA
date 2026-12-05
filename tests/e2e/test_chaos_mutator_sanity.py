"""Mutation sanity tests proving all 7 Chaos DOM mutations break original locators."""

from __future__ import annotations

from pathlib import Path

import pytest
from benchmarks.datasets.healing_seed_cases import get_seed_healing_cases
from playwright.sync_api import Page

from healtriage.engine.chaos_mutator import (
    ChaosDOMMutator,
    MutationSpec,
    verify_mutation_sanity,
)

PAGES_DIR = Path(__file__).resolve().parents[2] / "benchmarks" / "fixtures" / "pages"


@pytest.mark.benchmark
@pytest.mark.parametrize(
    "case",
    get_seed_healing_cases(),
    ids=lambda c: c.case_id,
)
def test_chaos_mutator_sanity_check(page: Page, case) -> None:  # type: ignore[no-untyped-def]
    """Each seeded mutation must break the original locator while keeping the target node."""
    fixture_file = PAGES_DIR / case.page_fixture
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
    url = f"https://benchmark.local/{case.page_fixture}"
    truths = ChaosDOMMutator([spec]).install(page, html_sources={url: fixture_file})

    page.goto(url, wait_until="domcontentloaded")
    sanity = verify_mutation_sanity(page, truths[0])

    assert sanity.original_locator_failed is True, sanity.detail
    assert sanity.expected_element_exists is True, sanity.detail
    assert sanity.valid is True, sanity.detail
