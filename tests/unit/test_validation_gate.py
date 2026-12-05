"""Unit tests for the 6-point deterministic LocatorValidationGate."""

from __future__ import annotations

from healtriage.models import MANDATORY_HEAL_GATES
from healtriage.validation import ActionSpec, LocatorValidationGate


class _FakeTarget:
    def __init__(
        self,
        *,
        count: int = 1,
        visible: bool = True,
        enabled: bool = True,
        editable: bool = True,
        tag: str = "button",
        trial_fails: bool = False,
        action_fails: bool = False,
        text: str = "",
        attrs: dict[str, str] | None = None,
    ) -> None:
        self._count = count
        self._visible = visible
        self._enabled = enabled
        self._editable = editable
        self._tag = tag
        self._trial_fails = trial_fails
        self._action_fails = action_fails
        self._text = text
        self._attrs = attrs or {}

    @property
    def first(self) -> _FakeTarget:
        return self

    def count(self) -> int:
        return self._count

    def is_visible(self) -> bool:
        return self._visible

    def is_enabled(self) -> bool:
        return self._enabled

    def is_editable(self) -> bool:
        return self._editable

    def evaluate(self, script: str) -> str:
        return self._tag

    def click(self, *, trial: bool = False, timeout: float = 2500.0) -> None:
        if trial and self._trial_fails:
            raise RuntimeError("intercepted by overlay")
        if not trial and self._action_fails:
            raise RuntimeError("click failed")

    def fill(self, value: str, *, timeout: float = 2500.0) -> None:
        if self._action_fails:
            raise RuntimeError("fill failed")

    def select_option(self, value: str, *, timeout: float = 2500.0) -> None:
        if self._action_fails:
            raise RuntimeError("select failed")

    def get_attribute(self, name: str) -> str | None:
        return self._attrs.get(name)

    def inner_text(self) -> str:
        return self._text


class _FakePage:
    def __init__(self, locators: dict[str, _FakeTarget]) -> None:
        self._locators = locators

    def locator(self, selector: str) -> _FakeTarget:
        return self._locators.get(selector, _FakeTarget(count=0))


def test_validation_gate_passes_all_six_checks() -> None:
    page = _FakePage(
        {
            "role=button[name='Login']": _FakeTarget(count=1, visible=True, enabled=True),
            "#healtriage-action-log": _FakeTarget(
                count=1,
                text="ok",
                attrs={"data-last-action": "login_submit"},
            ),
        }
    )
    gate = LocatorValidationGate()
    res = gate.validate(
        page,  # type: ignore[arg-type]
        "role=button[name='Login']",
        ActionSpec(
            action="click",
            post_action_selector="#healtriage-action-log",
            post_action_expected_attr=("data-last-action", "login_submit"),
            post_action_expected_text="ok",
        ),
    )
    assert res.passed is True
    assert [c.name for c in res.checks] == list(MANDATORY_HEAL_GATES)
    assert all(c.passed for c in res.checks)


def test_validation_gate_rejects_multi_match_hidden_disabled_and_unactionable() -> None:
    gate = LocatorValidationGate()

    multi = gate.validate(_FakePage({".btn": _FakeTarget(count=2)}), ".btn")  # type: ignore[arg-type]
    assert multi.passed is False
    assert any("unique_match" in r for r in multi.rejection_reasons)

    hidden = gate.validate(_FakePage({"#x": _FakeTarget(visible=False)}), "#x")  # type: ignore[arg-type]
    assert hidden.passed is False
    assert any("visible" in r for r in hidden.rejection_reasons)

    disabled = gate.validate(_FakePage({"#x": _FakeTarget(enabled=False)}), "#x")  # type: ignore[arg-type]
    assert disabled.passed is False
    assert any("enabled" in r for r in disabled.rejection_reasons)

    blocked = gate.validate(_FakePage({"#x": _FakeTarget(trial_fails=True)}), "#x")  # type: ignore[arg-type]
    assert blocked.passed is False
    assert any("actionable" in r for r in blocked.rejection_reasons)


def test_validation_gate_rejects_decoy_on_wrong_post_action_state() -> None:
    page = _FakePage(
        {
            "#decoy-btn": _FakeTarget(count=1, visible=True, enabled=True),
            "#healtriage-action-log": _FakeTarget(
                count=1, attrs={"data-last-action": "decoy_cancel"}
            ),
        }
    )
    gate = LocatorValidationGate()
    res = gate.validate(
        page,  # type: ignore[arg-type]
        "#decoy-btn",
        ActionSpec(
            action="click",
            post_action_selector="#healtriage-action-log",
            post_action_expected_attr=("data-last-action", "checkout_submit"),
        ),
    )
    assert res.passed is False
    assert any("post_action_state_matches" in r for r in res.rejection_reasons)


def test_validation_gate_supports_fill_and_select_option_checks() -> None:
    gate = LocatorValidationGate()
    page = _FakePage(
        {
            "#user": _FakeTarget(tag="input", editable=True),
            "#sort": _FakeTarget(tag="select"),
            "#bad-select": _FakeTarget(tag="div"),
        }
    )
    assert (
        gate.validate(page, "#user", ActionSpec(action="fill", value="std")).passed  # type: ignore[arg-type]
        is True
    )
    assert (
        gate.validate(page, "#sort", ActionSpec(action="select_option", value="lohi")).passed  # type: ignore[arg-type]
        is True
    )
    assert (
        gate.validate(page, "#bad-select", ActionSpec(action="select_option", value="x")).passed  # type: ignore[arg-type]
        is False
    )


def test_each_of_six_gates_can_independently_reject_crafted_candidate() -> None:
    """Prove all 6 mandatory gates reject independently when earlier gates pass."""
    gate = LocatorValidationGate()

    # Gate 1: unique_match (zero and multiple matches)
    r_zero = gate.validate(_FakePage({}), "#missing")  # type: ignore[arg-type]
    r_dup = gate.validate(_FakePage({".dup": _FakeTarget(count=3)}), ".dup")  # type: ignore[arg-type]
    assert not r_zero.passed and r_zero.checks[0].name == "unique_match"
    assert not r_zero.checks[0].passed
    assert not r_dup.passed and not r_dup.checks[0].passed

    # Gate 2: visible (unique_match=PASS, visible=FAIL)
    r_vis = gate.validate(_FakePage({"#hid": _FakeTarget(visible=False)}), "#hid")  # type: ignore[arg-type]
    assert r_vis.checks[0].passed is True
    assert r_vis.checks[1].name == "visible" and r_vis.checks[1].passed is False

    # Gate 3: enabled (unique_match=PASS, visible=PASS, enabled=FAIL)
    r_en = gate.validate(_FakePage({"#dis": _FakeTarget(enabled=False)}), "#dis")  # type: ignore[arg-type]
    assert all(c.passed for c in r_en.checks[:2])
    assert r_en.checks[2].name == "enabled" and r_en.checks[2].passed is False

    # Gate 4: actionable (unique_match/visible/enabled=PASS, overlay intercepts trial click)
    r_act = gate.validate(_FakePage({"#cov": _FakeTarget(trial_fails=True)}), "#cov")  # type: ignore[arg-type]
    assert all(c.passed for c in r_act.checks[:3])
    assert r_act.checks[3].name == "actionable" and r_act.checks[3].passed is False

    # Gate 5: action_succeeds (gates 1-4=PASS, real action throws)
    r_exec = gate.validate(_FakePage({"#boom": _FakeTarget(action_fails=True)}), "#boom")  # type: ignore[arg-type]
    assert all(c.passed for c in r_exec.checks[:4])
    assert r_exec.checks[4].name == "action_succeeds" and r_exec.checks[4].passed is False

    # Gate 6: post_action_state_matches (gates 1-5=PASS, state does not match baseline)
    r_post = gate.validate(
        _FakePage(
            {
                "#wrong": _FakeTarget(),
                "#healtriage-action-log": _FakeTarget(attrs={"data-last-action": "wrong"}),
            }
        ),  # type: ignore[arg-type]
        "#wrong",
        ActionSpec(
            action="click",
            post_action_selector="#healtriage-action-log",
            post_action_expected_attr=("data-last-action", "expected_action"),
        ),
    )
    assert all(c.passed for c in r_post.checks[:5])
    assert r_post.checks[5].name == "post_action_state_matches" and r_post.checks[5].passed is False


def test_post_action_assertions_never_reference_ground_truth_or_healtriage_gt() -> None:
    """Prove baseline post-action assertions never leak oracle data-healtriage-gt attributes."""
    import inspect

    from benchmarks.datasets.healing_full_cases import get_full_healing_cases
    from benchmarks.datasets.healing_hard_decoy_cases import get_hard_decoy_healing_cases
    from benchmarks.datasets.healing_paired_cases import get_paired_healing_cases

    from healtriage.agents.healing import extract_dom_candidates
    from healtriage.validation.sanitizer import DOMSanitizer

    gate_src = inspect.getsource(LocatorValidationGate)
    assert "data-healtriage-gt" not in gate_src
    assert "mutation_id" not in gate_src

    for case in [*get_full_healing_cases(), *get_hard_decoy_healing_cases()]:
        assert "data-healtriage-gt" not in case.expected_action_state
        assert case.case_id not in case.expected_action_state

    for pcase in get_paired_healing_cases():
        assert "data-healtriage-gt" not in pcase.live_post_action_selector
        assert "data-healtriage-gt" not in (pcase.live_post_action_expected_text or "")
        assert pcase.case_id not in pcase.live_post_action_selector

    cands = extract_dom_candidates(
        '<button id="x" data-healtriage-gt="secret-id">Checkout</button>',
        DOMSanitizer(),
    )
    assert len(cands) == 1
    assert "data-healtriage-gt" not in cands[0].attributes
    assert "data-healtriage-gt" not in cands[0].synthesized_locator
