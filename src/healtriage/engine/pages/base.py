"""Shared BasePage providing profile-aware routing and assertions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from healtriage.models import AppProfile

if TYPE_CHECKING:
    from playwright.sync_api import Page


class BasePage:
    """Base class for Playwright Page Object Models driven by an AppProfile."""

    def __init__(self, page: Page, profile: AppProfile) -> None:
        self.page = page
        self.profile = profile

    def route_url(self, route_key: str) -> str:
        """Resolve an absolute URL for a named route in the AppProfile."""
        if route_key not in self.profile.routes:
            raise KeyError(f"Unknown route {route_key!r} for profile {self.profile.name!r}")
        base = self.profile.base_url.rstrip("/")
        path = self.profile.routes[route_key]
        if not path.startswith("/"):
            path = f"/{path}"
        return f"{base}{path}"

    def goto_route(self, route_key: str) -> None:
        """Navigate the browser to a named route."""
        self.page.goto(self.route_url(route_key), wait_until="domcontentloaded")

    @property
    def current_url(self) -> str:
        """Return the active page URL."""
        return self.page.url

    def assert_on_route(self, route_key: str) -> None:
        """Assert that the current URL ends with the configured route path."""
        expected_path = self.profile.routes[route_key]
        if expected_path == "/":
            expected_url = self.route_url(route_key).rstrip("/")
            actual_url = self.current_url.rstrip("/")
            if actual_url != expected_url:
                raise AssertionError(f"Expected URL {expected_url!r}, got {self.current_url!r}")
            return
        if not self.current_url.rstrip("/").endswith(expected_path.rstrip("/")):
            raise AssertionError(
                f"Expected URL ending with {expected_path!r}, got {self.current_url!r}"
            )
