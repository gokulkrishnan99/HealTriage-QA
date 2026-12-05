"""Deterministic DOM-level fault injection builds for generated-test mutation checks.

NOTE: These buggy builds inject DOM-level UI faults (wrong prices, missing error
banners, disabled CTAs, wrong cart badge counts, missing cart rows, broken sort
controls) into offline HTML snapshots. They do NOT test backend/business-logic bugs
such as server-side pricing calculations or database persistence.
"""

from __future__ import annotations

import re
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field


class BuggyBuildKind(StrEnum):
    """Supported deterministic DOM-level mutant variants."""

    WRONG_PRICE = "wrong_price"
    MISSING_ERROR_MESSAGE = "missing_error_message"
    DISABLED_BUTTON = "disabled_button"
    WRONG_BADGE_COUNT = "wrong_badge_count"
    MISSING_CART_ITEM = "missing_cart_item"
    BROKEN_SORT_SELECT = "broken_sort_select"
    WRONG_HEADING_TEXT = "wrong_heading_text"
    MISSING_POSTAL_INPUT = "missing_postal_input"


class BuggyBuildVariant(BaseModel):
    """Definition of a single DOM-level buggy build mutant."""

    mutant_id: str = Field(..., min_length=1)
    kind: BuggyBuildKind
    page_fixture: str = Field(..., min_length=1)
    description: str = Field(..., min_length=1)


BUILTIN_BUGGY_BUILDS: dict[str, BuggyBuildVariant] = {
    "mutant_login_disabled_btn": BuggyBuildVariant(
        mutant_id="mutant_login_disabled_btn",
        kind=BuggyBuildKind.DISABLED_BUTTON,
        page_fixture="login.html",
        description="Login submit button renders disabled so valid credentials cannot submit",
    ),
    "mutant_login_missing_username": BuggyBuildVariant(
        mutant_id="mutant_login_missing_username",
        kind=BuggyBuildKind.MISSING_ERROR_MESSAGE,
        page_fixture="login.html",
        description="Error container removed / help action stripped on login page",
    ),
    "mutant_inv_wrong_price": BuggyBuildVariant(
        mutant_id="mutant_inv_wrong_price",
        kind=BuggyBuildKind.WRONG_PRICE,
        page_fixture="inventory.html",
        description="Sauce Labs Backpack price mutates from $29.99 to $0.00",
    ),
    "mutant_inv_wrong_badge": BuggyBuildVariant(
        mutant_id="mutant_inv_wrong_badge",
        kind=BuggyBuildKind.WRONG_BADGE_COUNT,
        page_fixture="inventory.html",
        description="Shopping cart badge incorrectly displays 99 instead of 1",
    ),
    "mutant_inv_broken_sort": BuggyBuildVariant(
        mutant_id="mutant_inv_broken_sort",
        kind=BuggyBuildKind.BROKEN_SORT_SELECT,
        page_fixture="inventory.html",
        description="Sort dropdown becomes disabled or loses expected options",
    ),
    "mutant_cart_wrong_price": BuggyBuildVariant(
        mutant_id="mutant_cart_wrong_price",
        kind=BuggyBuildKind.WRONG_PRICE,
        page_fixture="cart.html",
        description="Cart item price shows $999.99 instead of $29.99",
    ),
    "mutant_cart_disabled_checkout": BuggyBuildVariant(
        mutant_id="mutant_cart_disabled_checkout",
        kind=BuggyBuildKind.DISABLED_BUTTON,
        page_fixture="cart.html",
        description="Cart Checkout CTA is disabled on a non-empty cart",
    ),
    "mutant_cart_missing_item": BuggyBuildVariant(
        mutant_id="mutant_cart_missing_item",
        kind=BuggyBuildKind.MISSING_CART_ITEM,
        page_fixture="cart.html",
        description="Cart item label silently disappears from cart_list",
    ),
    "mutant_chk_disabled_continue": BuggyBuildVariant(
        mutant_id="mutant_chk_disabled_continue",
        kind=BuggyBuildKind.DISABLED_BUTTON,
        page_fixture="checkout_step_one.html",
        description="Checkout Continue button renders disabled",
    ),
    "mutant_chk_missing_postal": BuggyBuildVariant(
        mutant_id="mutant_chk_missing_postal",
        kind=BuggyBuildKind.MISSING_POSTAL_INPUT,
        page_fixture="checkout_step_one.html",
        description="Postal code input field removed from checkout step one form",
    ),
    "mutant_inv_wrong_heading": BuggyBuildVariant(
        mutant_id="mutant_inv_wrong_heading",
        kind=BuggyBuildKind.WRONG_HEADING_TEXT,
        page_fixture="inventory.html",
        description="Products page title renders 'Error: Unavailable' instead of 'Products'",
    ),
}


def apply_buggy_build(html: str, variant: BuggyBuildVariant) -> str:
    """Apply a deterministic DOM-level fault to clean replay HTML."""
    kind = variant.kind
    if kind == BuggyBuildKind.WRONG_PRICE:
        if variant.page_fixture == "cart.html":
            return html.replace("$29.99", "$999.99", 1)
        return html.replace("$29.99", "$0.00", 1)

    if kind == BuggyBuildKind.DISABLED_BUTTON:
        if variant.page_fixture == "login.html":
            return html.replace('id="login-button"', 'id="login-button" disabled="disabled"', 1)
        if variant.page_fixture == "cart.html":
            return html.replace('id="checkout"', 'id="checkout" disabled="disabled"', 1)
        return html.replace('id="continue"', 'id="continue" disabled="disabled"', 1)

    if kind == BuggyBuildKind.WRONG_BADGE_COUNT:
        return re.sub(
            r'(<span class="shopping_cart_badge">)[^<]*(</span>)',
            r"\g<1>99\g<2>",
            html,
            count=1,
        )

    if kind == BuggyBuildKind.MISSING_ERROR_MESSAGE:
        return html.replace(
            '<div class="error-message-container"></div>',
            '<div class="legacy-blank-box" data-bug="no-error-slot"></div>',
            1,
        ).replace(
            'data-test="login-help"',
            'data-test="login-help-broken" hidden',
            1,
        )

    if kind == BuggyBuildKind.MISSING_CART_ITEM:
        return html.replace("Sauce Labs Backpack", "MISSING_PRODUCT_ERROR", 1)

    if kind == BuggyBuildKind.BROKEN_SORT_SELECT:
        return html.replace('id="sort-select"', 'id="sort-select" disabled="disabled"', 1).replace(
            '<option value="lohi">Price (low to high)</option>',
            "",
            1,
        )

    if kind == BuggyBuildKind.WRONG_HEADING_TEXT:
        return html.replace(
            '<span class="title">Products</span>',
            '<span class="title">Error: Catalog Unavailable</span>',
            1,
        )

    if kind == BuggyBuildKind.MISSING_POSTAL_INPUT:
        return re.sub(
            r'<input[^>]*id="postal-code"[^>]*/>',
            "<!-- postal input omitted by regression -->",
            html,
            count=1,
        )

    return html


def build_clean_and_mutant_pages(
    pages_dir: Path,
    page_fixture: str,
    mutant_ids: list[str],
) -> tuple[str, dict[str, str]]:
    """Load clean HTML fixture and render all requested DOM-level mutant HTMLs."""
    clean_path = pages_dir / page_fixture
    clean_html = clean_path.read_text(encoding="utf-8")
    mutants: dict[str, str] = {}
    for mid in mutant_ids:
        variant = BUILTIN_BUGGY_BUILDS.get(mid)
        if variant is None or variant.page_fixture != page_fixture:
            continue
        mutants[mid] = apply_buggy_build(clean_html, variant)
    return clean_html, mutants
