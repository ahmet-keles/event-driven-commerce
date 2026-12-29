import re
import uuid
from urllib.parse import unquote

import pytest
from playwright.sync_api import expect
from test_storefront import (
    add_button,
    alert,
    choose_mugs_and_notebook,
    expect_choice_kept,
    in_catalog,
    order_in_address,
    order_until_the_end,
    products,
    status,
    submit_button,
)

EMAIL = "ada@example.com"
OTHER_EMAIL = "grace@example.com"
PASSWORD = "violet kettle on the roof"
WRONG_PASSWORD = "purple kettle on the roof"
ACCOUNT_CREATED = "Account created. Log in to continue."


def header_button(page, name):
    return page.get_by_role("banner").get_by_role("button", name=name, exact=True)


def field(page, label):
    return page.get_by_label(label, exact=True).filter(visible=True)


def visible_text(page, text):
    return page.get_by_text(text, exact=True).filter(visible=True).first


def fill_form(page, button, email, password):
    header_button(page, button).click()
    field(page, "Email").fill(email)
    field(page, "Password").fill(password)
    field(page, "Password").press("Enter")


def sign_up(page, email=EMAIL, password=PASSWORD):
    fill_form(page, "Sign up", email, password)


def log_in(page, email=EMAIL, password=PASSWORD):
    fill_form(page, "Log in", email, password)


def expect_guest(page):
    expect(header_button(page, "Log in")).to_be_visible()
    expect(header_button(page, "Sign up")).to_be_visible()
    expect(header_button(page, "Your orders")).to_be_hidden()
    expect(header_button(page, "Log out")).to_be_hidden()


def expect_logged_in(page, email=EMAIL):
    expect(page.get_by_role("banner")).to_contain_text(email, use_inner_text=True)
    expect(header_button(page, "Your orders")).to_be_visible()
    expect(header_button(page, "Log out")).to_be_visible()
    expect(header_button(page, "Log in")).to_be_hidden()
    expect(header_button(page, "Sign up")).to_be_hidden()


def order_links(page):
    return page.get_by_role("listitem").locator('a[href*="?order="]')


def listed_order(page, order_id):
    link = page.locator(f'a[href$="?order={order_id}"]')
    return page.get_by_role("listitem").filter(has=link)


@pytest.mark.parametrize(
    ("button", "password_kind"),
    [("Sign up", "new-password"), ("Log in", "current-password")],
)
def test_form_hides_the_password_and_works_with_password_managers(
    page, shop, button, password_kind
):
    page.goto("/")
    header_button(page, button).click()
    expect(field(page, "Email")).to_have_attribute("autocomplete", re.compile("^(email|username)$"))
    expect(field(page, "Password")).to_have_attribute("autocomplete", password_kind)
    expect(field(page, "Password")).to_have_attribute("type", "password")


def test_sign_up_asks_to_log_in(page, shop):
    page.goto("/")
    expect_guest(page)
    sign_up(page)
    expect(visible_text(page, ACCOUNT_CREATED)).to_be_visible()
    expect_guest(page)
    assert [call["body"] for call in shop.called("sign_up")] == [
        {"email": EMAIL, "password": PASSWORD}
    ]
    assert shop.count("log_in") == 0


def test_log_in_shows_the_email_also_after_a_reload(page, shop):
    shop.add_account(EMAIL, PASSWORD)
    page.goto("/")
    log_in(page)
    expect_logged_in(page)
    page.reload()
    expect_logged_in(page)


def test_wrong_password_shows_an_error(page, shop):
    shop.add_account(EMAIL, PASSWORD)
    page.goto("/")
    log_in(page, password=WRONG_PASSWORD)
    expect(alert(page)).to_have_text("Email or password is wrong.")
    expect_guest(page)


def test_too_many_tries_shows_how_long_to_wait(page, shop):
    shop.add_account(EMAIL, PASSWORD)
    shop.fail("log_in", (429, "too_many_attempts"))
    page.goto("/")
    log_in(page)
    expect(alert(page)).to_have_text("Too many tries. Wait 15 minutes and try again.")
    expect_guest(page)


def test_taken_email_shows_an_error(page, shop):
    shop.add_account(EMAIL, PASSWORD)
    page.goto("/")
    sign_up(page)
    expect(alert(page)).to_have_text("This email already has an account.")


@pytest.mark.parametrize("character", ["a", "🔑"])
def test_short_password_shows_a_hint_and_sends_nothing(page, shop, character):
    page.goto("/")
    sign_up(page, password=character * 14)
    expect(visible_text(page, "Use at least 15 characters.")).to_be_visible()
    page.wait_for_timeout(300)
    assert shop.count("sign_up") == 0

    field(page, "Password").fill(character * 15)
    field(page, "Password").press("Enter")
    expect(visible_text(page, ACCOUNT_CREATED)).to_be_visible()


def test_log_out_goes_back_to_guest_and_removes_the_orders(page, shop):
    shop.add_account(EMAIL, PASSWORD)
    shop.submitted_order(owner=EMAIL)
    page.goto("/")
    log_in(page)
    header_button(page, "Your orders").click()
    expect(order_links(page)).to_have_count(1)
    header_button(page, "Log out").click()
    expect_guest(page)
    expect(order_links(page)).to_have_count(0)
    assert EMAIL not in page.content()
    assert shop.logged_in is None


def test_your_orders_shows_status_total_and_link(page, shop):
    shop.add_account(EMAIL, PASSWORD)
    shop.add_account(OTHER_EMAIL)
    shop.report("CONFIRMED", "COMPLETED")
    older = shop.submitted_order("Coffee mug", 2, owner=EMAIL)
    shop.submitted_order("Eraser", 1, owner=OTHER_EMAIL)
    newer = shop.submitted_order("Notebook", 1, owner=EMAIL)
    shop.orders[newer].update(status="CANCELLED", paymentStatus="FAILED")
    page.goto("/")
    log_in(page)
    header_button(page, "Your orders").click()
    expect(order_links(page)).to_have_count(2)
    expect(order_links(page).nth(0)).to_have_attribute("href", re.compile(f"{newer}$"))
    expect(order_links(page).nth(1)).to_have_attribute("href", re.compile(f"{older}$"))
    expect(listed_order(page, newer)).to_contain_text("Cancelled: payment declined")
    expect(listed_order(page, newer)).to_contain_text("7.95 USD")
    expect(listed_order(page, older)).to_contain_text("Paid")
    expect(listed_order(page, older)).to_contain_text("25.00 USD")
    order_links(page).nth(1).click()
    expect(status(page, "Paid")).to_be_visible()
    assert order_in_address(page) == older


def test_your_orders_without_an_order_says_so(page, shop):
    shop.add_account(EMAIL, PASSWORD)
    page.goto("/")
    log_in(page)
    header_button(page, "Your orders").click()
    expect(visible_text(page, "No orders yet.")).to_be_visible()


def test_products_chosen_before_login_are_kept(page, shop):
    shop.add_account(EMAIL, PASSWORD)
    choose_mugs_and_notebook(page)
    log_in(page)
    expect_logged_in(page)
    expect_choice_kept(page)


def test_order_placed_while_logged_in_is_in_your_orders(page, shop):
    shop.add_account(EMAIL, PASSWORD)
    shop.report("CONFIRMED", "COMPLETED")
    page.goto("/")
    log_in(page)
    expect_logged_in(page)
    add_button(page, "Coffee mug").click()
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()
    order_id = order_in_address(page)
    header_button(page, "Your orders").click()
    expect(listed_order(page, order_id)).to_contain_text("12.50 USD")


@pytest.mark.parametrize("visitor", [None, EMAIL])
def test_another_customers_order_is_not_found(page, shop, visitor):
    shop.add_account(EMAIL, PASSWORD)
    shop.add_account(OTHER_EMAIL)
    shop.logged_in = visitor
    page.goto(f"/?order={shop.submitted_order(owner=OTHER_EMAIL)}")
    if visitor:
        expect_logged_in(page, visitor)
    else:
        expect_guest(page)
    expect(alert(page)).to_contain_text("Order not found")
    expect(page.get_by_text("25.00 USD")).to_have_count(0)


def test_guest_orders_without_a_login_step(page, shop):
    shop.report("CONFIRMED", "COMPLETED")
    choose_mugs_and_notebook(page)
    expect_guest(page)
    expect(field(page, "Password")).to_have_count(0)
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()
    expect(field(page, "Password")).to_have_count(0)
    expect_guest(page)


def test_email_and_password_are_never_in_the_address_or_browser_storage(page, shop):
    addresses = []
    page.on("request", lambda request: addresses.append(request.url))
    page.on("framenavigated", lambda frame: addresses.append(frame.url))
    stored = []

    def look():
        addresses.append(page.url)
        stored.append(
            page.evaluate("() => JSON.stringify([{...localStorage}, {...sessionStorage}])")
        )

    shop.report("CONFIRMED", "COMPLETED")
    page.goto("/")
    sign_up(page)
    expect(visible_text(page, ACCOUNT_CREATED)).to_be_visible()
    look()
    log_in(page, password=WRONG_PASSWORD)
    expect(alert(page)).to_have_text("Email or password is wrong.")
    look()
    log_in(page)
    expect_logged_in(page)
    look()
    header_button(page, "Your orders").click()
    expect(visible_text(page, "No orders yet.")).to_be_visible()
    look()
    header_button(page, "Log out").click()
    expect_guest(page)
    look()

    seen = unquote(" ".join(addresses + stored)).replace("+", " ")
    assert "/api/session" in seen
    for secret in (EMAIL, PASSWORD, WRONG_PASSWORD):
        assert secret not in seen


@pytest.mark.parametrize("fault", ["down", "bad_gateway", "no answer"])
def test_guest_can_order_when_the_session_check_fails(page, shop, fault):
    shop.report("CONFIRMED", "COMPLETED")
    if fault == "no answer":
        shop.hold("session")
    else:
        shop.always_fail("session", fault)
    choose_mugs_and_notebook(page)
    assert shop.count("session") >= 1
    expect(products(page)).to_have_count(4)
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()


@pytest.mark.running_shop
def test_real_customer_signs_up_logs_in_orders_and_logs_out(page):
    email = f"customer-{uuid.uuid4()}@example.com"
    page.goto("/")
    sign_up(page, email)
    expect(visible_text(page, ACCOUNT_CREATED)).to_be_visible()
    log_in(page, email)
    expect_logged_in(page, email)
    [cookie] = page.context.cookies()
    assert (cookie["httpOnly"], cookie["sameSite"]) == (True, "Strict")
    assert cookie["secure"] is False

    add_button(page, in_catalog("Dotted notebook")["name"]).click()
    order_id = order_until_the_end(page, "Paid")["id"]
    header_button(page, "Your orders").click()
    expect(listed_order(page, order_id)).to_contain_text("7.95 USD")

    header_button(page, "Log out").click()
    expect_guest(page)
    page.context.add_cookies([cookie])
    assert page.request.get("/api/session").json() == {"email": None}
    assert page.request.get(f"/api/orders/{order_id}").status == 404
