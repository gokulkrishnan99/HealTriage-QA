"""Deterministic 6-point Playwright validation gate for candidate locator heals.

No candidate locator may become a heal patch unless all six mandatory checks
pass: unique_match, visible, enabled, actionable, action_succeeds, and
post_action_state_matches.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel

from healtriage.models import MANDATORY_HEAL_GATES, ValidationCheckResult, ValidationGateResult
from healtriage.observability.tracing import get_tracer

if TYPE_CHECKING:
    from playwright.sync_api import Page


class ActionSpec(BaseModel):
    """Describes the intended test action and baseline post-action assertion."""

    action: Literal["click", "fill", "select_option", "none"] = "click"
    value: str | None = None
    post_action_selector: str | None = None
    post_action_expected_text: str | None = None
    post_action_expected_attr: tuple[str, str] | None = None


class LocatorValidationGate:
    """Runs all six deterministic Playwright checks on a candidate locator."""

    def __init__(self, *, action_timeout_ms: float = 2500.0) -> None:
        self._timeout_ms = action_timeout_ms

    def validate(
        self,
        page: Page,
        proposed_locator: str,
        action_spec: ActionSpec | None = None,
    ) -> ValidationGateResult:
        """Evaluate every mandatory gate individually with OTel child spans."""
        tracer = get_tracer("healtriage.validation_gate")
        with tracer.start_as_current_span("healtriage.validation_gate") as root_span:
            spec = action_spec or ActionSpec()
            root_span.set_attribute("action", spec.action)
            checks: list[ValidationCheckResult] = []
            locator = page.locator(proposed_locator)

            # 1. unique_match
            with tracer.start_as_current_span("healtriage.gate.unique_match") as sp:
                try:
                    count = int(locator.count())
                    unique_ok = count == 1
                    detail = f"matched {count} element(s)" if not unique_ok else "matched exactly 1"
                except Exception as exc:
                    unique_ok = False
                    detail = str(exc)
                sp.set_attribute("gate.passed", unique_ok)
                checks.append(
                    ValidationCheckResult(name="unique_match", passed=unique_ok, detail=detail)
                )

            if not unique_ok:
                # Remaining checks cannot safely run without a unique element
                for remaining in MANDATORY_HEAL_GATES[1:]:
                    with tracer.start_as_current_span(f"healtriage.gate.{remaining}") as sp:
                        sp.set_attribute("gate.passed", False)
                        sp.set_attribute("gate.skipped", True)
                        checks.append(
                            ValidationCheckResult(
                                name=remaining,
                                passed=False,
                                detail="skipped because unique_match failed",
                            )
                        )
                result = ValidationGateResult.from_checks(
                    checks, required_gates=MANDATORY_HEAL_GATES
                )
                root_span.set_attribute("gate.passed", result.passed)
                return result

            target = locator.first

            # 2. visible
            with tracer.start_as_current_span("healtriage.gate.visible") as sp:
                try:
                    vis_ok = bool(target.is_visible())
                    vis_detail = "visible" if vis_ok else "element is hidden"
                except Exception as exc:
                    vis_ok = False
                    vis_detail = str(exc)
                sp.set_attribute("gate.passed", vis_ok)
                checks.append(
                    ValidationCheckResult(name="visible", passed=vis_ok, detail=vis_detail)
                )

            # 3. enabled
            with tracer.start_as_current_span("healtriage.gate.enabled") as sp:
                try:
                    en_ok = bool(target.is_enabled())
                    en_detail = "enabled" if en_ok else "element is disabled"
                except Exception as exc:
                    en_ok = False
                    en_detail = str(exc)
                sp.set_attribute("gate.passed", en_ok)
                checks.append(ValidationCheckResult(name="enabled", passed=en_ok, detail=en_detail))

            # 4. actionable (Playwright trial click / readiness probe)
            act_ready = False
            with tracer.start_as_current_span("healtriage.gate.actionable") as sp:
                if vis_ok and en_ok:
                    try:
                        if spec.action == "click":
                            target.click(trial=True, timeout=self._timeout_ms)
                        elif spec.action == "fill":
                            if not target.is_editable():
                                raise RuntimeError("element is not editable")
                        elif spec.action == "select_option":
                            tag_name = str(target.evaluate("el => el.tagName.toLowerCase()"))
                            if tag_name != "select":
                                raise RuntimeError(f"expected <select>, got <{tag_name}>")
                        act_ready = True
                        act_detail = f"actionable for {spec.action}"
                    except Exception as exc:
                        act_detail = str(exc)
                else:
                    sp.set_attribute("gate.skipped", True)
                    act_detail = "element must be visible and enabled"
                sp.set_attribute("gate.passed", act_ready)
                checks.append(
                    ValidationCheckResult(name="actionable", passed=act_ready, detail=act_detail)
                )

            # 5. action_succeeds
            action_ok = False
            with tracer.start_as_current_span("healtriage.gate.action_succeeds") as sp:
                if act_ready:
                    try:
                        if spec.action == "click":
                            target.click(timeout=self._timeout_ms)
                        elif spec.action == "fill":
                            target.fill(spec.value or "", timeout=self._timeout_ms)
                        elif spec.action == "select_option":
                            target.select_option(spec.value or "", timeout=self._timeout_ms)
                        action_ok = True
                        exec_detail = f"executed {spec.action}"
                    except Exception as exc:
                        exec_detail = str(exc)
                else:
                    sp.set_attribute("gate.skipped", True)
                    exec_detail = "skipped because actionable check failed"
                sp.set_attribute("gate.passed", action_ok)
                checks.append(
                    ValidationCheckResult(
                        name="action_succeeds", passed=action_ok, detail=exec_detail
                    )
                )

            # 6. post_action_state_matches
            state_ok = False
            with tracer.start_as_current_span("healtriage.gate.post_action_state_matches") as sp:
                if action_ok:
                    state_ok, state_detail = self._verify_post_action_state(page, spec)
                else:
                    sp.set_attribute("gate.skipped", True)
                    state_detail = "skipped because action_succeeds failed"
                sp.set_attribute("gate.passed", state_ok)
                checks.append(
                    ValidationCheckResult(
                        name="post_action_state_matches", passed=state_ok, detail=state_detail
                    )
                )

            result = ValidationGateResult.from_checks(checks, required_gates=MANDATORY_HEAL_GATES)
            root_span.set_attribute("gate.passed", result.passed)
            return result

    def _verify_post_action_state(self, page: Page, spec: ActionSpec) -> tuple[bool, str]:
        if spec.post_action_selector is None:
            return True, "no post_action_selector specified"

        state_loc = page.locator(spec.post_action_selector)
        try:
            if state_loc.count() == 0:
                return False, f"post-action selector {spec.post_action_selector!r} not found"
            first_node = state_loc.first
            if spec.post_action_expected_attr is not None:
                attr_name, expected_val = spec.post_action_expected_attr
                actual_val = first_node.get_attribute(attr_name)
                if actual_val != expected_val:
                    return (
                        False,
                        f"attr {attr_name}={actual_val!r} != expected {expected_val!r}",
                    )
            if spec.post_action_expected_text is not None:
                actual_txt = first_node.inner_text().strip()
                if spec.post_action_expected_text not in actual_txt:
                    return (
                        False,
                        f"text {actual_txt!r} missing expected {spec.post_action_expected_text!r}",
                    )
            return True, "post-action assertion matched baseline"
        except Exception as exc:
            return False, str(exc)
