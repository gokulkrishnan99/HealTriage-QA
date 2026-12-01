"""Page Object Models for SentinelAI-QA target applications."""

from sentinel.engine.pages.base import BasePage
from sentinel.engine.pages.cart_page import CartPage
from sentinel.engine.pages.checkout_page import CheckoutPage
from sentinel.engine.pages.inventory_page import InventoryPage
from sentinel.engine.pages.login_page import LoginPage

__all__ = [
    "BasePage",
    "CartPage",
    "CheckoutPage",
    "InventoryPage",
    "LoginPage",
]
