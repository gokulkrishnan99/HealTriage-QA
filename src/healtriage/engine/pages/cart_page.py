"""SauceDemo Cart Page Object Model."""

from __future__ import annotations

from healtriage.engine.pages.base import BasePage


class CartPage(BasePage):
    """Encapsulates shopping cart inspection and checkout navigation."""

    CART_ITEM = ".cart_item"
    ITEM_NAME = ".inventory_item_name"

    def get_cart_item_names(self) -> list[str]:
        """Return item names currently in the cart."""
        return [t.strip() for t in self.page.locator(self.ITEM_NAME).all_inner_texts()]

    def remove_item(self, item_name: str) -> None:
        """Remove a specific item from the cart."""
        self.page.locator(self.CART_ITEM).filter(has_text=item_name).get_by_role(
            "button", name="Remove"
        ).click()

    def proceed_to_checkout(self) -> None:
        """Click the Checkout button."""
        self.page.get_by_role("button", name="Checkout").click()

    def continue_shopping(self) -> None:
        """Click Continue Shopping to return to inventory."""
        self.page.get_by_role("button", name="Continue Shopping").click()
