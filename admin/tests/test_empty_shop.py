import pytest
from conftest import PAGES, alerts, expect_text, heading, rows, show_older
from playwright.sync_api import expect

pytestmark = pytest.mark.empty_shop


@pytest.fixture(autouse=True)
def empty_shop(stack):
    assert stack.rows("postgres", "SELECT count(*) FROM orders") == [(0,)]
    assert stack.rows("postgres", "SELECT count(*) FROM products") == [(0,)]
    assert stack.kafka.listed() == {}


@pytest.mark.parametrize(
    ("path", "text"),
    [
        ("/", "No orders yet"),
        ("/not-submitted", "No unfinished orders"),
        ("/stock", "No products yet"),
        ("/dead-letters", "No messages are waiting."),
    ],
)
def test_empty_shop_says_so(page, path, text):
    page.goto(path)
    expect_text(page, text)
    expect(heading(page)).to_have_text(PAGES[path])
    expect(rows(page)).to_have_count(0)
    expect(show_older(page).filter(visible=True)).to_have_count(0)
    expect(alerts(page)).to_have_count(0)


def test_empty_stock_shows_the_load_command(page):
    page.goto("/stock")
    code = page.locator("code").filter(visible=True)
    expect(code).to_have_text("docker compose run --rm load-products")


def test_empty_shop_has_empty_data(admin):
    assert admin.json("/api/orders?list=submitted") == {"orders": [], "next": None}
    assert admin.json("/api/orders?list=not-submitted") == {"orders": [], "next": None}
    assert admin.json("/api/stock") == {"products": []}
    assert admin.json("/api/dead-letters") == {"messages": []}
