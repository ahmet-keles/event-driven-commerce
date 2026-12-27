import csv
import json
import re
from decimal import Decimal
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

LOAD_COMMAND = "docker compose run --rm load-products"
CATALOG = Path(__file__).resolve().parents[2] / "data" / "catalog.csv"
STILL_WORKING = "This is taking longer than usual"
WHOLE_NUMBER = "Enter a whole number of 1 or more"
CONFLICT = (409, "concurrent_modification")
ENDS = [
    ("CONFIRMED", "COMPLETED", "Paid"),
    ("CONFIRMED", "NOT_REQUIRED", "Paid: free order"),
    ("CANCELLED", "FAILED", "Cancelled: payment declined"),
    ("CANCELLED", "NOT_STARTED", "Cancelled: out of stock"),
]


def products(page):
    return page.get_by_role("list", name="Products", exact=True).get_by_role("listitem")


def add_button(page, name):
    return page.get_by_role("button", name=f"Add {name} to order", exact=True)


def order_region(page):
    return page.get_by_role("region", name="Your order", exact=True)


def quantity(page, name):
    return order_region(page).get_by_role("spinbutton", name=f"Quantity of {name}", exact=True)


def remove_button(page, name):
    return order_region(page).get_by_role("button", name=f"Remove {name}", exact=True)


def submit_button(page):
    return page.get_by_role("button", name="Submit order", exact=True)


def check_again(page):
    return page.get_by_role("button", name="Check again", exact=True)


def alert(page):
    return page.get_by_role("alert").filter(has_text=re.compile(r"\S"))


def status(page, text):
    return page.get_by_role("status").filter(has_text=re.compile(rf"^\s*{re.escape(text)}\s*$"))


def change_quantity(page, name, value):
    quantity(page, name).fill(str(value))
    quantity(page, name).press("Tab")


def expect_total(page, amount):
    expect(order_region(page).get_by_text(f"Total: {amount}", exact=True)).to_be_visible()


def expect_amount(page, amount):
    expect(page.get_by_text(amount).filter(visible=True).first).to_be_visible()


def expect_price(page, name, price):
    item = products(page).filter(has=add_button(page, name))
    expect(item).to_contain_text(name, use_inner_text=True)
    price_alone = re.compile(rf"(?<![\d.,]){re.escape(price)}(?!\w)")
    expect(item).to_contain_text(price_alone, use_inner_text=True)


def order_in_address(page):
    return parse_qs(urlsplit(page.url).query).get("order", [None])[0]


def choose_mugs_and_notebook(page):
    page.goto("/")
    add_button(page, "Coffee mug").click()
    change_quantity(page, "Coffee mug", 2)
    add_button(page, "Notebook").click()
    expect_total(page, "32.95 USD")


def expect_choice_kept(page):
    expect(quantity(page, "Coffee mug")).to_have_value("2")
    expect(quantity(page, "Notebook")).to_have_value("1")
    expect_total(page, "32.95 USD")


def test_empty_shop_shows_the_load_command(page, shop):
    shop.products = []
    page.goto("/")
    expect(page.get_by_text("This shop has no products yet")).to_be_visible()
    expect(page.locator("code")).to_have_text(LOAD_COMMAND)
    expect(products(page)).to_have_count(0)
    expect(alert(page)).to_have_count(0)


def test_products_are_listed_with_name_and_price(page, shop):
    page.goto("/")
    expect(products(page)).to_have_count(4)
    expect_price(page, "Coffee mug", "12.50 USD")
    expect_price(page, "Eraser", "0.10 USD")
    expect_price(page, "Notebook", "7.95 USD")
    expect_price(page, "Paris map", "5.00 EUR")
    expect(page.get_by_text("This shop has no products yet")).to_be_hidden()


def test_order_follows_add_change_and_remove(page, shop):
    page.goto("/")
    expect(submit_button(page)).to_be_disabled()
    add_button(page, "Coffee mug").click()
    expect(quantity(page, "Coffee mug")).to_have_value("1")
    expect_total(page, "12.50 USD")
    expect(submit_button(page)).to_be_enabled()
    add_button(page, "Coffee mug").click()
    expect(quantity(page, "Coffee mug")).to_have_value("2")
    expect_total(page, "25.00 USD")
    add_button(page, "Notebook").click()
    expect_total(page, "32.95 USD")
    change_quantity(page, "Coffee mug", 5)
    expect_total(page, "70.45 USD")
    remove_button(page, "Coffee mug").click()
    expect(quantity(page, "Coffee mug")).to_have_count(0)
    expect_total(page, "7.95 USD")
    remove_button(page, "Notebook").click()
    expect(submit_button(page)).to_be_disabled()
    assert shop.writes() == []


@pytest.mark.parametrize(
    ("price", "count", "total"),
    [
        ("0.10", 3, "0.30"),
        ("19.99", 3, "59.97"),
        ("1.15", 100, "115.00"),
        ("9999.99", 999, "9989990.01"),
    ],
)
def test_total_is_exact(page, shop, price, count, total):
    shop.products[0]["price"] = price
    page.goto("/")
    add_button(page, "Coffee mug").click()
    change_quantity(page, "Coffee mug", count)
    expect_total(page, f"{total} USD")


@pytest.mark.parametrize("wrong", ["0", "", "1.5"])
def test_wrong_quantity_shows_a_hint_and_sends_nothing(page, shop, wrong):
    shop.report("CONFIRMED", "COMPLETED")
    choose_mugs_and_notebook(page)
    change_quantity(page, "Coffee mug", wrong)
    expect(order_region(page).get_by_text(WHOLE_NUMBER, exact=True)).to_be_visible()
    expect(quantity(page, "Coffee mug")).to_have_attribute("aria-invalid", "true")
    expect(quantity(page, "Coffee mug")).to_have_accessible_description(WHOLE_NUMBER)
    expect(quantity(page, "Notebook")).to_have_accessible_description("")
    expect(order_region(page).get_by_text(re.compile(r"Total:.*\d"))).to_have_count(0)
    expect(submit_button(page)).to_be_disabled()
    submit_button(page).click(force=True)
    quantity(page, "Coffee mug").press("Enter")
    page.wait_for_timeout(300)
    assert shop.writes() == []

    change_quantity(page, "Coffee mug", 4)
    expect(order_region(page).get_by_text(WHOLE_NUMBER)).to_have_count(0)
    expect(quantity(page, "Coffee mug")).not_to_have_attribute("aria-invalid", "true")
    expect_total(page, "57.95 USD")
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()
    [order] = shop.orders.values()
    sent = {item["productId"]: item["quantity"] for item in order["items"]}
    assert sent == {shop.id_of("Coffee mug"): 4, shop.id_of("Notebook"): 1}


def test_submit_sends_exactly_the_chosen_products(page, shop):
    choose_mugs_and_notebook(page)
    submit_button(page).click()
    expect(status(page, "Waiting for stock")).to_be_visible()
    expect_amount(page, "32.95 USD")

    create, *adds, submit = shop.writes()
    assert create["action"] == "create"
    assert create["body"]["currency"] == "USD"
    assert [call["action"] for call in adds] == ["add", "add"]
    assert submit["action"] == "submit"
    sent = {call["body"]["productId"]: call["body"]["quantity"] for call in adds}
    assert sent == {shop.id_of("Coffee mug"): 2, shop.id_of("Notebook"): 1}
    [order_id] = shop.orders
    assert {call["order"] for call in [*adds, submit]} == {order_id}
    assert order_in_address(page) == order_id


@pytest.mark.parametrize(
    ("order_status", "payment_status", "text"),
    [
        ("PENDING", "NOT_STARTED", "Waiting for stock"),
        ("CONFIRMED", "PENDING", "Waiting for payment"),
        *ENDS,
    ],
)
def test_status_text(page, shop, order_status, payment_status, text):
    shop.report(order_status, payment_status)
    page.goto(f"/?order={shop.submitted_order()}")
    expect(page.get_by_role("status")).to_have_text(text)
    expect_amount(page, "25.00 USD")
    expect(alert(page)).to_have_count(0)


def test_status_changes_while_watching(page, shop, stopped_clock):
    page.goto(f"/?order={shop.submitted_order()}")
    shop.advance_until_visible(status(page, "Waiting for stock"), 2)
    shop.report("CONFIRMED", "PENDING")
    shop.advance_until_visible(status(page, "Waiting for payment"), 2)
    shop.report("CONFIRMED", "COMPLETED")
    shop.advance_until_visible(status(page, "Paid"), 2)
    assert shop.writes() == []


@pytest.mark.parametrize(("order_status", "payment_status", "text"), ENDS)
def test_watching_stops_at_the_end(
    page, shop, stopped_clock, order_status, payment_status, text
):
    page.goto(f"/?order={shop.submitted_order()}")
    shop.advance(3)
    assert shop.count("get") >= 4
    shop.report(order_status, payment_status)
    shop.advance_until_visible(status(page, text), 2)
    asked = shop.count("get")
    shop.advance(35)
    assert shop.count("get") == asked
    expect(status(page, text)).to_be_visible()
    expect(page.get_by_text(STILL_WORKING)).to_be_hidden()
    expect(check_again(page)).to_be_hidden()


def test_watching_pauses_after_30_seconds_and_can_be_continued(page, shop, stopped_clock):
    shop.report("CONFIRMED", "PENDING")
    page.goto(f"/?order={shop.submitted_order()}")
    shop.advance(28)
    assert 45 <= shop.count("get") <= 60
    expect(page.get_by_text(STILL_WORKING)).to_be_hidden()
    expect(check_again(page)).to_be_hidden()
    shop.advance(4)
    expect(page.get_by_text(STILL_WORKING)).to_be_visible()
    expect(status(page, "Waiting for payment")).to_be_visible()
    asked = shop.count("get")
    shop.advance(10)
    assert shop.count("get") == asked

    check_again(page).click()
    shop.advance(20)
    assert shop.count("get") >= asked + 30
    expect(page.get_by_text(STILL_WORKING)).to_be_hidden()
    shop.report("CONFIRMED", "COMPLETED")
    shop.advance_until_visible(status(page, "Paid"), 2)
    expect(check_again(page)).to_be_hidden()


def test_reload_continues_with_the_same_order(page, shop):
    choose_mugs_and_notebook(page)
    submit_button(page).click()
    expect(status(page, "Waiting for stock")).to_be_visible()
    order_id = order_in_address(page)
    assert order_id in shop.orders
    writes = len(shop.writes())
    page.reload()
    expect(status(page, "Waiting for stock")).to_be_visible()
    expect_amount(page, "32.95 USD")
    shop.report("CONFIRMED", "COMPLETED")
    expect(status(page, "Paid")).to_be_visible()
    assert order_in_address(page) == order_id
    assert len(shop.writes()) == writes


def test_start_a_new_order_goes_back_to_the_products(page, shop):
    shop.report("CONFIRMED", "COMPLETED")
    choose_mugs_and_notebook(page)
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()
    page.get_by_role("link", name="Start a new order", exact=True).click()
    expect(products(page)).to_have_count(4)
    assert order_in_address(page) is None
    expect(submit_button(page)).to_be_disabled()
    add_button(page, "Eraser").click()
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()
    first, second = shop.called("create")
    assert first["body"]["customerId"] != second["body"]["customerId"]


@pytest.mark.parametrize("action", ["create", "submit"])
def test_clicking_submit_repeatedly_makes_one_order(page, shop, action):
    shop.report("CONFIRMED", "COMPLETED")
    choose_mugs_and_notebook(page)
    submit_button(page).scroll_into_view_if_needed()
    box = submit_button(page).bounding_box()
    middle = (box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    shop.hold(action)
    page.mouse.dblclick(*middle)
    page.wait_for_timeout(300)
    page.mouse.click(*middle)
    page.wait_for_timeout(300)
    assert len(shop.held) == 1
    shop.release()
    expect(status(page, "Paid")).to_be_visible()
    assert shop.count("create") == 1
    assert shop.count("add") == 2
    assert shop.count("submit") == 1


@pytest.mark.parametrize("fault", ["down", "lost", "bad_gateway"])
def test_retry_after_a_failed_item_uses_a_new_order(page, shop, fault):
    shop.report("CONFIRMED", "COMPLETED")
    choose_mugs_and_notebook(page)
    shop.fail("add", None, fault)
    submit_button(page).click()
    expect(alert(page)).to_be_visible()
    expect_choice_kept(page)
    assert shop.count("submit") == 0
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()

    abandoned, paid = shop.orders.values()
    assert not abandoned["submitted"]
    assert [call["order"] for call in shop.called("submit")] == [paid["id"]]
    sent = {item["productId"]: item["quantity"] for item in paid["items"]}
    assert sent == {shop.id_of("Coffee mug"): 2, shop.id_of("Notebook"): 1}
    assert len(paid["items"]) == 2
    assert order_in_address(page) == paid["id"]


@pytest.mark.parametrize("fault", ["lost", "down", "bad_gateway"])
def test_retry_after_a_failed_submit_uses_the_same_order(page, shop, fault):
    shop.report("CONFIRMED", "COMPLETED")
    choose_mugs_and_notebook(page)
    shop.fail("submit", fault)
    submit_button(page).click()
    expect(alert(page)).to_be_visible()
    expect_choice_kept(page)
    expect(quantity(page, "Coffee mug")).not_to_be_editable()
    expect(remove_button(page, "Coffee mug")).to_be_disabled()
    expect(add_button(page, "Eraser")).to_be_disabled()
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()

    [order_id] = shop.orders
    assert shop.count("create") == 1
    assert shop.count("add") == 2
    assert [call["order"] for call in shop.called("submit")] == [order_id, order_id]
    assert order_in_address(page) == order_id


@pytest.mark.parametrize("action", ["add", "submit"])
def test_concurrent_change_is_retried(page, shop, stopped_clock, action):
    shop.report("CONFIRMED", "COMPLETED")
    choose_mugs_and_notebook(page)
    shop.fail(action, CONFLICT, CONFLICT)
    submit_button(page).click()
    shop.advance_until_visible(status(page, "Paid"), 20)
    expect(alert(page)).to_have_count(0)
    first, second, third, *_ = shop.called(action)
    assert first == second == third
    [order] = shop.orders.values()
    assert len(order["items"]) == 2


def test_endless_concurrent_change_ends_with_an_error(page, shop, stopped_clock):
    choose_mugs_and_notebook(page)
    shop.always_fail("submit", CONFLICT)
    submit_button(page).click()
    shop.advance_until_visible(alert(page), 30)
    assert 2 <= shop.count("submit") <= 10
    expect_choice_kept(page)
    assert shop.count("create") == 1


def test_order_cancelled_before_submit_shows_its_status(page, shop):
    choose_mugs_and_notebook(page)
    shop.fail("submit", "stock_refused")
    submit_button(page).click()
    expect(status(page, "Cancelled: out of stock")).to_be_visible()
    expect(alert(page)).to_have_count(0)
    [order_id] = shop.orders
    assert order_in_address(page) == order_id


@pytest.mark.parametrize("fault", ["down", "bad_gateway"])
def test_products_that_cannot_be_loaded_show_an_error(page, shop, fault):
    shop.always_fail("products", fault)
    page.goto("/")
    expect(alert(page)).to_be_visible()
    expect(page.get_by_text("This shop has no products yet")).to_be_hidden()


@pytest.mark.parametrize(
    ("action", "fault"),
    [
        ("create", "down"),
        ("create", "bad_gateway"),
        ("create", (400, "validation_error")),
        ("add", "down"),
        ("add", (404, "product_not_found")),
    ],
)
def test_refused_order_keeps_the_chosen_products(page, shop, action, fault):
    choose_mugs_and_notebook(page)
    shop.always_fail(action, fault)
    submit_button(page).click()
    expect(alert(page)).to_be_visible()
    expect_choice_kept(page)
    expect(submit_button(page)).to_be_enabled()
    assert shop.count(action) >= 1
    assert shop.count("submit") == 0


@pytest.mark.parametrize("fault", ["down", "bad_gateway"])
def test_short_failure_does_not_end_watching(page, shop, stopped_clock, fault):
    page.goto(f"/?order={shop.submitted_order()}")
    shop.advance_until_visible(status(page, "Waiting for stock"), 2)
    shop.fail("get", fault, fault)
    asked = shop.count("get")
    shop.advance(3)
    assert shop.count("get") >= asked + 4
    shop.report("CONFIRMED", "COMPLETED")
    shop.advance_until_visible(status(page, "Paid"), 2)
    expect(alert(page)).to_have_count(0)


def test_unknown_order_shows_an_error(page, shop):
    page.goto("/?order=5f0c7a52-0b9c-4c0e-9d3c-0d7f3c1a2b3c")
    expect(alert(page)).to_contain_text("Order not found")
    assert shop.count("get") >= 1


def tap_order_link(page):
    page.get_by_role("link", name=re.compile(r"^Your order \(\d+\)$")).click()
    page.wait_for_timeout(300)
    expect(order_region(page)).to_be_in_viewport()


def test_order_link_on_a_small_screen_keeps_the_order(page, shop):
    page.set_viewport_size({"width": 375, "height": 667})
    shop.report("CONFIRMED", "COMPLETED")
    choose_mugs_and_notebook(page)
    tap_order_link(page)
    expect_choice_kept(page)
    assert shop.count("products") == 1
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()
    assert shop.count("create") == 1
    assert shop.count("submit") == 1


def test_order_link_after_a_lost_submit_keeps_the_same_order(page, shop):
    page.set_viewport_size({"width": 375, "height": 667})
    shop.report("CONFIRMED", "COMPLETED")
    choose_mugs_and_notebook(page)
    shop.fail("submit", "lost")
    submit_button(page).click()
    expect(alert(page)).to_be_visible()
    tap_order_link(page)
    expect_choice_kept(page)
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()
    [order_id] = shop.orders
    assert [call["order"] for call in shop.called("submit")] == [order_id, order_id]


@pytest.mark.parametrize("link_first", [False, True])
def test_back_and_forward_move_between_shop_and_order(page, shop, link_first):
    page.set_viewport_size({"width": 375, "height": 667})
    shop.report("CONFIRMED", "COMPLETED")
    choose_mugs_and_notebook(page)
    if link_first:
        tap_order_link(page)
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()
    order_id = order_in_address(page)
    for _ in range(2):
        page.go_back()
        expect(products(page)).to_have_count(4)
        expect(page.get_by_role("status")).to_have_count(0)
        expect(submit_button(page)).to_be_disabled()
        assert order_in_address(page) is None
        page.go_forward()
        expect(status(page, "Paid")).to_be_visible()
        expect(products(page)).to_have_count(0)
        assert order_in_address(page) == order_id
    assert shop.count("create") == 1
    assert shop.count("submit") == 1


REQUEST_TIMEOUT_FOLLOWS_THE_TEST_CLOCK = """
AbortSignal.timeout = (milliseconds) => {
  const controller = new AbortController();
  const error = new DOMException("signal timed out", "TimeoutError");
  setTimeout(() => controller.abort(error), milliseconds);
  return controller.signal;
};
"""


def test_api_that_never_answers_is_not_called_a_refusal(page, shop, stopped_clock):
    page.add_init_script(REQUEST_TIMEOUT_FOLLOWS_THE_TEST_CLOCK)
    choose_mugs_and_notebook(page)
    shop.hold("create")
    submit_button(page).click()
    page.wait_for_timeout(300)
    assert len(shop.held) == 1
    page.clock.run_for(15_000)
    expect(alert(page)).to_contain_text("The shop is not answering.")
    expect(alert(page)).not_to_contain_text("refused")
    expect_choice_kept(page)
    expect(submit_button(page)).to_be_enabled()


@pytest.mark.parametrize(
    ("answer", "text"),
    [
        ({"status": 400, "error": "Bad Request"}, "The shop refused this. Nothing"),
        ("validation_error", "The shop refused this: Refused by the fake shop. Nothing"),
    ],
)
def test_refusal_is_a_clear_sentence(page, shop, answer, text):
    choose_mugs_and_notebook(page)
    shop.fail("add", (400, answer))
    submit_button(page).click()
    expect(alert(page)).to_contain_text(text)
    expect_choice_kept(page)


def test_product_in_another_currency_is_refused(page, shop):
    page.goto("/")
    add_button(page, "Coffee mug").click()
    add_button(page, "Paris map").click()
    expect(alert(page)).to_contain_text("USD")
    expect(quantity(page, "Paris map")).to_have_count(0)
    expect(quantity(page, "Coffee mug")).to_have_value("1")
    expect_total(page, "12.50 USD")
    remove_button(page, "Coffee mug").click()
    add_button(page, "Paris map").click()
    expect(quantity(page, "Paris map")).to_have_value("1")
    expect_total(page, "5.00 EUR")


def test_product_name_is_shown_as_text(page, shop):
    name = "<img src=x onerror=\"window.hacked = true\"> <b>Mug</b> & 'cup'"
    shop.products[0]["name"] = name
    page.goto("/")
    expect_price(page, name, "12.50 USD")
    add_button(page, name).click()
    expect(quantity(page, name)).to_have_value("1")
    expect(remove_button(page, name)).to_be_visible()
    expect(order_region(page)).to_contain_text(name, use_inner_text=True)
    expect(page.locator("img[src=x]")).to_have_count(0)
    expect(page.locator("b", has_text="Mug")).to_have_count(0)
    assert page.evaluate("() => window.hacked") is None


def test_nothing_is_requested_from_another_site(page, shop, storefront_url):
    requested = []
    page.on("request", lambda request: requested.append(request.url))
    shop.report("CONFIRMED", "COMPLETED")
    choose_mugs_and_notebook(page)
    submit_button(page).click()
    expect(status(page, "Paid")).to_be_visible()
    assert f"{storefront_url}/api/orders" in requested
    foreign = [
        url for url in requested if not url.startswith((f"{storefront_url}/", "data:", "blob:"))
    ]
    assert foreign == []


def catalog():
    with CATALOG.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def in_catalog(name):
    return next(row for row in catalog() if row["name"] == name)


def real_api(page, path):
    response = page.request.get(path)
    assert response.ok, f"{path} answered {response.status}"
    return json.loads(response.text(), parse_float=Decimal)


def order_until_the_end(page, end):
    submit_button(page).click()
    for _ in range(3):
        expect(status(page, end).or_(check_again(page))).to_be_visible(timeout=40_000)
        if status(page, end).is_visible():
            break
        check_again(page).click()
    expect(status(page, end)).to_be_visible()
    return real_api(page, f"/api/orders/{order_in_address(page)}")


@pytest.mark.empty_shop
def test_real_shop_without_products_shows_the_load_command(page):
    page.goto("/")
    assert real_api(page, "/api/products") == []
    expect(page.get_by_text("This shop has no products yet")).to_be_visible()
    expect(page.locator("code")).to_have_text(LOAD_COMMAND)


@pytest.mark.running_shop
def test_real_page_lists_the_whole_catalog(page):
    rows = catalog()
    page.goto("/")
    expect(products(page)).to_have_count(len(rows))
    for row in rows:
        expect_price(page, row["name"], f"{row['price']} {row['currency']}")


@pytest.mark.running_shop
def test_real_order_has_what_the_page_showed_and_is_paid(page):
    mug, notebook = in_catalog("Stoneware coffee mug"), in_catalog("Dotted notebook")
    page.goto("/")
    add_button(page, mug["name"]).click()
    add_button(page, notebook["name"]).click()
    change_quantity(page, mug["name"], 3)
    remove_button(page, notebook["name"]).click()
    expect(quantity(page, notebook["name"])).to_have_count(0)
    total = Decimal(mug["price"]) * 3
    expect_total(page, f"{total} {mug['currency']}")

    order = order_until_the_end(page, "Paid")
    [mug_id] = [
        item["id"] for item in real_api(page, "/api/products") if item["name"] == mug["name"]
    ]
    items = [(item["productId"], item["quantity"], item["unitPrice"]) for item in order["items"]]
    assert items == [(mug_id, 3, Decimal(mug["price"]))]
    assert (order["totalAmount"], order["currency"]) == (total, mug["currency"])
    assert (order["status"], order["paymentStatus"]) == ("CONFIRMED", "COMPLETED")
    expect_amount(page, f"{total} {mug['currency']}")


@pytest.mark.running_shop
@pytest.mark.parametrize(
    ("name", "end", "payment_status"),
    [
        ("Solid oak dining table", "Cancelled: payment declined", "FAILED"),
        ("Rechargeable camping lantern", "Cancelled: out of stock", "NOT_STARTED"),
    ],
)
def test_real_order_is_cancelled(page, name, end, payment_status):
    row = in_catalog(name)
    assert Decimal(row["price"]) >= 1000 if payment_status == "FAILED" else row["stock"] == "0"
    page.goto("/")
    add_button(page, name).click()
    order = order_until_the_end(page, end)
    assert (order["status"], order["paymentStatus"]) == ("CANCELLED", payment_status)
