import re
from datetime import UTC, datetime

import pytest
from conftest import PAGES, expect_text, heading, refresh, rows
from playwright.sync_api import expect
from stack import (
    COMBINATIONS,
    Order,
    envelope,
    remove_orders,
    save_dead_letter,
    save_orders,
    save_product,
)


def navigation(page):
    link = page.get_by_role("link", name="Dead letters", exact=True)
    return page.get_by_role("navigation").filter(has=link)


def all_paths(shop):
    return [*PAGES, f"/orders/{shop.orders['many items'].id}"]


def expect_loaded(page):
    has_data = page.locator("table td, code").filter(visible=True).first
    expect(has_data).to_be_visible()
    page.wait_for_load_state("networkidle")


@pytest.mark.parametrize("path", [*PAGES, "order"])
def test_page_has_one_title_navigation_and_refresh(filled_shop, page, path):
    title = PAGES.get(path)
    if path == "order":
        order = filled_shop.orders["many items"].id
        path, title = f"/orders/{order}", f"Order {order}"
    page.goto(path)
    expect_loaded(page)
    expect(heading(page)).to_have_count(1)
    expect(heading(page)).to_have_text(title)
    expect(page.get_by_role("button", name="Refresh", exact=True)).to_be_visible()
    for name in PAGES.values():
        expect(navigation(page).get_by_role("link", name=name, exact=True)).to_be_visible()


def test_navigation_opens_every_page(filled_shop, page):
    page.goto(f"/orders/{filled_shop.orders['paid'].id}")
    for path, name in PAGES.items():
        navigation(page).get_by_role("link", name=name, exact=True).click()
        expect(heading(page)).to_have_text(name)
        expect_loaded(page)
        assert re.sub(r"^http://[^/]+", "", page.url) == path


@pytest.mark.parametrize("name", ["paid", "being-assembled"])
def test_refresh_shows_a_new_order(stack, filled_shop, page, name):
    page.goto("/not-submitted" if name == "being-assembled" else "/")
    expect_loaded(page)
    new = Order(*COMBINATIONS[name], datetime.now(UTC))
    save_orders(stack, [new])
    try:
        expect(page.get_by_text(new.id)).to_have_count(0)
        refresh(page)
        expect(rows(page).first).to_contain_text(new.id)
    finally:
        remove_orders(stack, [new])


def test_refresh_shows_the_new_state_of_an_order(stack, filled_shop, page):
    order = Order(*COMBINATIONS["waiting-for-payment"], datetime(2025, 1, 1, tzinfo=UTC))
    save_orders(stack, [order])
    try:
        page.goto(f"/orders/{order.id}")
        expect_text(page, re.compile(r"\bPENDING\b"))
        stack.run(
            "postgres", "UPDATE orders SET payment_status = 'COMPLETED' WHERE id = %s", order.id
        )
        refresh(page)
        expect_text(page, re.compile(r"\bCOMPLETED\b"))
        expect(page.get_by_text(re.compile(r"\bPENDING\b")).filter(visible=True)).to_have_count(0)
    finally:
        remove_orders(stack, [order])


def test_refresh_shows_new_stock(stack, filled_shop, page):
    name = f"Refilled vase {filled_shop.tag}"
    product = save_product(stack, name, available=41, reserved=2)
    page.goto("/stock")
    row = rows(page).filter(has_text=name)
    expect(row.locator("td, th")).to_have_text([name, "41", "2"])
    stack.run(
        "inventory-postgres",
        "UPDATE inventory_items SET available_quantity = 87 WHERE product_id = %s",
        product,
    )
    refresh(page)
    expect(row.locator("td, th")).to_have_text([name, "87", "2"])


def test_refresh_shows_a_new_dead_letter(stack, filled_shop, page):
    page.goto("/dead-letters")
    expect_loaded(page)
    order = filled_shop.orders["free"].id
    message = save_dead_letter(stack, envelope(order), order)
    command = page.locator("code").filter(has_text=re.compile(rf"send {re.escape(message)}$"))
    expect(command).to_have_count(0)
    refresh(page)
    expect(command).to_be_visible()


def test_no_request_goes_to_another_site(admin, filled_shop, page):
    asked = []
    page.on("request", lambda request: asked.append(request.url))
    for path in all_paths(filled_shop):
        page.goto(path)
        expect_loaded(page)
        refresh(page)
        expect_loaded(page)
    assert len(asked) >= len(all_paths(filled_shop))
    inside = (f"{admin.url}/", "data:", "blob:")
    assert [url for url in asked if not url.startswith(inside)] == []


@pytest.mark.parametrize("path", [*PAGES, "order"])
def test_page_asks_nothing_without_a_click(filled_shop, page, path):
    asked = []
    page.on("request", lambda request: asked.append(request.url))
    page.clock.install()
    page.goto(all_paths(filled_shop)[-1] if path == "order" else path)
    expect_loaded(page)
    at_load = len(asked)

    page.clock.run_for(60 * 60 * 1000)
    page.evaluate(
        "['focus', 'online', 'pageshow'].forEach(name => window.dispatchEvent(new Event(name)));"
        "document.dispatchEvent(new Event('visibilitychange'))"
    )
    page.wait_for_timeout(1000)

    assert asked[at_load:] == []
    refresh(page)
    page.wait_for_timeout(1000)
    assert len(asked) > at_load, "Refresh asks for nothing, so this test proves nothing"
