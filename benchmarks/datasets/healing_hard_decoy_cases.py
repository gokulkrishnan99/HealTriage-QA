"""Blind-authored hard-decoy healing cases (separate from the 120-case suite).

Includes:
- ``get_original_valid_hard_decoy_cases()``: the 7 valid cases from the initial 12-case batch
  (excluding the 5 invalid cases ``hdec_05, 07, 09, 11, 12`` whose decoys stole the original
  selector so the original locator never broke).
- ``get_replacement_hard_decoy_cases()``: 10 blind-authored replacement hard-decoy cases where
  decoys never match ``original_locator`` so all 10 pass mutation sanity.
- ``get_hard_decoy_healing_cases()``: combined 17 valid hard-decoy cases (``7 + 10``).
"""

from __future__ import annotations

from benchmarks.schemas import HealingBenchmarkCase
from healtriage.models import MutationType


def get_original_valid_hard_decoy_cases() -> list[HealingBenchmarkCase]:
    """Return only the 7 valid cases from the initial 12-case hard-decoy batch."""
    excluded = {"hdec_05", "hdec_07", "hdec_09", "hdec_11", "hdec_12"}
    return [c for c in _get_initial_12_hard_decoy_cases() if c.case_id not in excluded]


def _get_initial_12_hard_decoy_cases() -> list[HealingBenchmarkCase]:
    """Initial 12-case batch (kept for auditability; 5 failed mutation sanity)."""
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
                'data-healtriage-action="decoy_wrong">Checkout</button>'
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
                'data-healtriage-action="decoy_wrong">Continue Shopping</button>'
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
                'data-healtriage-action="decoy_wrong">Remove</button>'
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
                'data-healtriage-action="decoy_wrong">Add Backpack</button>'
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
                'data-healtriage-action="decoy_wrong">Add Bike Light</button>'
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
                'data-healtriage-action="decoy_wrong">Add T-Shirt</button>'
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
                'data-healtriage-action="decoy_wrong" />'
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
                'data-healtriage-action="decoy_wrong" />'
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
                'data-healtriage-action="decoy_wrong" />'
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
                'data-healtriage-action="decoy_wrong">Cancel</button>'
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
                'id="continue-clone" name="continue-clone" data-healtriage-action="decoy_wrong" />'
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
                'name="postalCode" id="postal-clone" data-healtriage-action="decoy_wrong" />'
            ),
            description="Cloned input with stolen name='postalCode' inside checkout form",
        ),
    ]


def get_replacement_hard_decoy_cases() -> list[HealingBenchmarkCase]:
    """10 blind-authored replacement hard-decoy cases guaranteed to break original_locator."""
    return [
        HealingBenchmarkCase(
            case_id="hdec_r01",
            split="held_out",
            page_name="login",
            page_fixture="login.html",
            mutation_type=MutationType.ID_RENAME,
            target_selector="#user-name",
            original_locator="#user-name",
            seed=9601,
            intended_action="fill",
            action_value="standard_user",
            expected_action_state="fill_username",
            is_decoy=True,
            decoy_container_selector="#login-form",
            decoy_html=(
                '<input class="input_error form_input" placeholder="Username" type="text" '
                'data-test="username-clone" id="user-name-clone" name="user-name-clone" '
                'data-healtriage-action="decoy_wrong" />'
            ),
            description="Same-form cloned Username input without stealing original #user-name",
        ),
        HealingBenchmarkCase(
            case_id="hdec_r02",
            split="held_out",
            page_name="login",
            page_fixture="login.html",
            mutation_type=MutationType.ATTRIBUTE_REMOVAL,
            target_selector="#password",
            original_locator='[data-test="password"]',
            target_attribute="data-test",
            seed=9602,
            intended_action="fill",
            action_value="secret_sauce",
            expected_action_state="fill_password",
            is_decoy=True,
            decoy_container_selector="#login-form",
            decoy_html=(
                '<input class="input_error form_input" placeholder="Password" type="password" '
                'data-test="password-clone" id="password-clone" name="password-clone" '
                'data-healtriage-action="decoy_wrong" />'
            ),
            description="Same-form cloned Password input with sibling data-test",
        ),
        HealingBenchmarkCase(
            case_id="hdec_r03",
            split="held_out",
            page_name="login",
            page_fixture="login.html",
            mutation_type=MutationType.TEXT_CHANGE,
            target_selector="#login-help-btn",
            original_locator="button:has-text('Help')",
            replacement_text="Support",
            seed=9603,
            intended_action="click",
            expected_action_state="click_login_help",
            is_decoy=True,
            decoy_container_selector="#login-form",
            decoy_html=(
                '<button type="button" class="btn_secondary help_btn" '
                'data-test="login-help-clone" id="login-help-clone" '
                'data-healtriage-action="decoy_wrong">Support</button>'
            ),
            description="Same-form clone matching the NEW button text ('Support')",
        ),
        HealingBenchmarkCase(
            case_id="hdec_r04",
            split="held_out",
            page_name="inventory",
            page_fixture="inventory.html",
            mutation_type=MutationType.ID_RENAME,
            target_selector="#add-to-cart-sauce-labs-bike-light",
            original_locator="#add-to-cart-sauce-labs-bike-light",
            seed=9604,
            intended_action="click",
            expected_action_state="click_add_bikelight",
            is_decoy=True,
            decoy_container_selector=".inventory_list",
            decoy_html=(
                '<button type="button" class="btn btn_primary btn_small btn_inventory" '
                'data-test="add-bikelight-clone" id="add-bikelight-clone" '
                'data-healtriage-action="decoy_wrong">Add Bike Light</button>'
            ),
            description="Inventory list duplicate Add Bike Light button with identical text",
        ),
        HealingBenchmarkCase(
            case_id="hdec_r05",
            split="held_out",
            page_name="inventory",
            page_fixture="inventory.html",
            mutation_type=MutationType.ATTRIBUTE_REMOVAL,
            target_selector="#add-to-cart-sauce-labs-bolt-t-shirt",
            original_locator='[data-test="add-to-cart-sauce-labs-bolt-t-shirt"]',
            target_attribute="data-test",
            seed=9605,
            intended_action="click",
            expected_action_state="click_add_tshirt",
            is_decoy=True,
            decoy_container_selector=".inventory_list",
            decoy_html=(
                '<button type="button" class="btn btn_primary btn_small btn_inventory" '
                'data-test="tshirt-clone" id="tshirt-clone-r05" '
                'data-healtriage-action="decoy_wrong">Add T-Shirt</button>'
            ),
            description="Inventory list duplicate Add T-Shirt button on attribute removal",
        ),
        HealingBenchmarkCase(
            case_id="hdec_r06",
            split="held_out",
            page_name="inventory",
            page_fixture="inventory.html",
            mutation_type=MutationType.CLASS_CHANGE,
            target_selector="#sort-select",
            original_locator="select.product_sort_container",
            seed=9606,
            intended_action="select_option",
            action_value="za",
            expected_action_state="select_sort",
            is_decoy=True,
            decoy_container_selector=".header_secondary_container",
            decoy_html=(
                '<select class="sort_dropdown_alt" id="sort-select-clone" '
                'data-test="sort-clone" data-healtriage-action="decoy_wrong">'
                '<option value="az">Name (A to Z)</option>'
                '<option value="za">Name (Z to A)</option></select>'
            ),
            description="Duplicate sort select in .header_secondary_container on class change",
        ),
        HealingBenchmarkCase(
            case_id="hdec_r07",
            split="held_out",
            page_name="inventory",
            page_fixture="inventory.html",
            mutation_type=MutationType.ELEMENT_MOVED,
            target_selector="#react-burger-menu-btn",
            original_locator=".primary_header > #react-burger-menu-btn",
            seed=9607,
            intended_action="click",
            expected_action_state="click_menu",
            is_decoy=True,
            decoy_container_selector=".primary_header",
            decoy_html=(
                '<button type="button" id="menu-btn-clone" data-test="menu-clone" '
                'data-healtriage-action="decoy_wrong">Open Menu</button>'
            ),
            description="Moved burger menu button vs identical Open Menu clone in header",
        ),
        HealingBenchmarkCase(
            case_id="hdec_r08",
            split="held_out",
            page_name="cart",
            page_fixture="cart.html",
            mutation_type=MutationType.WRAPPER_ADDED,
            target_selector="#remove-sauce-labs-backpack",
            original_locator=".item_pricebar > #remove-sauce-labs-backpack",
            seed=9608,
            intended_action="click",
            expected_action_state="click_remove_backpack",
            is_decoy=True,
            decoy_container_selector=".cart_list",
            decoy_html=(
                '<button type="button" class="btn btn_secondary btn_small cart_button" '
                'data-test="remove-clone-r08" id="remove-clone-r08" '
                'data-healtriage-action="decoy_wrong">Remove</button>'
            ),
            description="Wrapped Remove button vs identical Remove clone in .cart_list",
        ),
        HealingBenchmarkCase(
            case_id="hdec_r09",
            split="held_out",
            page_name="checkout_step_one",
            page_fixture="checkout_step_one.html",
            mutation_type=MutationType.ID_RENAME,
            target_selector="#last-name",
            original_locator="#last-name",
            seed=9609,
            intended_action="fill",
            action_value="Krishnan",
            expected_action_state="fill_last_name",
            is_decoy=True,
            decoy_container_selector=".checkout_info",
            decoy_html=(
                '<input class="input_error form_input" placeholder="Last Name" type="text" '
                'data-test="lastName-clone" id="last-name-clone" name="lastName-clone" '
                'data-healtriage-action="decoy_wrong" />'
            ),
            description="Cloned Last Name input in .checkout_info on ID rename",
        ),
        HealingBenchmarkCase(
            case_id="hdec_r10",
            split="held_out",
            page_name="checkout_step_one",
            page_fixture="checkout_step_one.html",
            mutation_type=MutationType.ATTRIBUTE_REMOVAL,
            target_selector="#continue",
            original_locator='[data-test="continue"]',
            target_attribute="data-test",
            seed=9610,
            intended_action="click",
            expected_action_state="click_continue",
            is_decoy=True,
            decoy_container_selector=".checkout_buttons",
            decoy_html=(
                '<input type="submit" class="submit-button btn btn_primary cart_button btn_action" '
                'data-test="continue-clone" id="continue-clone-r10" value="Continue" '
                'data-healtriage-action="decoy_wrong" />'
            ),
            description="Cloned Continue submit button inside .checkout_buttons",
        ),
    ]


def get_hard_decoy_healing_cases() -> list[HealingBenchmarkCase]:
    """Return combined 17 valid hard-decoy cases (7 original valid + 10 replacements)."""
    return [*get_original_valid_hard_decoy_cases(), *get_replacement_hard_decoy_cases()]
