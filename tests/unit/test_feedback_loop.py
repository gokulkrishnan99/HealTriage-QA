"""Unit tests for the append-only feedback loop, gated memory, and threshold adaptation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, cast

from healtriage.agents.feedback import (
    THRESHOLD_MAX,
    THRESHOLD_MIN,
    FeedbackLoopManager,
    HumanFeedbackInput,
)
from healtriage.agents.healing import HealRequest, LocatorHealingAgent
from healtriage.knowledge.store import KnowledgeStore
from healtriage.models import DecisionAction, ElementFingerprint
from healtriage.validation.gate import ActionSpec


class _FakeTarget:
    def __init__(self, *, count_val: int, ok: bool, last_action: str = "click") -> None:
        self._count = count_val
        self._ok = ok
        self._last_action = last_action

    @property
    def first(self) -> _FakeTarget:
        return self

    def count(self) -> int:
        return self._count

    def is_visible(self) -> bool:
        return self._ok

    def is_enabled(self) -> bool:
        return self._ok

    def is_editable(self) -> bool:
        return self._ok

    def click(self, *, trial: bool = False, timeout: float = 2500.0) -> None:
        if not self._ok:
            raise RuntimeError("not actionable")

    def get_attribute(self, name: str) -> str | None:
        return self._last_action if name == "data-last-action" else None

    def inner_text(self) -> str:
        return self._last_action


class _FakePage:
    def __init__(self, counts: dict[str, int], valid: set[str]) -> None:
        self._counts = counts
        self._valid = valid

    def locator(self, selector: str) -> _FakeTarget:
        if selector == "#healtriage-action-log":
            return _FakeTarget(count_val=1, ok=True, last_action="click")
        cnt = self._counts.get(selector, 0)
        return _FakeTarget(count_val=cnt, ok=(cnt == 1 and selector in self._valid))


def _make_store(tmp_path: Path) -> KnowledgeStore:
    return KnowledgeStore(
        db_path=tmp_path / "knowledge.db",
        index_path=tmp_path / "knowledge.faiss",
        vector_backend="numpy",
    )


def test_append_only_feedback_log_and_asymmetric_threshold(tmp_path: Path) -> None:
    store = _make_store(tmp_path)
    mgr = FeedbackLoopManager(store)

    # 1. Sample size < 30 -> insufficient_feedback, emits audit + ExplainabilityRecord
    for idx in range(5):
        mgr.record_feedback(
            HumanFeedbackInput(
                target_type="heal",
                decision_id=f"dec-{idx}",
                action="accept",
                original_locator="#old-btn",
                proposed_locator='[data-test="new-btn"]',
                page_name="inventory",
                reviewer="alice@example.com",
                reason="Looks safe with Bearer sk-ant-secret-token-1234567890",
                false_heal_observed=False,
                confidence_at_decision=0.92,
            )
        )
    events = store.list_feedback_events(target_type="heal")
    assert len(events) == 5
    assert "sk-ant-" not in events[0].reason  # PII redacted

    small_res = mgr.evaluate_threshold(0.85)
    assert small_res.status == "insufficient_feedback"
    assert small_res.applied_threshold == 0.85
    assert store.get_decision(small_res.explainability.decision_id) is not None
    assert len(store.list_threshold_audits()) == 1

    # 2. Add false heals to reach n >= 30 -> tightening auto-applies within [0.70, 0.95]
    for idx in range(5, 32):
        mgr.record_feedback(
            HumanFeedbackInput(
                target_type="heal",
                decision_id=f"dec-{idx}",
                action="reject" if idx < 11 else "accept",
                original_locator="#old-btn" if idx < 11 else "#other-btn",
                proposed_locator="#bad-loc" if idx < 11 else "#good-loc",
                page_name="inventory",
                reviewer="bob",
                false_heal_observed=idx < 11,
                confidence_at_decision=0.88,
            )
        )
    tighten_res = mgr.evaluate_threshold(0.85)
    assert tighten_res.direction == "tighten"
    assert tighten_res.status == "auto_applied"
    assert tighten_res.auto_applied is True
    assert tighten_res.applied_threshold == 0.90
    assert THRESHOLD_MIN <= tighten_res.applied_threshold <= THRESHOLD_MAX
    assert store.get_decision(tighten_res.explainability.decision_id) is not None

    # 3. Clean feedback store (n=80 -> Wilson 95% upper <= 0.05) + spread -> human approval needed
    clean_store = _make_store(tmp_path / "clean")
    clean_mgr = FeedbackLoopManager(clean_store)
    for idx in range(80):
        clean_mgr.record_feedback(
            HumanFeedbackInput(
                target_type="heal",
                decision_id=f"cdec-{idx}",
                action="accept",
                original_locator=f"#orig-{idx}",
                proposed_locator=f"#fixed-{idx}",
                page_name="checkout",
                reviewer="carol",
                false_heal_observed=False,
                confidence_at_decision=0.76 if idx % 3 == 0 else 0.94,
            )
        )
    pending = clean_mgr.evaluate_threshold(0.85, human_approved_loosen=False)
    assert pending.direction == "loosen"
    assert pending.status == "pending_approval"
    assert pending.applied_threshold == 0.85  # not auto-loosened

    approved = clean_mgr.evaluate_threshold(0.85, human_approved_loosen=True)
    assert approved.direction == "loosen"
    assert approved.status == "approved"
    assert approved.human_approved is True
    assert approved.applied_threshold == 0.80

    # 4. Flat confidence dataset (non-discriminative) -> no_change honestly reported
    flat_store = _make_store(tmp_path / "flat")
    flat_mgr = FeedbackLoopManager(flat_store)
    for idx in range(80):
        flat_mgr.record_feedback(
            HumanFeedbackInput(
                target_type="heal",
                decision_id=f"fdec-{idx}",
                action="accept",
                original_locator=f"#orig-{idx}",
                proposed_locator=f"#fixed-{idx}",
                page_name="inventory",
                reviewer="dave",
                false_heal_observed=False,
                confidence_at_decision=0.95,
            )
        )
    flat_res = flat_mgr.evaluate_threshold(0.85)
    assert flat_res.direction == "hold"
    assert flat_res.status == "no_change"
    assert "not separating" in flat_res.rationale


def test_memory_gated_blocklisted_and_stale_protection(tmp_path: Path) -> None:
    store = _make_store(tmp_path)
    mgr = FeedbackLoopManager(store)

    # Human accepts a custom CSS locator and rejects a misleading locator
    mgr.record_feedback(
        HumanFeedbackInput(
            target_type="heal",
            decision_id="d-good",
            action="edit",
            original_locator="#checkout",
            proposed_locator=".btn_action",
            edited_locator='[data-test="checkout-v2"]',
            page_name="cart",
            reviewer="qa-lead",
            reason="Verified custom attribute",
            confidence_at_decision=0.91,
        )
    )
    mgr.record_feedback(
        HumanFeedbackInput(
            target_type="heal",
            decision_id="d-bad",
            action="reject",
            original_locator="#checkout",
            proposed_locator="#wrong-btn",
            page_name="cart",
            reviewer="qa-lead",
            reason="Clicked Cancel instead of Checkout",
            false_heal_observed=True,
        )
    )
    assert "#wrong-btn" in store.get_blocklisted_memory_locators(
        original_locator="#checkout", page_name="cart"
    )

    agent = LocatorHealingAgent(knowledge_store=store, use_feedback_memory=True)
    fp = ElementFingerprint(tag="button", text="Checkout", attributes={"id": "checkout"})

    good_html = """
    <html><body>
      <button id="wrong-btn">Wrong</button>
      <button data-test="checkout-v2">Proceed</button>
    </body></html>
    """
    stale_html = """
    <html><body>
      <button data-test="checkout-v2">Dup 1</button>
      <button data-test="checkout-v2">Dup 2</button>
      <button id="checkout-final">Checkout</button>
    </body></html>
    """
    blocklist_only_html = """
    <html><body>
      <button id="wrong-btn">Cancel</button>
    </body></html>
    """

    # Case 1: Remembered fix passes full 6-point gate -> memory assisted
    good_page = cast(
        Any,
        _FakePage(
            counts={'[data-test="checkout-v2"]': 1, "#wrong-btn": 1},
            valid={'[data-test="checkout-v2"]', "#wrong-btn"},
        ),
    )
    res1 = agent.heal(
        HealRequest(
            test_id="test_cart",
            page_name="cart",
            original_locator="#checkout",
            current_dom=good_html,
            fingerprint=fp,
            action_spec=ActionSpec(action="click"),
        ),
        page=good_page,
    )
    assert res1.proposed_locator == '[data-test="checkout-v2"]'
    assert res1.validation_gate.passed is True
    assert res1.explainability.model == "feedback-memory"

    # Case 2: Ambiguous remembered locator -> stale-memory fails unique_match & gets dropped!
    stale_page = cast(
        Any,
        _FakePage(
            counts={
                '[data-test="checkout-v2"]': 2,
                "#checkout-final": 1,
                'button:has-text("Checkout")': 1,
                "role=button[name='Checkout'i]": 1,
            },
            valid={
                "#checkout-final",
                'button:has-text("Checkout")',
                "role=button[name='Checkout'i]",
            },
        ),
    )
    res2 = agent.heal(
        HealRequest(
            test_id="test_cart",
            page_name="cart",
            original_locator="#checkout",
            current_dom=stale_html,
            fingerprint=fp,
            action_spec=ActionSpec(action="click"),
        ),
        page=stale_page,
    )
    assert res2.validation_gate.passed is True
    assert res2.proposed_locator in {
        "#checkout-final",
        'button:has-text("Checkout")',
        "role=button[name='Checkout'i]",
    }
    assert store.get_accepted_memory_locators(original_locator="#checkout", page_name="cart") == []

    # Case 3: Only blocklisted locator present on DOM -> abstains cleanly
    block_page = cast(Any, _FakePage(counts={"#wrong-btn": 1}, valid={"#wrong-btn"}))
    res3 = agent.heal(
        HealRequest(
            test_id="test_cart",
            page_name="cart",
            original_locator="#checkout",
            current_dom=blocklist_only_html,
            fingerprint=fp,
            action_spec=ActionSpec(action="click"),
        ),
        page=block_page,
    )
    assert res3.action == DecisionAction.ABSTAIN
