"""SauceDemo inventory browsing, sorting, and cart badge E2E tests."""

from __future__ import annotations

import allure
import pytest

from healtriage.engine.pages import InventoryPage


@allure.feature("Inventory")
@pytest.mark.e2e
def test_inventory_displays_six_products(
    authenticated_inventory_page: InventoryPage,
) -> None:
    """Catalog shows all six expected SauceDemo products."""
    items = authenticated_inventory_page.get_item_names()
    assert len(items) == 6
    assert "Sauce Labs Backpack" in items


@allure.feature("Inventory")
@pytest.mark.e2e
def test_sort_products_by_price_low_to_high(
    authenticated_inventory_page: InventoryPage,
) -> None:
    """Sorting by 'lohi' orders inventory prices in ascending order."""
    authenticated_inventory_page.sort_by("lohi")
    prices = authenticated_inventory_page.get_item_prices()
    assert prices == sorted(prices)
    assert prices[0] == 7.99


@allure.feature("Inventory")
@pytest.mark.e2e
def test_add_and_remove_items_updates_cart_badge(
    authenticated_inventory_page: InventoryPage,
) -> None:
    """Adding and removing items updates the shopping cart badge count."""
    assert authenticated_inventory_page.get_cart_badge_count() == 0

    authenticated_inventory_page.add_item_to_cart("Sauce Labs Backpack")
    authenticated_inventory_page.add_item_to_cart("Sauce Labs Bike Light")
    assert authenticated_inventory_page.get_cart_badge_count() == 2

    authenticated_inventory_page.remove_item_from_cart("Sauce Labs Bike Light")
    assert authenticated_inventory_page.get_cart_badge_count() == 1
