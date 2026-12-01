"""12 NEW hard-decoy healing cases (blind-authored, separate from the 120-case suite).

Covers genuine near-identical UI traps: same container injection, identical
visible text + role, duplicated Add-to-cart buttons inside the same card/list,
and cloned inputs/buttons with swapped semantic attributes.
"""

from __future__ import annotations

from benchmarks.schemas import HealingBenchmarkCase
from sentinel.models import MutationType


def get_hard_decoy_healing_cases() -> list[HealingBenchmarkCase]:
    """Return 12 hard-decoy healing cases (never used during agent development/tuning)."""
    return [
        # 1. Identical role + text inside the EXACT same .cart_footer container
        HealingBenchmarkCase(
            case_id="hdec_01",
            split="held_out",
            page_name="cart",
            page_fixture="cart.html",
            mutation_type=MutationType.ID_RENAME,
            target_selector="#checkout",
            original_locator="#checkout",
            seed=9501,
            intended_action="click",
            expected_action_state="click_checkout",
            is_decoy=True,
            decoy_container_selector=".cart_footer",
            decoy_html=(
                '<button type="button" class="btn btn_action btn_medium" '
                'data-test="checkout-clone" id="checkout-decoy" name="checkout-decoy" '
                'data-sentinel-action="decoy_wrong">Checkout</button>'
            ),
            description="Same-container identical text/role Checkout clone",
        ),
        HealingBenchmarkCase(
            case_id="hdec_02",
            split="held_out",
            page_name="cart",
            page_fixture="cart.html",
            mutation_type=MutationType.ID_RENAME,
            target_selector="#continue-shopping",
            original_locator="#continue-shopping",
            seed=9502,
            intended_action="click",
            expected_action_state="click_continue_shopping",
            is_decoy=True,
            decoy_container_selector=".cart_footer",
            decoy_html=(
                '<button type="button" class="btn btn_secondary btn_medium" '
                'data-test="continue-shopping-clone" id="continue-shopping-decoy" '
                'data-sentinel-action="decoy_wrong">Continue Shopping</button>'
            ),
            description="Same-container identical text/role Continue Shopping clone",
        ),
        HealingBenchmarkCase(
            case_id="hdec_03",
            split="held_out",
            page_name="cart",
            page_fixture="cart.html",
            mutation_type=MutationType.CLASS_CHANGE,
            target_selector="#remove-sauce-labs-backpack",
            original_locator=".item_pricebar > button.cart_button",
            seed=9503,
            intended_action="click",
            expected_action_state="click_remove_backpack",
            is_decoy=True,
            decoy_container_selector=".item_pricebar",
            decoy_html=(
                '<button type="button" class="btn btn_secondary btn_small" '
                'data-test="remove-clone" id="remove-decoy" '
                'data-sentinel-action="decoy_wrong">Remove</button>'
            ),
            description="Same .item_pricebar identical Remove button clone",
        ),
        # 2. Duplicated Add buttons inside .inventory_list / .pricebar
        HealingBenchmarkCase(
            case_id="hdec_04",
            split="held_out",
            page_name="inventory",
            page_fixture="inventory.html",
            mutation_type=MutationType.ID_RENAME,
            target_selector="#add-to-cart-sauce-labs-backpack",
            original_locator="#add-to-cart-sauce-labs-backpack",
            seed=9504,
            intended_action="click",
            expected_action_state="click_add_backpack",
            is_decoy=True,
            decoy_container_selector=".pricebar",
            decoy_html=(
                '<button type="button" class="btn btn_primary btn_small btn_inventory" '
                'data-test="add-to-cart-clone-1" id="add-clone-1" '
                'data-sentinel-action="decoy_wrong">Add Backpack</button>'
            ),
            description="Same-pricebar duplicate Add Backpack button",
        ),
        HealingBenchmarkCase(
            case_id="hdec_05",
            split="held_out",
            page_name="inventory",
            page_fixture="inventory.html",
            mutation_type=MutationType.ATTRIBUTE_REMOVAL,
            target_selector="#add-to-cart-sauce-labs-bike-light",
            original_locator='[data-test="add-to-cart-sauce-labs-bike-light"]',
            target_attribute="data-test",
            seed=9505,
            intended_action="click",
            expected_action_state="click_add_bikelight",
            is_decoy=True,
            decoy_container_selector=".inventory_list",
            decoy_html=(
                '<button type="button" class="btn btn_primary btn_small btn_inventory" '
                'data-test="add-to-cart-sauce-labs-bike-light" id="bikelight-decoy" '
                'data-sentinel-action="decoy_wrong">Add Bike Light</button>'
            ),
            description="Swapped data-test attribute stolen by decoy in .inventory_list",
        ),
        HealingBenchmarkCase(
            case_id="hdec_06",
            split="held_out",
            page_name="inventory",
            page_fixture="inventory.html",
            mutation_type=MutationType.WRAPPER_ADDED,
            target_selector="#add-to-cart-sauce-labs-bolt-t-shirt",
            original_locator=".pricebar > #add-to-cart-sauce-labs-bolt-t-shirt",
            seed=9506,
            intended_action="click",
            expected_action_state="click_add_tshirt",
            is_decoy=True,
            decoy_container_selector=".inventory_list",
            decoy_html=(
                '<button type="button" class="btn btn_primary btn_small btn_inventory" '
                'id="tshirt-clone" name="add-tshirt-clone" '
                'data-sentinel-action="decoy_wrong">Add T-Shirt</button>'
            ),
            description="Wrapped target vs identical text clone in .inventory_list",
        ),
        # 3. Same-form cloned elements with swapped attributes
        HealingBenchmarkCase(
            case_id="hdec_07",
            split="held_out",
            page_name="login",
            page_fixture="login.html",
            mutation_type=MutationType.ATTRIBUTE_REMOVAL,
            target_selector="#user-name",
            original_locator='[data-test="username"]',
            target_attribute="data-test",
            seed=9507,
            intended_action="fill",
            action_value="standard_user",
            expected_action_state="fill_username",
            is_decoy=True,
            decoy_container_selector="#login-form",
            decoy_html=(
                '<input class="input_error form_input" placeholder="Username" type="text" '
                'data-test="username" id="username-clone" name="username-clone" '
                'data-sentinel-action="decoy_wrong" />'
            ),
            description="Cloned Username input with stolen data-test='username' inside #login-form",
        ),
        HealingBenchmarkCase(
            case_id="hdec_08",
            split="held_out",
            page_name="login",
            page_fixture="login.html",
            mutation_type=MutationType.ID_RENAME,
            target_selector="#login-button",
            original_locator="#login-button",
            seed=9508,
            intended_action="click",
            expected_action_state="click_login",
            is_decoy=True,
            decoy_container_selector="#login-form",
            decoy_html=(
                '<input type="submit" class="submit-button btn_action" '
                'data-test="login-decoy" id="login-clone" name="login-clone" value="Login" '
                'data-sentinel-action="decoy_wrong" />'
            ),
            description="Cloned submit input value='Login' inside #login-form",
        ),
        HealingBenchmarkCase(
            case_id="hdec_09",
            split="held_out",
            page_name="checkout_step_one",
            page_fixture="checkout_step_one.html",
            mutation_type=MutationType.ATTRIBUTE_REMOVAL,
            target_selector="#first-name",
            original_locator='[placeholder="First Name"]',
            target_attribute="placeholder",
            seed=9509,
            intended_action="fill",
            action_value="Gokul",
            expected_action_state="fill_first_name",
            is_decoy=True,
            decoy_container_selector="#checkout-info-form",
            decoy_html=(
                '<input class="input_error form_input" placeholder="First Name" type="text" '
                'data-test="first-name-clone" id="first-name-clone" name="first-name-clone" '
                'data-sentinel-action="decoy_wrong" />'
            ),
            description="Cloned input with stolen placeholder='First Name' in form",
        ),
        HealingBenchmarkCase(
            case_id="hdec_10",
            split="held_out",
            page_name="checkout_step_one",
            page_fixture="checkout_step_one.html",
            mutation_type=MutationType.ID_RENAME,
            target_selector="#cancel",
            original_locator="#cancel",
            seed=9510,
            intended_action="click",
            expected_action_state="click_cancel",
            is_decoy=True,
            decoy_container_selector=".checkout_buttons",
            decoy_html=(
                '<button type="button" class="btn btn_secondary back btn_medium" '
                'data-test="cancel-clone" id="cancel-clone" '
                'data-sentinel-action="decoy_wrong">Cancel</button>'
            ),
            description="Same .checkout_buttons identical Cancel button",
        ),
        HealingBenchmarkCase(
            case_id="hdec_11",
            split="held_out",
            page_name="checkout_step_one",
            page_fixture="checkout_step_one.html",
            mutation_type=MutationType.CLASS_CHANGE,
            target_selector="#continue",
            original_locator="input.btn_primary",
            seed=9511,
            intended_action="click",
            expected_action_state="click_continue",
            is_decoy=True,
            decoy_container_selector=".checkout_buttons",
            decoy_html=(
                '<input type="submit" class="submit-button btn_primary" value="Continue" '
                'id="continue-clone" name="continue-clone" data-sentinel-action="decoy_wrong" />'
            ),
            description="Cloned Continue submit button inside .checkout_buttons",
        ),
        HealingBenchmarkCase(
            case_id="hdec_12",
            split="held_out",
            page_name="checkout_step_one",
            page_fixture="checkout_step_one.html",
            mutation_type=MutationType.ATTRIBUTE_REMOVAL,
            target_selector="#postal-code",
            original_locator='[name="postalCode"]',
            target_attribute="name",
            seed=9512,
            intended_action="fill",
            action_value="600001",
            expected_action_state="fill_postal_code",
            is_decoy=True,
            decoy_container_selector="#checkout-info-form",
            decoy_html=(
                '<input class="input_error form_input" placeholder="Zip Code" type="text" '
                'name="postalCode" id="postal-clone" data-sentinel-action="decoy_wrong" />'
            ),
            description="Cloned input with stolen name='postalCode' inside checkout form",
        ),
    ]
