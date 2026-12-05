"""SauceDemo authentication E2E tests."""

from __future__ import annotations

import os

import allure
import pytest
from playwright.sync_api import expect

from healtriage.engine.pages import InventoryPage, LoginPage
from healtriage.models import AppProfile


@allure.feature("Authentication")
@pytest.mark.e2e
@pytest.mark.smoke
def test_standard_user_login(
    login_page: LoginPage,
    inventory_page: InventoryPage,
    app_profile: AppProfile,
) -> None:
    """Standard user logs in and lands on the inventory page."""
    username = os.environ.get(app_profile.auth.username_env, app_profile.auth.default_username)
    password = os.environ.get(app_profile.auth.password_env, "secret_sauce")

    login_page.open()
    login_page.login(username=username, password=password)

    inventory_page.wait_until_loaded()
    expect(inventory_page.page.locator(".inventory_list")).to_be_visible()
    assert inventory_page.is_loaded()
    inventory_page.assert_on_route("inventory")


@allure.feature("Authentication")
@pytest.mark.e2e
def test_locked_out_user_shows_error(
    login_page: LoginPage,
    app_profile: AppProfile,
) -> None:
    """Locked-out user sees an explicit account lockout error banner."""
    locked_user = app_profile.auth.locked_username or "locked_out_user"
    password = os.environ.get(app_profile.auth.password_env, "secret_sauce")

    login_page.open()
    login_page.login(username=locked_user, password=password)

    assert login_page.is_error_visible()
    assert "locked out" in login_page.get_error_message().lower()


@allure.feature("Authentication")
@pytest.mark.e2e
def test_invalid_credentials_rejected(login_page: LoginPage) -> None:
    """Invalid password fails authentication cleanly."""
    login_page.open()
    login_page.login(username="standard_user", password="wrong_password")

    assert login_page.is_error_visible()
    assert "do not match" in login_page.get_error_message().lower()


@allure.feature("Authentication")
@pytest.mark.e2e
def test_empty_username_validation(login_page: LoginPage) -> None:
    """Submitting without a username shows a required-field error."""
    login_page.open()
    login_page.login(username="", password="secret_sauce")

    assert login_page.is_error_visible()
    assert "username is required" in login_page.get_error_message().lower()
