"""Pytest fixtures and Playwright failure-artifact capture for HealTriage-QA."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright

from healtriage.config import HealTriageSettings, load_app_profile
from healtriage.engine.artifacts import PageEventCollector, save_failure_artifacts
from healtriage.engine.pages import CartPage, CheckoutPage, InventoryPage, LoginPage
from healtriage.engine.replay import PageReplayManager
from healtriage.models import AppProfile

REPO_ROOT = Path(__file__).resolve().parents[1]


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register CLI flags for Playwright execution."""
    parser.addoption(
        "--headed",
        action="store_true",
        default=False,
        help="Run Playwright browser tests in headed mode.",
    )


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[Any]) -> Iterator[None]:
    """Store the call-phase TestReport on each item for failure artifact capture."""
    outcome = yield
    report = outcome.get_result()
    setattr(item, f"rep_{report.when}", report)


@pytest.fixture(scope="session")
def healtriage_settings() -> HealTriageSettings:
    """Session-scoped HealTriageSettings loaded from environment."""
    return HealTriageSettings.from_env()


@pytest.fixture(scope="session")
def app_profile(healtriage_settings: HealTriageSettings) -> AppProfile:
    """Session-scoped target application profile loaded from YAML."""
    profile_path = Path(healtriage_settings.app_profile_path)
    if not profile_path.is_absolute():
        profile_path = REPO_ROOT / profile_path
    return load_app_profile(profile_path)


@pytest.fixture(scope="session")
def playwright_instance() -> Iterator[Playwright]:
    """Session-scoped Playwright driver."""
    with sync_playwright() as pw:
        yield pw


@pytest.fixture(scope="session")
def browser(playwright_instance: Playwright, request: pytest.FixtureRequest) -> Iterator[Browser]:
    """Session-scoped headless (or --headed) Chromium browser."""
    headed = bool(request.config.getoption("--headed"))
    chromium = playwright_instance.chromium.launch(headless=not headed)
    yield chromium
    chromium.close()


@pytest.fixture()
def page_collector() -> PageEventCollector:
    """Fresh console and network failure collector per test."""
    return PageEventCollector()


@pytest.fixture()
def browser_context(
    browser: Browser,
    request: pytest.FixtureRequest,
    page_collector: PageEventCollector,
) -> Iterator[BrowserContext]:
    """Isolated Playwright BrowserContext with tracing enabled per test."""
    context = browser.new_context(viewport={"width": 1280, "height": 800})
    context.tracing.start(screenshots=True, snapshots=True, sources=True)
    yield context

    rep_setup = getattr(request.node, "rep_setup", None)
    rep_call = getattr(request.node, "rep_call", None)
    failed = bool(
        (rep_setup is not None and rep_setup.failed) or (rep_call is not None and rep_call.failed)
    )
    if failed and context.pages:
        save_failure_artifacts(
            page=context.pages[0],
            context=context,
            collector=page_collector,
            test_id=request.node.nodeid,
            output_dir=REPO_ROOT / "test-results" / "failures",
        )
    else:
        context.tracing.stop()
    context.close()


@pytest.fixture()
def page(
    browser_context: BrowserContext,
    page_collector: PageEventCollector,
    app_profile: AppProfile,
) -> Iterator[Page]:
    """Fresh Playwright Page with console/network failure listeners and optional replay."""
    pw_page = browser_context.new_page()
    pw_page.set_default_timeout(10_000)
    page_collector.attach(pw_page)

    replay_dir_raw = os.environ.get("HEALTRIAGE_REPLAY_DIR", "").strip()
    if replay_dir_raw:
        replay_dir = Path(replay_dir_raw)
        route_map: dict[str, Path] = {}
        for route_name, route_path in app_profile.routes.items():
            candidate = replay_dir / f"{route_name}.html"
            if candidate.is_file():
                base = app_profile.base_url.rstrip("/")
                suffix = route_path if route_path.startswith("/") else f"/{route_path}"
                route_map[f"{base}{suffix}"] = candidate
        if route_map:
            PageReplayManager.install_html_replay(pw_page, route_map)

    yield pw_page


@pytest.fixture()
def login_page(page: Page, app_profile: AppProfile) -> LoginPage:
    """Login Page Object bound to the active test Page."""
    return LoginPage(page=page, profile=app_profile)


@pytest.fixture()
def inventory_page(page: Page, app_profile: AppProfile) -> InventoryPage:
    """Inventory Page Object bound to the active test Page."""
    return InventoryPage(page=page, profile=app_profile)


@pytest.fixture()
def cart_page(page: Page, app_profile: AppProfile) -> CartPage:
    """Cart Page Object bound to the active test Page."""
    return CartPage(page=page, profile=app_profile)


@pytest.fixture()
def checkout_page(page: Page, app_profile: AppProfile) -> CheckoutPage:
    """Checkout Page Object bound to the active test Page."""
    return CheckoutPage(page=page, profile=app_profile)


@pytest.fixture()
def authenticated_inventory_page(
    login_page: LoginPage,
    inventory_page: InventoryPage,
    app_profile: AppProfile,
) -> InventoryPage:
    """Log in with standard credentials and return the loaded InventoryPage."""
    username = os.environ.get(app_profile.auth.username_env, app_profile.auth.default_username)
    password = os.environ.get(app_profile.auth.password_env, "secret_sauce")
    login_page.open()
    login_page.login(username=username, password=password)
    inventory_page.wait_until_loaded()
    assert inventory_page.is_loaded()
    return inventory_page
