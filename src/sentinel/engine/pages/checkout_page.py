"""SauceDemo Checkout Page Object Model (Steps 1, 2, and Complete)."""

from __future__ import annotations

from sentinel.engine.pages.base import BasePage


class CheckoutPage(BasePage):
    """Encapsulates checkout information, overview verification, and completion."""

    ERROR_BANNER = '[data-test="error"]'
    SUMMARY_TOTAL = ".summary_total_label"
    COMPLETE_HEADER = ".complete-header"

    def fill_customer_info(self, first_name: str, last_name: str, postal_code: str) -> None:
        """Populate customer info fields on Checkout Step One."""
        self.page.get_by_placeholder("First Name").fill(first_name)
        self.page.get_by_placeholder("Last Name").fill(last_name)
        self.page.get_by_placeholder("Zip/Postal Code").fill(postal_code)

    def continue_to_overview(self) -> None:
        """Submit Step One form to proceed to Checkout Step Two."""
        self.page.get_by_role("button", name="Continue").click()

    def get_error_message(self) -> str:
        """Return trimmed validation error text on Step One."""
        return self.page.locator(self.ERROR_BANNER).inner_text().strip()

    def get_summary_total(self) -> str:
        """Return the summary total text on Checkout Overview."""
        return self.page.locator(self.SUMMARY_TOTAL).inner_text().strip()

    def finish_checkout(self) -> None:
        """Click Finish on Checkout Overview to complete the order."""
        self.page.get_by_role("button", name="Finish").click()

    def get_confirmation_header(self) -> str:
        """Return confirmation heading text on Checkout Complete."""
        return self.page.locator(self.COMPLETE_HEADER).inner_text().strip()

    def is_order_complete(self) -> bool:
        """Return True if the order completion confirmation header is visible."""
        return self.page.locator(self.COMPLETE_HEADER).is_visible()
