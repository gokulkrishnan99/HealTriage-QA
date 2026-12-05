"""SauceDemo cart and checkout flow E2E tests."""

from __future__ import annotations

import allure
import pytest
from playwright.sync_api import expect

from healtriage.engine.pages import CartPage, CheckoutPage, InventoryPage


@allure.feature("Checkout")
@pytest.mark.e2e
@pytest.mark.smoke
def test_complete_checkout_smoke(
    authenticated_inventory_page: InventoryPage,
    cart_page: CartPage,
    checkout_page: CheckoutPage,
) -> None:
    """End-to-end purchase completes and displays order confirmation."""
    authenticated_inventory_page.add_item_to_cart("Sauce Labs Backpack")
    authenticated_inventory_page.open_cart()
    cart_page.assert_on_route("cart")
    assert cart_page.get_cart_item_names() == ["Sauce Labs Backpack"]

    cart_page.proceed_to_checkout()
    checkout_page.assert_on_route("checkout_step_one")
    checkout_page.fill_customer_info("Gokul", "Krishnan", "600001")
    checkout_page.continue_to_overview()

    checkout_page.assert_on_route("checkout_step_two")
    assert "$32.39" in checkout_page.get_summary_total()

    checkout_page.finish_checkout()
    checkout_page.assert_on_route("checkout_complete")
    expect(checkout_page.page.locator(CheckoutPage.COMPLETE_HEADER)).to_be_visible()
    assert checkout_page.is_order_complete()
    assert "thank you for your order" in checkout_page.get_confirmation_header().lower()


@allure.feature("Checkout")
@pytest.mark.e2e
def test_checkout_missing_postal_code_shows_error(
    authenticated_inventory_page: InventoryPage,
    cart_page: CartPage,
    checkout_page: CheckoutPage,
) -> None:
    """Checkout Step One blocks continuation when postal code is blank."""
    authenticated_inventory_page.add_item_to_cart("Sauce Labs Bolt T-Shirt")
    authenticated_inventory_page.open_cart()
    cart_page.proceed_to_checkout()

    checkout_page.fill_customer_info("Gokul", "Krishnan", "")
    checkout_page.continue_to_overview()

    assert "postal code is required" in checkout_page.get_error_message().lower()


@allure.feature("Checkout")
@pytest.mark.e2e
def test_cart_remove_item_before_checkout(
    authenticated_inventory_page: InventoryPage,
    cart_page: CartPage,
) -> None:
    """Removing an item inside the cart updates remaining items accurately."""
    authenticated_inventory_page.add_item_to_cart("Sauce Labs Backpack")
    authenticated_inventory_page.add_item_to_cart("Sauce Labs Onesie")
    authenticated_inventory_page.open_cart()

    cart_page.remove_item("Sauce Labs Backpack")
    assert cart_page.get_cart_item_names() == ["Sauce Labs Onesie"]
