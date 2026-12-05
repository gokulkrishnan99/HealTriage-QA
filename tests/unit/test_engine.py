"""Offline unit tests for Playwright engine artifacts, fingerprinting, and POMs."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from healtriage.engine.artifacts import PageEventCollector, save_failure_artifacts
from healtriage.engine.fingerprint import capture_element_fingerprint
from healtriage.engine.pages import BasePage, CartPage, CheckoutPage, InventoryPage, LoginPage
from healtriage.models import AppAuthProfile, AppProfile


class _FakeLocator:
    def __init__(
        self,
        *,
        text: str = "",
        texts: list[str] | None = None,
        visible: bool = True,
        count_val: int = 1,
        eval_result: dict[str, Any] | None = None,
        box: dict[str, float] | None = None,
    ) -> None:
        self._text = text
        self._texts = texts if texts is not None else [text]
        self._visible = visible
        self._count = count_val
        self._eval_result = eval_result or {}
        self._box = box
        self.clicked = False
        self.filled_value: str | None = None
        self.selected_value: str | None = None

    @property
    def first(self) -> _FakeLocator:
        return self

    def fill(self, value: str) -> None:
        self.filled_value = value

    def click(self) -> None:
        self.clicked = True

    def select_option(self, value: str) -> None:
        self.selected_value = value

    def is_visible(self) -> bool:
        return self._visible

    def wait_for(self, state: str = "visible", timeout: float = 10_000) -> None:
        if not self._visible:
            raise TimeoutError("element not visible")
        self._visible = state == "visible" and bool(timeout >= 0)

    def inner_text(self) -> str:
        return self._text

    def all_inner_texts(self) -> list[str]:
        return list(self._texts)

    def count(self) -> int:
        return self._count

    def filter(self, has_text: str = "") -> _FakeLocator:
        return self

    def get_by_role(self, role: str, name: str = "") -> _FakeLocator:
        return self

    def evaluate(self, script: str) -> dict[str, Any]:
        return self._eval_result

    def bounding_box(self) -> dict[str, float] | None:
        return self._box


class _FakePage:
    def __init__(self, url: str = "https://www.saucedemo.com/") -> None:
        self.url = url
        self.visited: list[str] = []
        self.handlers: dict[str, Any] = {}
        self.locators: dict[str, _FakeLocator] = {}
        self.placeholders: dict[str, _FakeLocator] = {}
        self.roles: dict[tuple[str, str], _FakeLocator] = {}

    def on(self, event: str, fn: Any) -> None:
        self.handlers[event] = fn

    def goto(self, url: str, wait_until: str = "domcontentloaded") -> None:
        self.url = url
        self.visited.append(url)

    def locator(self, selector: str) -> _FakeLocator:
        return self.locators.setdefault(selector, _FakeLocator())

    def get_by_placeholder(self, text: str) -> _FakeLocator:
        return self.placeholders.setdefault(text, _FakeLocator())

    def get_by_role(self, role: str, name: str = "") -> _FakeLocator:
        return self.roles.setdefault((role, name), _FakeLocator())

    def screenshot(self, full_page: bool = True) -> bytes:
        return b"PNGDATA"

    def content(self) -> str:
        return "<html><body>ok</body></html>"


class _FakeTracing:
    def __init__(self, should_fail: bool = False) -> None:
        self.stopped_path: str | None = None
        self.should_fail = should_fail

    def stop(self, path: str | None = None) -> None:
        if self.should_fail:
            raise RuntimeError("trace stop failed")
        self.stopped_path = path
        if path:
            Path(path).write_bytes(b"TRACEZIP")


class _FakeContext:
    def __init__(self, should_fail: bool = False) -> None:
        self.tracing = _FakeTracing(should_fail=should_fail)


def _make_profile() -> AppProfile:
    return AppProfile(
        name="saucedemo",
        base_url="https://www.saucedemo.com",
        auth=AppAuthProfile(
            username_env="SAUCEDEMO_STANDARD_USER",
            password_env="SAUCEDEMO_STANDARD_PASSWORD",
            default_username="standard_user",
        ),
        routes={
            "login": "/",
            "inventory": "inventory.html",
            "cart": "/cart.html",
            "checkout_step_one": "/checkout-step-one.html",
            "checkout_step_two": "/checkout-step-two.html",
            "checkout_complete": "/checkout-complete.html",
        },
    )


def test_page_event_collector_records_errors_only() -> None:
    page = _FakePage()
    collector = PageEventCollector()
    collector.attach(page)  # type: ignore[arg-type]

    assert set(page.handlers) == {"console", "response", "requestfailed"}

    collector.on_console(SimpleNamespace(type="log", text="ignored"))  # type: ignore[arg-type]
    collector.on_console(SimpleNamespace(type="error", text="Uncaught TypeError"))  # type: ignore[arg-type]
    collector.on_response(
        SimpleNamespace(
            status=200,
            status_text="OK",
            url="https://app/ok",
            request=SimpleNamespace(method="GET"),
        )  # type: ignore[arg-type]
    )
    collector.on_response(
        SimpleNamespace(
            status=503,
            status_text="Service Unavailable",
            url="https://app/api/orders",
            request=SimpleNamespace(method="POST"),
        )  # type: ignore[arg-type]
    )
    collector.on_request_failed(
        SimpleNamespace(
            url="https://app/api/pay",
            method="POST",
            failure="net::ERR_CONNECTION_REFUSED",
        )  # type: ignore[arg-type]
    )

    assert collector.console_errors == ["Uncaught TypeError"]
    assert len(collector.network_failures) == 2
    assert collector.network_failures[0].status == 503
    assert collector.network_failures[1].failure_text == "net::ERR_CONNECTION_REFUSED"


def test_save_failure_artifacts_writes_bundle_and_files(tmp_path: Path) -> None:
    page = _FakePage(url="https://www.saucedemo.com/inventory.html")
    ctx = _FakeContext()
    collector = PageEventCollector()
    collector.console_errors.append("Console boom")

    bundle = save_failure_artifacts(
        page=page,  # type: ignore[arg-type]
        context=ctx,  # type: ignore[arg-type]
        collector=collector,
        test_id="tests/e2e/test_login.py::test_standard_user_login",
        output_dir=tmp_path,
        failed_locator="#login-button",
        metadata={"phase": 1},
    )

    assert bundle.screenshot_path and Path(bundle.screenshot_path).read_bytes() == b"PNGDATA"
    assert bundle.dom_snapshot_path and "<html>" in Path(bundle.dom_snapshot_path).read_text(
        encoding="utf-8"
    )
    assert bundle.trace_path and Path(bundle.trace_path).read_bytes() == b"TRACEZIP"
    assert bundle.failed_locator == "#login-button"

    saved_json = json.loads(
        (tmp_path / "tests_e2e_test_login.py_test_standard_user_login" / "bundle.json").read_text(
            encoding="utf-8"
        )
    )
    assert saved_json["metadata"] == {"phase": 1}


def test_save_failure_artifacts_tolerates_playwright_errors(tmp_path: Path) -> None:
    class _BrokenPage(_FakePage):
        def screenshot(self, full_page: bool = True) -> bytes:
            raise RuntimeError("page closed")

        def content(self) -> str:
            raise RuntimeError("page closed")

    bundle = save_failure_artifacts(
        page=_BrokenPage(),  # type: ignore[arg-type]
        context=_FakeContext(should_fail=True),  # type: ignore[arg-type]
        collector=PageEventCollector(),
        test_id="broken-test",
        output_dir=tmp_path,
    )
    assert bundle.screenshot_path is None
    assert bundle.dom_snapshot_path is None
    assert bundle.trace_path is None


def test_capture_element_fingerprint_maps_fields() -> None:
    fake_loc = _FakeLocator(
        eval_result={
            "tag": "input",
            "role": "button",
            "accessible_name": "Login",
            "text": None,
            "attributes": {"id": "login-button", "data-test": "login-button"},
            "neighbors": ["parent:form"],
        },
        box={"x": 10.0, "y": 20.0, "width": 120.0, "height": 40.0},
    )
    fp = capture_element_fingerprint(fake_loc)  # type: ignore[arg-type]
    assert fp.tag == "input"
    assert fp.role == "button"
    assert fp.accessible_name == "Login"
    assert fp.attributes["data-test"] == "login-button"
    assert fp.neighbors == ["parent:form"]
    assert fp.bounding_box == {"x": 10.0, "y": 20.0, "width": 120.0, "height": 40.0}


def test_page_objects_interact_via_expected_locators() -> None:
    profile = _make_profile()
    page = _FakePage()

    base = BasePage(page=page, profile=profile)  # type: ignore[arg-type]
    assert base.route_url("inventory") == "https://www.saucedemo.com/inventory.html"
    with pytest.raises(KeyError):
        base.route_url("nonexistent")

    login = LoginPage(page=page, profile=profile)  # type: ignore[arg-type]
    login.open()
    login.assert_on_route("login")
    login.login("standard_user", "secret_sauce")
    assert page.placeholders["Username"].filled_value == "standard_user"
    assert page.placeholders["Password"].filled_value == "secret_sauce"
    assert page.roles[("button", "Login")].clicked is True

    page.locators[LoginPage.ERROR_BANNER] = _FakeLocator(text=" Epic sadface ", visible=True)
    assert login.is_error_visible() is True
    assert login.get_error_message() == "Epic sadface"
    page.locators[LoginPage.ERROR_BANNER] = _FakeLocator(visible=False)
    assert login.is_error_visible() is False

    inventory = InventoryPage(page=page, profile=profile)  # type: ignore[arg-type]
    page.url = "https://www.saucedemo.com/inventory.html"
    inventory.assert_on_route("inventory")
    page.locators[".inventory_list"] = _FakeLocator(visible=True)
    page.locators[InventoryPage.ITEM_NAME_SELECTOR] = _FakeLocator(texts=["Backpack", "Bike Light"])
    page.locators[InventoryPage.ITEM_PRICE_SELECTOR] = _FakeLocator(texts=["$29.99", "$9.99"])
    page.locators[InventoryPage.CART_BADGE] = _FakeLocator(text="2", count_val=1)
    inventory.wait_until_loaded()
    assert inventory.is_loaded() is True
    assert inventory.get_item_names() == ["Backpack", "Bike Light"]
    assert inventory.get_item_prices() == [29.99, 9.99]
    inventory.sort_by("lohi")
    assert page.locators[InventoryPage.SORT_SELECT].selected_value == "lohi"
    assert inventory.get_cart_badge_count() == 2
    page.locators[InventoryPage.CART_BADGE] = _FakeLocator(count_val=0)
    assert inventory.get_cart_badge_count() == 0
    inventory.add_item_to_cart("Backpack")
    inventory.remove_item_from_cart("Backpack")
    inventory.open_cart()

    cart = CartPage(page=page, profile=profile)  # type: ignore[arg-type]
    page.locators[CartPage.ITEM_NAME] = _FakeLocator(texts=["Backpack"])
    assert cart.get_cart_item_names() == ["Backpack"]
    cart.remove_item("Backpack")
    cart.continue_shopping()
    cart.proceed_to_checkout()

    checkout = CheckoutPage(page=page, profile=profile)  # type: ignore[arg-type]
    checkout.fill_customer_info("Gokul", "K", "600001")
    checkout.continue_to_overview()
    page.locators[CheckoutPage.ERROR_BANNER] = _FakeLocator(text="Error: Postal Code is required")
    page.locators[CheckoutPage.SUMMARY_TOTAL] = _FakeLocator(text="Total: $32.39")
    page.locators[CheckoutPage.COMPLETE_HEADER] = _FakeLocator(
        text="Thank you for your order!", visible=True
    )
    assert "Postal Code" in checkout.get_error_message()
    assert "$32.39" in checkout.get_summary_total()
    checkout.finish_checkout()
    assert checkout.is_order_complete() is True
    assert "Thank you" in checkout.get_confirmation_header()
    page.locators[CheckoutPage.COMPLETE_HEADER] = _FakeLocator(visible=False)
    assert checkout.is_order_complete() is False

    page.url = "https://www.saucedemo.com/wrong.html"
    with pytest.raises(AssertionError):
        base.assert_on_route("inventory")
    with pytest.raises(AssertionError):
        base.assert_on_route("login")
