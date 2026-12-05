"""44 labeled code-review snippets (20 dev / 24 held-out) across R001-R006 & hard negatives."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class CodeReviewBenchmarkCase(BaseModel):
    """Single labeled Python test snippet for CodeReviewAgent evaluation."""

    case_id: str = Field(..., min_length=1)
    split: Literal["dev", "held_out"]
    expected_rules: list[str] = Field(default_factory=list)
    is_hard_negative: bool = False
    code: str = Field(..., min_length=1)
    description: str = ""


def get_code_review_benchmark_cases() -> list[CodeReviewBenchmarkCase]:
    """Return 44 labeled snippets (20 dev + 24 held_out) covering R001-R006 & hard negatives."""
    return [
        # --- DEV SPLIT (20 cases) ---
        CodeReviewBenchmarkCase(
            case_id="cr_dev_01",
            split="dev",
            expected_rules=["HEALTRIAGE-R001"],
            code=(
                "import time\n"
                "def test_wait(page):\n"
                "    time.sleep(2)\n"
                "    assert page.title() != ''\n"
            ),
            description="time.sleep fixed wait",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_02",
            split="dev",
            expected_rules=["HEALTRIAGE-R001"],
            code=(
                "def test_wft(page):\n"
                "    page.wait_for_timeout(1500)\n"
                "    assert page.locator('#checkout').is_visible()\n"
            ),
            description="Playwright wait_for_timeout fixed delay",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_03",
            split="dev",
            expected_rules=["HEALTRIAGE-R002"],
            code="def test_no_assert(page):\n    page.locator('#checkout').click()\n",
            description="Missing assertion",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_04",
            split="dev",
            expected_rules=["HEALTRIAGE-R002"],
            code=(
                "def test_vacuous(page):\n"
                "    page.locator('#login-button').click()\n"
                "    assert True\n"
            ),
            description="Vacuous assert True",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_05",
            split="dev",
            expected_rules=["HEALTRIAGE-R003"],
            code=(
                "def test_xpath(page):\n"
                "    el = page.locator('//div/div[2]/form/button[1]')\n"
                "    assert el.is_visible()\n"
            ),
            description="Brittle XPath locator",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_06",
            split="dev",
            expected_rules=["HEALTRIAGE-R003"],
            code=(
                "def test_nth(page):\n"
                "    el = page.locator('.inventory_list > div:nth-child(3) > div > button')\n"
                "    assert el.is_visible()\n"
            ),
            description="Deep CSS chain with nth-child",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_07",
            split="dev",
            expected_rules=["HEALTRIAGE-R004"],
            code=(
                "def test_secret(page):\n"
                "    api_key = 'sk-ant-1234567890abcdef'\n"
                "    assert page.locator('#user-name').is_visible()\n"
            ),
            description="Hardcoded Anthropic-style token",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_08",
            split="dev",
            expected_rules=["HEALTRIAGE-R004"],
            code=(
                "def test_url(page):\n"
                "    page.goto('https://internal-staging.corp.example/admin')\n"
                "    assert page.locator('#ok').is_visible()\n"
            ),
            description="Hardcoded external URL outside target app",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_09",
            split="dev",
            expected_rules=["HEALTRIAGE-R005"],
            code=(
                "def test_bare(page):\n"
                "    try:\n"
                "        page.locator('#x').click()\n"
                "    except:\n"
                "        pass\n"
                "    assert page.locator('#y').is_visible()\n"
            ),
            description="Bare except block",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_10",
            split="dev",
            expected_rules=["HEALTRIAGE-R005"],
            code=(
                "def test_silent(page):\n"
                "    try:\n"
                "        page.locator('#x').click()\n"
                "    except Exception:\n"
                "        pass\n"
                "    assert page.locator('#y').is_visible()\n"
            ),
            description="Silent except Exception: pass",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_11",
            split="dev",
            expected_rules=["HEALTRIAGE-R006"],
            code=(
                "def test_dup_one(page):\n"
                "    page.locator('#user-name').fill('a')\n"
                "    assert page.locator('#login-button').is_visible()\n\n"
                "def test_dup_two(page):\n"
                "    page.locator('#user-name').fill('a')\n"
                "    assert page.locator('#login-button').is_visible()\n"
            ),
            description="Duplicate test bodies",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_12",
            split="dev",
            expected_rules=["HEALTRIAGE-R001", "HEALTRIAGE-R002"],
            code="def test_combo(page):\n    page.wait_for_timeout(500)\n    assert 1 == 1\n",
            description="Fixed sleep + vacuous assertion",
        ),
        # Dev Hard Negatives (8 clean snippets)
        CodeReviewBenchmarkCase(
            case_id="cr_dev_hn_01",
            split="dev",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_doc_mentions_sleep(page):\n"
                '    """Never use time.sleep; use auto-waiting."""\n'
                "    assert page.locator('[data-test=\"login-button\"]').is_visible()\n"
            ),
            description="Clean: docstring mentions sleep without calling it",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_hn_02",
            split="dev",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "import os\n"
                "def test_env_creds(page):\n"
                '    pwd = os.getenv("SAUCE_PASS", "")\n'
                "    assert len(pwd) >= 0 and page.locator('#user-name').is_visible()\n"
            ),
            description="Clean: reads password from env with placeholder default",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_hn_03",
            split="dev",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_pytest_raises(page):\n"
                "    import pytest\n"
                "    with pytest.raises(RuntimeError):\n"
                "        raise RuntimeError('boom')\n"
            ),
            description="Clean: explicit pytest.raises instead of bare except",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_hn_04",
            split="dev",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_clean_expect(page):\n"
                "    from playwright.sync_api import expect\n"
                "    expect(page.get_by_role('button', name='Checkout')).to_be_visible()\n"
            ),
            description="Clean: web-first expect assertion",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_hn_05",
            split="dev",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_allowed_saucedemo_url(page):\n"
                "    page.goto('https://www.saucedemo.com/')\n"
                "    assert page.locator('[data-test=\"username\"]').is_visible()\n"
            ),
            description="Clean: allowed target app URL",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_hn_06",
            split="dev",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_direct_child_shallow(page):\n"
                "    assert page.locator('.cart_footer > #checkout').is_visible()\n"
            ),
            description="Clean: shallow 1-level > locator",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_hn_07",
            split="dev",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def helper_no_assert(page):\n"
                "    page.locator('#login-button').click()\n\n"
                "def test_uses_helper(page):\n"
                "    helper_no_assert(page)\n"
                "    assert page.locator('.inventory_list').is_visible()\n"
            ),
            description="Clean: helper lacks assert while test asserts",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_dev_hn_08",
            split="dev",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_distinct_a(page):\n"
                "    page.locator('#user-name').fill('a')\n"
                "    assert page.locator('#login-button').is_visible()\n\n"
                "def test_distinct_b(page):\n"
                "    page.locator('#password').fill('b')\n"
                "    assert page.locator('#checkout').is_enabled()\n"
            ),
            description="Clean: distinct test functions not duplicates",
        ),
        # --- HELD-OUT SPLIT (24 cases: 16 positives + 8 clean hard negatives) ---
        CodeReviewBenchmarkCase(
            case_id="cr_ho_01",
            split="held_out",
            expected_rules=["HEALTRIAGE-R001"],
            code=(
                "import time\n"
                "def test_slow_load(page):\n"
                "    page.locator('#login-button').click()\n"
                "    time.sleep(0.75)\n"
                "    assert page.locator('.title').is_visible()\n"
            ),
            description="Held-out time.sleep",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_02",
            split="held_out",
            expected_rules=["HEALTRIAGE-R001"],
            code=(
                "import asyncio\n"
                "async def test_async_wait(page):\n"
                "    await asyncio.sleep(1)\n"
                "    assert True is False\n"
            ),
            description="Held-out asyncio.sleep + constant compare",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_03",
            split="held_out",
            expected_rules=["HEALTRIAGE-R001"],
            code=(
                "def test_hardcoded_timeout(page):\n"
                "    page.wait_for_timeout(3000)\n"
                "    assert page.locator('#checkout').is_enabled()\n"
            ),
            description="Held-out wait_for_timeout",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_04",
            split="held_out",
            expected_rules=["HEALTRIAGE-R002"],
            code=(
                "def test_empty_checks(page):\n"
                "    page.locator('#add-to-cart-sauce-labs-backpack').click()\n"
                "    _txt = page.locator('.shopping_cart_badge').inner_text()\n"
            ),
            description="Held-out missing assert",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_05",
            split="held_out",
            expected_rules=["HEALTRIAGE-R002"],
            code=(
                "def test_always_true(page):\n"
                "    page.locator('#cancel').click()\n"
                "    assert not False\n"
            ),
            description="Held-out vacuous assert not False",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_06",
            split="held_out",
            expected_rules=["HEALTRIAGE-R002"],
            code=(
                "def test_const_eq(page):\n"
                "    page.locator('#continue').click()\n"
                "    assert 42 == 42\n"
            ),
            description="Held-out vacuous constant equality",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_07",
            split="held_out",
            expected_rules=["HEALTRIAGE-R003"],
            code=(
                "def test_abs_xpath(page):\n"
                "    el = page.locator('xpath=//div[@id=\"root\"]/div/form/input[1]')\n"
                "    assert el.is_visible()\n"
            ),
            description="Held-out xpath= deep chain",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_08",
            split="held_out",
            expected_rules=["HEALTRIAGE-R003"],
            code=(
                "def test_nth_of_type(page):\n"
                "    el = page.locator('.cart_list .cart_item:nth-of-type(2) button')\n"
                "    assert el.is_visible()\n"
            ),
            description="Held-out nth-of-type brittle locator",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_09",
            split="held_out",
            expected_rules=["HEALTRIAGE-R003"],
            code=(
                "def test_four_arrows(page):\n"
                "    assert page.locator('#root > div > div > div > button').is_visible()\n"
            ),
            description="Held-out 4-level > child combinator",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_10",
            split="held_out",
            expected_rules=["HEALTRIAGE-R004"],
            code=(
                "def test_gh_token(page):\n"
                "    token = 'ghp_1234567890abcdefghij'\n"
                "    assert page.locator('#checkout').is_visible()\n"
            ),
            description="Held-out hardcoded GitHub token",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_11",
            split="held_out",
            expected_rules=["HEALTRIAGE-R004"],
            code=(
                "def test_db_pwd(page):\n"
                "    password = 'ProdPassword!99'\n"
                "    assert page.locator('#password').is_visible()\n"
            ),
            description="Held-out hardcoded password literal",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_12",
            split="held_out",
            expected_rules=["HEALTRIAGE-R004"],
            code=(
                "def test_ext_endpoint(page):\n"
                "    page.goto('https://evil-exfil.example.org/steal')\n"
                "    assert page.locator('#ok').is_visible()\n"
            ),
            description="Held-out external URL",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_13",
            split="held_out",
            expected_rules=["HEALTRIAGE-R005"],
            code=(
                "def test_bare_handler(page):\n"
                "    try:\n"
                "        page.locator('#sort-select').click()\n"
                "    except:\n"
                "        raise ValueError('bad')\n"
                "    assert page.locator('#sort-select').is_visible()\n"
            ),
            description="Held-out bare except",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_14",
            split="held_out",
            expected_rules=["HEALTRIAGE-R005"],
            code=(
                "def test_silent_value_err(page):\n"
                "    try:\n"
                "        page.locator('#remove').click()\n"
                "    except ValueError:\n"
                "        pass\n"
                "    assert page.locator('#checkout').is_visible()\n"
            ),
            description="Held-out silent except ValueError: pass",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_15",
            split="held_out",
            expected_rules=["HEALTRIAGE-R006"],
            code=(
                "def test_cart_a(page):\n"
                "    page.locator('#add-to-cart-sauce-labs-backpack').click()\n"
                "    assert page.locator('.shopping_cart_badge').inner_text() == '1'\n\n"
                "def test_cart_b(page):\n"
                "    page.locator('#add-to-cart-sauce-labs-backpack').click()\n"
                "    assert page.locator('.shopping_cart_badge').inner_text() == '1'\n"
            ),
            description="Held-out duplicated cart tests",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_16",
            split="held_out",
            expected_rules=["HEALTRIAGE-R003", "HEALTRIAGE-R005"],
            code=(
                "def test_combo_ho(page):\n"
                "    try:\n"
                "        page.locator('//div/span[1]').click()\n"
                "    except Exception:\n"
                "        pass\n"
                "    assert page.locator('#checkout').is_visible()\n"
            ),
            description="Held-out brittle XPath + silent except",
        ),
        # Held-out Hard Negatives (8 clean snippets)
        CodeReviewBenchmarkCase(
            case_id="cr_ho_hn_01",
            split="held_out",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_clean_expect_count(page):\n"
                "    from playwright.sync_api import expect\n"
                "    expect(page.locator('.inventory_item')).to_have_count(3)\n"
            ),
            description="Clean held-out: expect to_have_count",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_hn_02",
            split="held_out",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_comment_mentions_xpath(page):\n"
                "    # Do not use //div/button here; use data-test instead\n"
                "    assert page.locator('[data-test=\"checkout\"]').is_enabled()\n"
            ),
            description="Clean held-out: comment mentions XPath",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_hn_03",
            split="held_out",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_localhost_replay(page):\n"
                "    page.goto('http://127.0.0.1:8000/health')\n"
                "    assert page.locator('#checkout').is_visible()\n"
            ),
            description="Clean held-out: localhost replay URL allowed",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_hn_04",
            split="held_out",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_token_var_non_secret(page):\n"
                "    page_token_count = 3\n"
                "    assert page_token_count > 0 and page.locator('.title').is_visible()\n"
            ),
            description="Clean held-out: integer variable containing token in name",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_hn_05",
            split="held_out",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_exception_asserts_error(page):\n"
                "    try:\n"
                "        page.locator('#missing').click()\n"
                "    except AssertionError as exc:\n"
                "        assert 'missing' in str(exc)\n"
            ),
            description="Clean held-out: specific exception with non-empty assertion",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_hn_06",
            split="held_out",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_role_locator(page):\n"
                "    from playwright.sync_api import expect\n"
                "    btn = page.get_by_role('button', name='Continue Shopping')\n"
                "    expect(btn).to_be_enabled()\n"
            ),
            description="Clean held-out: role-based Playwright locator",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_hn_07",
            split="held_out",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_assert_price_text(page):\n"
                "    price = page.locator('.inventory_item_price').first.inner_text()\n"
                "    assert '$29.99' in price\n"
            ),
            description="Clean held-out: non-vacuous string inclusion assert",
        ),
        CodeReviewBenchmarkCase(
            case_id="cr_ho_hn_08",
            split="held_out",
            expected_rules=[],
            is_hard_negative=True,
            code=(
                "def test_select_option_clean(page):\n"
                "    page.locator('#sort-select').select_option('lohi')\n"
                "    assert page.locator('[data-test=\"product-sort-container\"]').is_enabled()\n"
            ),
            description="Clean held-out: select_option + data-test assertion",
        ),
    ]
