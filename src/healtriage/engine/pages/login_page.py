"""SauceDemo Login Page Object Model."""

from __future__ import annotations

from healtriage.engine.pages.base import BasePage


class LoginPage(BasePage):
    """Encapsulates authentication interactions on SauceDemo."""

    ERROR_BANNER = '[data-test="error"]'

    def open(self) -> LoginPage:
        """Navigate to the login route."""
        self.goto_route("login")
        return self

    def login(self, username: str, password: str) -> None:
        """Fill username/password and submit the login form."""
        self.page.get_by_placeholder("Username").fill(username)
        self.page.get_by_placeholder("Password").fill(password)
        self.page.get_by_role("button", name="Login").click()

    def is_error_visible(self) -> bool:
        """Wait briefly for the login error banner and return True when visible."""
        try:
            self.page.locator(self.ERROR_BANNER).wait_for(state="visible", timeout=5_000)
        except Exception:
            return False
        return self.page.locator(self.ERROR_BANNER).is_visible()

    def get_error_message(self) -> str:
        """Return the trimmed error banner text."""
        return self.page.locator(self.ERROR_BANNER).inner_text().strip()
