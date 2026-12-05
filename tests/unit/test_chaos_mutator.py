"""Unit tests for ChaosDOMMutator (all 7 mutations) and PageReplayManager."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from healtriage.engine.chaos_mutator import (
    ChaosDOMMutator,
    MutationSpec,
    verify_mutation_sanity,
)
from healtriage.engine.replay import PageReplayManager
from healtriage.models import MutationType

SAMPLE_HTML = """<!DOCTYPE html>
<html>
<body>
  <form id="login-form">
    <input class="form_input" data-test="username" id="user-name" placeholder="Username" />
    <input type="submit" class="submit-button btn_action" id="login-button" value="Login" />
    <button type="button" class="btn cancel_btn" id="cancel-btn" data-test="cancel">Cancel</button>
    <a class="nav_link" id="help-link">Help</a>
  </form>
</body>
</html>
"""


def test_all_seven_mutations_transform_dom_and_emit_ground_truth() -> None:
    specs = [
        MutationSpec(
            mutation_id="m_id",
            mutation_type=MutationType.ID_RENAME,
            target_selector="#login-button",
            original_locator="#login-button",
            seed=7,
        ),
        MutationSpec(
            mutation_id="m_cls",
            mutation_type=MutationType.CLASS_CHANGE,
            target_selector="input.submit-button",
            original_locator="input.submit-button",
            seed=7,
        ),
        MutationSpec(
            mutation_id="m_attr",
            mutation_type=MutationType.ATTRIBUTE_REMOVAL,
            target_selector='input[data-test="username"]',
            original_locator='[data-test="username"]',
            target_attribute="data-test",
            seed=7,
        ),
        MutationSpec(
            mutation_id="m_text",
            mutation_type=MutationType.TEXT_CHANGE,
            target_selector="#cancel-btn",
            original_locator="button:has-text('Cancel')",
            replacement_text="Abort",
            seed=7,
        ),
        MutationSpec(
            mutation_id="m_moved",
            mutation_type=MutationType.ELEMENT_MOVED,
            target_selector="#help-link",
            original_locator="#login-form > #help-link",
            seed=7,
        ),
        MutationSpec(
            mutation_id="m_wrap",
            mutation_type=MutationType.WRAPPER_ADDED,
            target_selector="#cancel-btn",
            original_locator="#login-form > #cancel-btn",
            seed=7,
        ),
        MutationSpec(
            mutation_id="m_tag",
            mutation_type=MutationType.TAG_REPLACED,
            target_selector="#login-button",
            original_locator="input#login-button",
            replacement_tag="button",
            seed=7,
        ),
    ]

    mutator = ChaosDOMMutator([])
    for spec in specs:
        mutated_html, gt = mutator.mutate_html(SAMPLE_HTML, spec)
        assert gt.mutation_id == spec.mutation_id
        assert gt.type == spec.mutation_type
        assert gt.original_locator == spec.original_locator
        assert gt.expected_correct_element == f'[data-healtriage-gt="{spec.mutation_id}"]'
        assert f'data-healtriage-gt="{spec.mutation_id}"' in mutated_html

        if spec.mutation_type == MutationType.ID_RENAME:
            assert 'id="login-button"' not in mutated_html
        elif spec.mutation_type == MutationType.CLASS_CHANGE:
            assert "healtriage-cls-" in mutated_html
        elif spec.mutation_type == MutationType.ATTRIBUTE_REMOVAL:
            assert 'data-test="username"' not in mutated_html
        elif spec.mutation_type == MutationType.TEXT_CHANGE:
            assert ">Abort<" in mutated_html
        elif spec.mutation_type == MutationType.ELEMENT_MOVED:
            assert "healtriage-relocated-" in mutated_html
        elif spec.mutation_type == MutationType.WRAPPER_ADDED:
            assert "healtriage-wrap-" in mutated_html
            assert "healtriage-inner-" in mutated_html
        elif spec.mutation_type == MutationType.TAG_REPLACED:
            assert "<button" in mutated_html
            assert ">Login</button>" in mutated_html


def test_seeded_mutation_is_deterministic() -> None:
    spec = MutationSpec(
        mutation_id="det-1",
        mutation_type=MutationType.ID_RENAME,
        target_selector="#login-button",
        original_locator="#login-button",
        seed=99,
    )
    mutator = ChaosDOMMutator([spec])
    html_a, gt_a = mutator.mutate_html(SAMPLE_HTML, spec)
    html_b, gt_b = mutator.mutate_html(SAMPLE_HTML, spec)
    assert html_a == html_b
    assert gt_a == gt_b


def test_missing_selector_raises_value_error() -> None:
    spec = MutationSpec(
        mutation_id="missing-1",
        mutation_type=MutationType.ID_RENAME,
        target_selector="#does-not-exist",
        original_locator="#does-not-exist",
    )
    with pytest.raises(ValueError, match="not found"):
        ChaosDOMMutator([spec]).mutate_html(SAMPLE_HTML, spec)


def test_verify_mutation_sanity_reports_valid_and_invalid() -> None:
    class _FakePage:
        def __init__(self, counts: dict[str, int]) -> None:
            self._counts = counts

        def locator(self, selector: str) -> Any:
            cnt = self._counts.get(selector, 0)
            return SimpleNamespace(count=lambda: cnt)

    spec = MutationSpec(
        mutation_id="san-1",
        mutation_type=MutationType.ID_RENAME,
        target_selector="#login-button",
        original_locator="#login-button",
    )
    _, gt = ChaosDOMMutator([spec]).mutate_html(SAMPLE_HTML, spec)

    ok_res = verify_mutation_sanity(
        _FakePage({gt.original_locator: 0, gt.expected_correct_element: 1}),  # type: ignore[arg-type]
        gt,
    )
    assert ok_res.valid is True
    assert ok_res.detail == "ok"

    bad_res = verify_mutation_sanity(
        _FakePage({gt.original_locator: 1, gt.expected_correct_element: 0}),  # type: ignore[arg-type]
        gt,
    )
    assert bad_res.valid is False
    assert "still matched" in bad_res.detail
    assert "matched 0" in bad_res.detail


def test_page_replay_manager_record_and_install(tmp_path: Path) -> None:
    recorded_routes: list[tuple[str, Any]] = []
    har_calls: list[tuple[str, bool]] = []

    class _FakeReplayPage:
        def content(self) -> str:
            return "<html><body>snapshot</body></html>"

        def route(self, pattern: str, handler: Any) -> None:
            recorded_routes.append((pattern, handler))

        def route_from_har(self, har: str, update: bool = False) -> None:
            har_calls.append((har, update))

    fake_page = _FakeReplayPage()
    snap = PageReplayManager.record_html_snapshot(
        fake_page,  # type: ignore[arg-type]
        tmp_path / "pages" / "login.html",
    )
    assert snap.is_file()
    assert "snapshot" in snap.read_text(encoding="utf-8")

    PageReplayManager.install_html_replay(
        fake_page,  # type: ignore[arg-type]
        {"https://app.local/login": snap},
    )
    assert len(recorded_routes) == 1
    fulfilled: dict[str, Any] = {}
    recorded_routes[0][1](SimpleNamespace(fulfill=lambda **kw: fulfilled.update(kw)))
    assert fulfilled["status"] == 200
    assert "snapshot" in fulfilled["body"]

    har_path = tmp_path / "run.har"
    har_path.write_text("{}", encoding="utf-8")
    PageReplayManager.install_har_replay(fake_page, har_path, update=False)  # type: ignore[arg-type]
    assert har_calls == [(str(har_path), False)]

    with pytest.raises(FileNotFoundError):
        PageReplayManager.install_html_replay(
            fake_page,  # type: ignore[arg-type]
            {"https://app.local/x": tmp_path / "missing.html"},
        )
    with pytest.raises(FileNotFoundError):
        PageReplayManager.install_har_replay(
            fake_page,  # type: ignore[arg-type]
            tmp_path / "missing.har",
        )


def test_chaos_mutator_install_route_with_html_sources_and_spa_fallback(tmp_path: Path) -> None:
    html_file = tmp_path / "page.html"
    html_file.write_text(SAMPLE_HTML, encoding="utf-8")

    routes: list[tuple[str, Any]] = []

    class _FakeRoutePage:
        def route(self, pattern: str, handler: Any) -> None:
            routes.append((pattern, handler))

    specs = [
        MutationSpec(
            mutation_id="r_id",
            mutation_type=MutationType.ID_RENAME,
            target_selector="#login-button",
            original_locator="#login-button",
            seed=11,
        ),
        MutationSpec(
            mutation_id="r_spa",
            mutation_type=MutationType.CLASS_CHANGE,
            target_selector="#mounted-later",
            original_locator="#mounted-later",
            seed=12,
        ),
    ]
    mutator = ChaosDOMMutator(specs)
    out_html, truths = mutator.mutate_html_all(SAMPLE_HTML)
    assert len(truths) == 1
    assert 'data-healtriage-gt="r_id"' in out_html

    fake_page = _FakeRoutePage()
    mutator.install(fake_page, html_sources={"https://local/page.html": html_file})  # type: ignore[arg-type]
    assert len(routes) == 1
    handler = routes[0][1]

    # Non-document requests pass through
    continued: list[bool] = []
    handler(
        SimpleNamespace(
            request=SimpleNamespace(resource_type="stylesheet", url="https://local/app.css"),
            continue_=lambda: continued.append(True),
        )
    )
    assert continued == [True]

    # Document request matching html_sources mutates server-side + injects SPA observer for pending
    fulfilled: dict[str, Any] = {}
    handler(
        SimpleNamespace(
            request=SimpleNamespace(resource_type="document", url="https://local/page.html"),
            fulfill=lambda **kw: fulfilled.update(kw),
        )
    )
    assert fulfilled["status"] == 200
    assert 'data-healtriage-gt="r_id"' in fulfilled["body"]
    assert "data-healtriage-chaos='true'" in fulfilled["body"]
