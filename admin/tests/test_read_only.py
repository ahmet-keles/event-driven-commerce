import json

import pytest
from conftest import PAGES, every_address, expect_text, heading, refresh, rows, show_older
from playwright.sync_api import expect
from stack import PAGE_SIZE, docker

READ_ONLY = "25006"
TRY_WRITES = """
import json, sys
import psycopg
import app
name, table, statements = json.loads(sys.argv[1])
results = {}
for statement in [f"SELECT count(*) FROM {table}", *statements]:
    connection = getattr(app, name)()
    try:
        connection.execute(statement)
        connection.commit()
        results[statement] = "done"
    except psycopg.Error as error:
        results[statement] = error.sqlstate
    finally:
        connection.close()
print(json.dumps(results))
"""


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE"])
def test_every_other_method_is_refused(filled_shop, admin, method):
    addresses = every_address(admin, filled_shop)
    body = None if method == "TRACE" else '{"status": "CANCELLED"}'
    answers = {path: admin.request(path, method, body).status for path in addresses}
    assert answers == dict.fromkeys(addresses, 405)


def test_head_answers_like_get_without_a_body(filled_shop, admin):
    for path in every_address(admin, filled_shop):
        answer = admin.request(path, "HEAD")
        assert (answer.status, answer.body) == (200, b""), path


@pytest.mark.parametrize(
    ("connect", "table"),
    [("connect_orders", "orders"), ("connect_inventory", "inventory_items")],
)
def test_connections_of_the_page_cannot_write(stack, admin, connect, table):
    writes = [
        f"INSERT INTO {table} SELECT * FROM {table} WHERE false",
        f"UPDATE {table} SET version = version WHERE false",
        f"DELETE FROM {table} WHERE false",
        f"SELECT 1 FROM {table} FOR UPDATE",
        "CREATE TABLE written_by_admin (id int)",
    ]
    result = docker(
        "exec",
        stack.container("admin"),
        "python",
        "-c",
        TRY_WRITES,
        json.dumps([connect, table, writes]),
    )
    assert result.returncode == 0, result.stderr
    outcome = json.loads(result.stdout.splitlines()[-1])
    assert outcome == {f"SELECT count(*) FROM {table}": "done", **dict.fromkeys(writes, READ_ONLY)}


def test_using_every_page_changes_nothing(stack, filled_shop, admin, page):
    order = filled_shop.orders["many items"].id
    before = stack.settled_snapshot()

    for path, title in PAGES.items():
        page.goto(path)
        expect(heading(page)).to_have_text(title)
        expect(page.locator("table td, code").filter(visible=True).first).to_be_visible()
        refresh(page)
        page.wait_for_load_state("networkidle")
    page.goto("/")
    expect(rows(page)).to_have_count(PAGE_SIZE)
    show_older(page).click()
    expect(rows(page)).to_have_count(2 * PAGE_SIZE)
    page.goto(f"/orders/{order}")
    expect(rows(page)).to_have_count(5)
    page.goto("/orders/not-an-id")
    expect_text(page, "Order not found")
    for path in every_address(admin, filled_shop):
        assert admin.request(path).status == 200
        for method in ("HEAD", "POST", "PUT", "PATCH", "DELETE"):
            admin.request(path, method, '{"status": "CANCELLED"}')

    assert stack.settled_snapshot() == before
