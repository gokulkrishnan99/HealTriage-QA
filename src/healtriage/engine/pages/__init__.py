"""Page Object Models for HealTriage-QA target applications."""

from healtriage.engine.pages.base import BasePage
from healtriage.engine.pages.cart_page import CartPage
from healtriage.engine.pages.checkout_page import CheckoutPage
from healtriage.engine.pages.inventory_page import InventoryPage
from healtriage.engine.pages.login_page import LoginPage

__all__ = [
    "BasePage",
    "CartPage",
    "CheckoutPage",
    "InventoryPage",
    "LoginPage",
]
