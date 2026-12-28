import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlencode

import pytest
from conftest import (
    ORDER_COLUMNS,
    alerts,
    columns,
    expect_text,
    has_word,
    heading,
    read_rows,
    refresh,
    rows,
    same_amount,
    show_older,
    shown_money,
    shown_order,
    shown_time,
    table,
    visible_text,
)
from playwright.sync_api import expect
from stack import COMBINATIONS, PAGE_SIZE, Order, database_orders, remove_orders, save_orders

ORDER_FIELDS = {"id", "createdAt", "status", "paymentStatus", "totalAmount", "currency"}
ITEM_FIELDS = {"productId", "name", "quantity", "unitPrice", "subtotal"}


def api_page(admin, listed, before=None):
    query = {"list": listed} | ({"before": before} if before is not None else {})
    answer = admin.json(f"/api/orders?{urlencode(query)}")
    assert set(answer) == {"orders", "next"}
    return answer["orders"], answer["next"]


def api_pages(admin, listed):
    pages, cursor = [], None
    while True:
        orders, cursor = api_page(admin, listed, cursor)
        pages.append(orders)
        if cursor is None:
            return pages
        assert len(pages) < 100, "the list never ends"


def moment(shown):
    if shown.endswith(" UTC"):
        return datetime.strptime(shown, "%Y-%m-%d %H:%M:%S UTC").replace(tzinfo=UTC)
    parsed = datetime.fromisoformat(shown)
    assert parsed.tzinfo, f"{shown} has no time zone"
    return parsed.astimezone(UTC).replace(microsecond=0)


def same_order(shown, facts):
    order, created_at, status, payment_status, total, currency = facts
    names = [shown["id"], shown["status"], shown["paymentStatus"], shown["currency"]]
    return (
        names == [order, status, payment_status, currency]
        and moment(shown["createdAt"]) == created_at.replace(microsecond=0)
        and same_amount(shown["totalAmount"], total)
    )


def assert_same_orders(shown, expected):
    by_id = {facts[0]: facts for facts in expected}
    ids = [order["id"] for order in shown]
    assert len(ids) == len(set(ids)), "an order is repeated"
    assert set(ids) == set(by_id)
    different = [order for order in shown if not same_order(order, by_id[order["id"]])]
    assert different == []
    times = [by_id[order][1] for order in ids]
    assert times == sorted(times, reverse=True), "not newest first"


def show_every_order(page, total):
    for count in range(PAGE_SIZE, total, PAGE_SIZE):
        expect(rows(page)).to_have_count(count)
        show_older(page).click()
    shown = read_rows(page, total)
    expect(show_older(page).filter(visible=True)).to_have_count(0)
    return shown


@pytest.mark.parametrize("name", COMBINATIONS)
def test_order_is_in_the_right_list_with_the_values_of_the_database(filled_shop, admin, name):
    order = filled_shop.orders[name]
    listed = {
        chosen: [o for page in api_pages(admin, chosen) for o in page if o["id"] == order.id]
        for chosen in ("submitted", "not-submitted")
    }
    right, wrong = "submitted", "not-submitted"
    if name == "being-assembled":
        right, wrong = wrong, right
    assert listed[wrong] == []
    [shown] = listed[right]
    assert set(shown) == ORDER_FIELDS
    assert same_order(shown, order.facts)
    detail = admin.json(f"/api/orders/{order.id}")
    assert set(detail) == ORDER_FIELDS | {"items"}
    assert {key: value for key, value in detail.items() if key != "items"} == shown


def test_main_list_has_every_order_once_in_pages_of_50(stack, filled_shop, admin):
    expected = database_orders(stack, "submitted")
    assert len(expected) > 2 * PAGE_SIZE
    for edge in (PAGE_SIZE, 2 * PAGE_SIZE):
        assert expected[edge - 1][1] == expected[edge][1], "no equal times across the page edge"

    pages = api_pages(admin, "submitted")

    assert [len(page) for page in pages[:-1]] == [PAGE_SIZE] * (len(pages) - 1)
    assert 0 < len(pages[-1]) <= PAGE_SIZE
    assert_same_orders([order for page in pages for order in page], expected)
    assert pages == api_pages(admin, "submitted")


def test_new_orders_between_two_pages_change_nothing_below(stack, filled_shop, admin):
    before = [order["id"] for page in api_pages(admin, "submitted") for order in page]
    first, cursor = api_page(admin, "submitted")
    new = [Order(*COMBINATIONS["paid"], datetime.now(UTC)) for _ in range(3)]
    save_orders(stack, new)
    try:
        seen = [order["id"] for order in first]
        while cursor is not None:
            orders, cursor = api_page(admin, "submitted", cursor)
            seen += [order["id"] for order in orders]
        assert seen == before
        newest, _ = api_page(admin, "submitted")
        assert {order["id"] for order in newest[:3]} == {order.id for order in new}
    finally:
        remove_orders(stack, new)


@pytest.fixture
def fifty_unfinished(stack, filled_shop):
    missing = PAGE_SIZE - len(database_orders(stack, "not-submitted"))
    assert missing > 0
    start = datetime(2026, 2, 1, tzinfo=UTC)
    new = [
        Order(*COMBINATIONS["being-assembled"], start - timedelta(minutes=n), total=Decimal(n))
        for n in range(missing)
    ]
    save_orders(stack, new)
    yield
    remove_orders(stack, new)


def test_exactly_50_orders_have_nothing_older(stack, fifty_unfinished, admin):
    orders, cursor = api_page(admin, "not-submitted")
    assert len(orders) == PAGE_SIZE
    assert cursor is None
    oldest = Order(*COMBINATIONS["being-assembled"], datetime(2025, 1, 1, tzinfo=UTC))
    save_orders(stack, [oldest])
    try:
        pages = api_pages(admin, "not-submitted")
        assert [len(page) for page in pages] == [PAGE_SIZE, 1]
        assert pages[1][0]["id"] == oldest.id
    finally:
        remove_orders(stack, [oldest])


@pytest.mark.parametrize(
    "query",
    [
        "list=all",
        "list=",
        "list=submitted&before=not-a-cursor",
        "list=submitted&before=%27%3B--",
        "list=submitted&before=%00",
        "list=not-submitted&before=%C3%BC",
    ],
)
def test_wrong_list_or_cursor_is_refused(filled_shop, admin, query):
    assert admin.request("/api/orders?list=submitted").status == 200
    assert admin.request(f"/api/orders?{query}").status == 400


def test_page_shows_every_order_with_show_older(stack, filled_shop, page):
    expected = {facts[0]: shown_order(facts) for facts in database_orders(stack, "submitted")}
    page.goto("/")
    shown = show_every_order(page, len(expected))
    assert columns(page) == ORDER_COLUMNS
    ids = [row[1] for row in shown]
    assert len(set(ids)) == len(expected)
    assert {row[1]: row for row in shown} == expected
    times = [row[0] for row in shown]
    assert times == sorted(times, reverse=True)
    expect(alerts(page)).to_have_count(0)


def test_page_keeps_its_rows_when_orders_arrive(stack, filled_shop, page):
    page.goto("/")
    first = read_rows(page, PAGE_SIZE)
    new = Order(*COMBINATIONS["paid"], datetime.now(UTC))
    save_orders(stack, [new])
    try:
        show_older(page).click()
        shown = read_rows(page, 2 * PAGE_SIZE)
        assert shown[:PAGE_SIZE] == first
        assert len({row[1] for row in shown}) == 2 * PAGE_SIZE
        assert new.id not in {row[1] for row in shown}
        refresh(page)
        expect(rows(page).first).to_contain_text(new.id)
    finally:
        remove_orders(stack, [new])


def test_not_submitted_page_shows_only_unfinished_orders(stack, fifty_unfinished, page):
    expected = [shown_order(facts) for facts in database_orders(stack, "not-submitted")]
    page.goto("/not-submitted")
    shown = read_rows(page, PAGE_SIZE)
    assert columns(page) == ORDER_COLUMNS
    assert sorted(shown) == sorted(expected)
    assert [row[0] for row in shown] == [row[0] for row in expected]
    expect(show_older(page).filter(visible=True)).to_have_count(0)


@pytest.mark.parametrize("path", ["/", "/not-submitted"])
def test_order_id_links_to_the_order(stack, filled_shop, page, path):
    listed = "submitted" if path == "/" else "not-submitted"
    order = database_orders(stack, listed)[0][0]
    page.goto(path)
    page.get_by_role("link", name=order, exact=True).click()
    page.wait_for_url(f"**/orders/{order}")
    expect(heading(page)).to_have_text(f"Order {order}")


def test_order_from_the_real_api_is_shown(stack, filled_shop, admin, page):
    mug = filled_shop.products["mug"]
    order = filled_shop.place_order(mug, 2)
    filled_shop.wait_for_order(order, "CONFIRMED", "COMPLETED", True)

    detail = admin.json(f"/api/orders/{order}")
    expected = [o for o in database_orders(stack, "submitted") if o[0] == order]
    assert same_order({key: detail[key] for key in ORDER_FIELDS}, expected[0])
    assert (detail["totalAmount"], detail["currency"]) == ("199.98", "USD")
    assert detail["items"] == [
        {
            "productId": mug,
            "name": filled_shop.names["mug"],
            "quantity": 2,
            "unitPrice": "99.99",
            "subtotal": "199.98",
        }
    ]
    page.goto("/")
    assert shown_order(expected[0]) in read_rows(page, PAGE_SIZE)


def test_order_cancelled_before_its_submit_is_in_the_main_list(filled_shop, admin, page):
    order = filled_shop.place_order(filled_shop.products["sold out"], 1, submit=False)
    filled_shop.wait_for_order(order, "CANCELLED", "NOT_STARTED", False)

    assert order in {o["id"] for o in api_page(admin, "submitted")[0]}
    unfinished = {o["id"] for page_ in api_pages(admin, "not-submitted") for o in page_}
    assert order not in unfinished
    page.goto("/")
    expect(page.get_by_role("link", name=order, exact=True)).to_be_visible()


def test_order_items_have_name_quantity_price_and_subtotal(filled_shop, admin):
    order = filled_shop.orders["many items"]
    detail = admin.json(f"/api/orders/{order.id}")
    assert same_order({key: detail[key] for key in ORDER_FIELDS}, order.facts)
    assert all(set(item) == ITEM_FIELDS for item in detail["items"])
    shown = [tuple(item[key] for key in sorted(ITEM_FIELDS)) for item in detail["items"]]
    expected = [
        (i.name, i.product_id, i.quantity, f"{i.subtotal:.2f}", f"{i.unit_price:.2f}")
        for i in order.items
    ]
    assert sorted(shown, key=str) == sorted(expected, key=str)


def test_order_page_shows_its_items_and_a_product_that_is_gone(filled_shop, page):
    order = filled_shop.orders["many items"]
    page.goto(f"/orders/{order.id}")
    shown = read_rows(page, len(order.items))
    assert columns(page) == ["Product", "Quantity", "Unit price", "Subtotal"]
    expected = [
        [
            item.name or f"Unknown product {filled_shop.missing_product}",
            str(item.quantity),
            shown_money(item.unit_price, "EUR"),
            shown_money(item.subtotal, "EUR"),
        ]
        for item in order.items
    ]
    assert sorted(shown) == sorted(expected)
    expect(heading(page)).to_have_text(f"Order {order.id}")
    text = visible_text(page)
    for part in ("CONFIRMED", "COMPLETED", shown_time(order.created_at), "73.10 EUR"):
        assert has_word(text, part), f"{part} is not on the page"


@pytest.mark.parametrize("name", COMBINATIONS)
def test_order_page_shows_every_status(filled_shop, page, name):
    order = filled_shop.orders[name]
    page.goto(f"/orders/{order.id}")
    read_rows(page, len(order.items))
    text = visible_text(page)
    for part in (order.status, order.payment_status, shown_money(order.total, "USD")):
        assert has_word(text, part), f"{part} is not on the page"


def test_order_without_items(filled_shop, admin, page):
    order = filled_shop.orders["without items"]
    detail = admin.json(f"/api/orders/{order.id}")
    assert (detail["items"], detail["totalAmount"]) == ([], "0.00")
    page.goto(f"/orders/{order.id}")
    expect(heading(page)).to_have_text(f"Order {order.id}")
    expect_text(page, re.compile(r"(?<![\d.])0\.00 USD"))
    expect(rows(page)).to_have_count(0)
    expect(alerts(page)).to_have_count(0)


def test_huge_total_keeps_every_digit(filled_shop, admin, page):
    order = filled_shop.orders["huge"]
    assert admin.json(f"/api/orders/{order.id}")["totalAmount"] == "12345678901234567890.12"
    page.goto(f"/orders/{order.id}")
    expect_text(page, "12345678901234567890.12 USD")


@pytest.mark.parametrize(
    "order", [str(uuid.uuid4()), "42", "not-an-id", "%00", "%27%20or%201%3D1--"],
    ids=["unknown", "number", "word", "nul", "sql"],
)
def test_unknown_order_is_not_found(filled_shop, admin, page, order):
    answer = admin.request(f"/api/orders/{order}")
    assert answer.status == 404
    assert answer.json()["error"] == "order_not_found"
    page.goto(f"/orders/{order}")
    expect_text(page, "Order not found")
    expect(table(page).filter(visible=True)).to_have_count(0)
    expect(alerts(page).filter(has_text="is not answering")).to_have_count(0)
