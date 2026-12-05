"""SauceDemo Inventory Page Object Model."""

from __future__ import annotations

from healtriage.engine.pages.base import BasePage


class InventoryPage(BasePage):
    """Encapsulates product catalog, sorting, and cart badge interactions."""

    ITEM_NAME_SELECTOR = ".inventory_item_name"
    ITEM_PRICE_SELECTOR = ".inventory_item_price"
    SORT_SELECT = '[data-test="product-sort-container"]'
    CART_BADGE = ".shopping_cart_badge"
    CART_LINK = ".shopping_cart_link"

    def is_loaded(self) -> bool:
        """Return True when the inventory catalog container is visible."""
        return self.page.locator(".inventory_list").is_visible()

    def wait_until_loaded(self, timeout_ms: float = 10_000) -> None:
        """Wait until the inventory catalog container becomes visible."""
        self.page.locator(".inventory_list").wait_for(state="visible", timeout=timeout_ms)

    def get_item_names(self) -> list[str]:
        """Return product titles in current display order."""
        return [t.strip() for t in self.page.locator(self.ITEM_NAME_SELECTOR).all_inner_texts()]

    def get_item_prices(self) -> list[float]:
        """Return product prices parsed as floats in current display order."""
        raw_prices = self.page.locator(self.ITEM_PRICE_SELECTOR).all_inner_texts()
        return [float(price.replace("$", "").strip()) for price in raw_prices]

    def sort_by(self, option_value: str) -> None:
        """Select a sort option (e.g. 'az', 'za', 'lohi', 'hilo')."""
        self.page.locator(self.SORT_SELECT).select_option(option_value)

    def _item_card(self, item_name: str):  # type: ignore[no-untyped-def]
        return self.page.locator(".inventory_item").filter(has_text=item_name)

    def add_item_to_cart(self, item_name: str) -> None:
        """Click 'Add to cart' inside the specified product card."""
        self._item_card(item_name).get_by_role("button", name="Add to cart").click()

    def remove_item_from_cart(self, item_name: str) -> None:
        """Click 'Remove' inside the specified product card."""
        self._item_card(item_name).get_by_role("button", name="Remove").click()

    def get_cart_badge_count(self) -> int:
        """Return the numeric cart badge count, or 0 when no badge is shown."""
        badge = self.page.locator(self.CART_BADGE)
        if badge.count() == 0:
            return 0
        return int(badge.inner_text().strip())

    def open_cart(self) -> None:
        """Navigate to the shopping cart page."""
        self.page.locator(self.CART_LINK).click()
