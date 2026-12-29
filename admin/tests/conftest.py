import os
import re
from decimal import Decimal

import pytest
from playwright.sync_api import expect, sync_playwright
from stack import ANSWER_LIMIT, Shop, Site, Stack

PAGES = {
    "/": "Orders",
    "/not-submitted": "Not submitted",
    "/stock": "Stock",
    "/dead-letters": "Dead letters",
}
API = [
    "/api/orders?list=submitted",
    "/api/orders?list=not-submitted",
    "/api/stock",
    "/api/dead-letters",
]
ORDER_COLUMNS = ["Time", "Order", "Status", "Payment status", "Total"]
READ_ROWS = r"""table => [...table.querySelectorAll('tr')]
    .filter(row => row.querySelector('td'))
    .map(row => [...row.cells].map(cell => cell.textContent.replace(/\s+/g, ' ').trim()))"""


def pytest_configure(config):
    config.addinivalue_line("markers", "empty_shop: needs the services before any data is added")


@pytest.fixture(scope="session")
def stack():
    project = os.environ.get("ADMIN_PROJECT", "")
    if not re.fullmatch(r"admin-\d+", project):
        pytest.exit("These tests need their own services. Run scripts/verify-admin.sh", returncode=2)
    return Stack(project)


@pytest.fixture(scope="session")
def filled_shop(stack):
    return Shop(stack)


@pytest.fixture(scope="session")
def admin(stack):
    if not stack.exists("admin"):
        pytest.fail(f"the admin page does not exist: no container {stack.container('admin')}")
    addresses = stack.addresses("admin")
    assert list(addresses) == ["8000/tcp"], addresses
    return Site(addresses["8000/tcp"])


@pytest.fixture(scope="session")
def browser():
    expect.set_options(timeout=ANSWER_LIMIT * 1000)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        yield browser
        browser.close()


@pytest.fixture
def page(admin, browser):
    context = browser.new_context(
        base_url=admin.url, locale="de-DE", timezone_id="America/New_York"
    )
    context.set_default_timeout(ANSWER_LIMIT * 1000)
    yield context.new_page()
    context.close()


def static_files(admin):
    html = admin.request("/").text
    files = re.findall(r"""(?:src|href)=["']?(/?[\w./-]+\.(?:js|css))""", html)
    assert files, "the page loads no file of its own"
    return [f"/{name.lstrip('/')}" for name in files]


def every_address(admin, shop):
    order = shop.orders["paid"].id
    return [
        *PAGES,
        f"/orders/{order}",
        *API,
        f"/api/orders/{order}",
        *static_files(admin),
        "/health",
    ]


def shown_time(moment):
    return f"{moment:%Y-%m-%d %H:%M:%S} UTC"


def shown_money(amount, currency):
    return f"{amount:.2f} {currency}"


def shown_order(facts):
    order, created_at, status, payment_status, total, currency = facts
    return [shown_time(created_at), order, status, payment_status, shown_money(total, currency)]


def heading(page):
    return page.locator("h1")


def table(page):
    return page.get_by_role("table")


def rows(page):
    return page.locator("table tr:has(td)").filter(visible=True)


def read_rows(page, count):
    expect(rows(page)).to_have_count(count)
    return table(page).evaluate(READ_ROWS)


def columns(page):
    names = table(page).locator("tr").first.locator("th").all_text_contents()
    return [" ".join(name.split()) for name in names]


def alerts(page):
    return page.get_by_role("alert").filter(has_text=re.compile(r"\S"), visible=True)


def refresh(page):
    page.get_by_role("button", name="Refresh", exact=True).click()


def show_older(page):
    return page.get_by_role("button", name="Show older", exact=True)


def has_word(text, word):
    return re.search(rf"(?<![\w.-]){re.escape(word)}(?![\w-])", text) is not None


def visible_text(page):
    return " ".join(page.locator("body").inner_text().split())


def expect_text(page, text):
    expect(page.get_by_text(text).filter(visible=True).first).to_be_visible()


def expect_nothing_ran(page):
    assert page.evaluate("window.injected ?? null") is None
    assert page.locator("img[src=x], [onerror]").count() == 0


def same_amount(shown, amount):
    return isinstance(shown, str) and re.fullmatch(r"\d+\.\d\d", shown) and Decimal(shown) == amount
