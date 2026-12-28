import time

import pytest
from conftest import PAGES, alerts, heading, read_rows, refresh, rows
from playwright.sync_api import expect
from stack import ANSWER_LIMIT, PAGE_SIZE, wait_until

FAILURES = {
    "postgres": ("order_database_unavailable", "The order database is not answering"),
    "inventory-postgres": (
        "inventory_database_unavailable",
        "The inventory database is not answering",
    ),
    "kafka": ("kafka_unavailable", "Kafka is not answering"),
}
WAYS = ["stopped", "frozen"]
WORKING_LIMIT = 45


def order_path(shop):
    return f"/orders/{shop.orders['many items'].id}"


def parts(shop):
    """Every page with the data it needs and the sources it cannot work without."""
    return {
        "/": ("/api/orders?list=submitted", {"postgres"}),
        "/not-submitted": ("/api/orders?list=not-submitted", {"postgres"}),
        order_path(shop): (f"/api{order_path(shop)}", {"postgres"}),
        "/stock": ("/api/stock", {"postgres", "inventory-postgres"}),
        "/dead-letters": ("/api/dead-letters", {"kafka"}),
    }


@pytest.fixture(scope="module", params=[(s, w) for s in FAILURES for w in WAYS], ids="-".join)
def outage(request, stack, filled_shop, admin):
    service, way = request.param
    paths = [path for path, _ in parts(filled_shop).values()]
    for path in paths:
        wait_until(lambda: admin.request(path).status == 200, f"{path} does not work", 60)
    normal = {path: admin.json(path) for path in paths}
    stack.take_down(service, way)
    try:
        yield service, normal
    finally:
        stack.bring_back(service)


def test_only_the_data_of_that_source_is_missing(outage, filled_shop, admin):
    service, normal = outage
    for path, sources in parts(filled_shop).values():
        answer = admin.request(path)
        if service in sources:
            assert answer.seconds < ANSWER_LIMIT, f"{path} took {answer.seconds:.0f} seconds"
            assert (answer.status, answer.json()) == (503, {"error": FAILURES[service][0]}), path
            continue
        assert answer.status == 200, path
        expected = normal[path]
        if path == "/api/dead-letters" and service == "postgres":
            assert expected["messages"]
            expected = {"messages": [{**m, "orderExists": None} for m in expected["messages"]]}
        assert answer.json() == expected, path


def test_only_the_page_of_that_source_shows_the_alert(outage, filled_shop, page):
    service, _ = outage
    for path, (_, sources) in parts(filled_shop).items():
        begin = time.monotonic()
        page.goto(path)
        if service in sources:
            expect(alerts(page)).to_contain_text(FAILURES[service][1])
            assert time.monotonic() - begin < ANSWER_LIMIT, path
            expect(alerts(page)).to_have_count(1)
            expect(rows(page)).to_have_count(0)
        else:
            data = page.locator("table td, code").filter(visible=True).first
            expect(data).to_be_visible(timeout=WORKING_LIMIT * 1000)
            for _, text in FAILURES.values():
                if path != "/dead-letters" or text != FAILURES["postgres"][1]:
                    expect(alerts(page).filter(has_text=text)).to_have_count(0)
        expect(page.get_by_role("link", name="Stock", exact=True)).to_be_visible()
        if path == "/dead-letters" and service == "postgres":
            expect(page.locator("a[href*='/orders/']")).to_have_count(0)


def test_health_answers_without_that_source(outage, admin):
    answer = admin.request("/health")
    assert answer.status == 200
    assert answer.seconds < 5


@pytest.mark.parametrize("service", FAILURES)
def test_page_recovers_without_a_restart(stack, filled_shop, request, service):
    failed_page = {"postgres": "/", "inventory-postgres": "/stock", "kafka": "/dead-letters"}
    path = failed_page[service]
    data = parts(filled_shop)[path][0]
    stack.take_down(service, "stopped")
    try:
        admin, page = (request.getfixturevalue(name) for name in ("admin", "page"))
        running = stack.inspect("admin", "{{.Id}} {{.State.StartedAt}} {{.RestartCount}}")
        page.goto(path)
        expect(alerts(page)).to_contain_text(FAILURES[service][1])
    finally:
        stack.bring_back(service)

    wait_until(lambda: admin.request(data).status == 200, f"{data} does not work again", 60)
    refresh(page)
    expect(page.locator("table td, code").filter(visible=True).first).to_be_visible()
    expect(alerts(page)).to_have_count(0)
    expect(heading(page)).to_have_text(PAGES[path])
    if path == "/":
        read_rows(page, PAGE_SIZE)
    now = stack.inspect("admin", "{{.Id}} {{.State.StartedAt}} {{.RestartCount}}")
    assert now == running, "the admin container was restarted"


def test_refresh_shows_an_outage_that_starts_later(stack, filled_shop, page):
    page.goto("/stock")
    expect(rows(page).first).to_be_visible()
    stack.take_down("inventory-postgres", "stopped")
    try:
        refresh(page)
        expect(alerts(page)).to_contain_text(FAILURES["inventory-postgres"][1])
    finally:
        stack.bring_back("inventory-postgres")
