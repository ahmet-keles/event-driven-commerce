import pytest
from conftest import alerts, expect_nothing_ran, heading, refresh, visible_text
from playwright.sync_api import expect
from stack import (
    FACTS,
    FAILED_AT_TEXT,
    IMAGE_TAG,
    SCRIPT_TAG,
    envelope,
    save_dead_letter,
    wait_until,
)

SEND = "uv run python scripts/dead_letters.py send "
READ_MESSAGES = """([command]) => {
    const codes = [...document.querySelectorAll('code')]
        .filter(code => code.textContent.trim().startsWith(command));
    return codes.map(code => {
        let block = code;
        while (block.parentElement !== document.body
            && codes.filter(other => block.parentElement.contains(other)).length === 1) {
            block = block.parentElement;
        }
        return {
            command: code.textContent.trim(),
            text: block.textContent.replace(/\\s+/g, ' '),
            links: [...block.querySelectorAll('a')]
                .map(link => [link.textContent.trim(), link.getAttribute('href')])
                .filter(([, href]) => href.includes('/orders/')),
        };
    });
}"""


def commands(page):
    return page.locator("code").filter(has_text=SEND, visible=True)


def read_messages(page, count):
    expect(commands(page)).to_have_count(count)
    found = page.evaluate(READ_MESSAGES, [SEND])
    return {message["command"].removeprefix(SEND): message for message in found}


def api_messages(admin):
    messages = admin.json("/api/dead-letters")["messages"]
    assert all(set(message) == {"id", *FACTS, "orderExists"} for message in messages)
    assert len({message["id"] for message in messages}) == len(messages)
    return {message["id"]: message for message in messages}


def existing_orders(stack):
    return {order for (order,) in stack.rows("postgres", "SELECT id::text FROM orders")}


def test_data_has_the_facts_of_the_real_tool(stack, filled_shop, admin):
    listed = stack.kafka.listed()
    shown = api_messages(admin)
    assert set(filled_shop.dead_letters.values()) <= set(listed)
    assert {key: {f: m[f] for f in FACTS} for key, m in shown.items()} == listed
    orders = existing_orders(stack)
    assert {key: message["orderExists"] for key, message in shown.items()} == {
        key: facts["order"] in orders for key, facts in listed.items()
    }


@pytest.mark.parametrize(
    ("name", "facts"),
    [
        ("malformed json", {"event": "unknown", "reason": "Malformed order event envelope"}),
        ("json list", {"event": "unknown", "order": "key-of-a-list"}),
        ("empty message", {"event": "unknown", "order": "unknown"}),
        ("order id is no uuid", {"event": "ORDER_CREATED", "order": "order-42"}),
        ("order id is a number", {"order": "42"}),
        ("odd reason", {"reason": "first line second \ufffd line"}),
        ("inventory", {"event": "INVENTORY_RESERVED", "failed": FAILED_AT_TEXT}),
        ("payment", {"event": "PAYMENT_COMPLETED", "service": "inventory-service"}),
    ],
)
def test_odd_message_is_listed(filled_shop, admin, name, facts):
    message = api_messages(admin)[filled_shop.dead_letters[name]]
    assert {key: message[key] for key in facts} == facts


def test_message_that_a_real_service_gave_up_on(stack, filled_shop, admin):
    before = set(stack.kafka.listed())
    key = "really-broken"
    stack.kafka.write("order.events", 0, key, b"{broken")
    new = wait_for_messages(stack, before, 2)
    shown = api_messages(admin)
    assert {shown[message]["service"] for message in new} == {
        "inventory-service",
        "payment-service",
    }
    for message in new:
        assert shown[message]["order"] == key
        assert "Malformed order event envelope" in shown[message]["reason"]


def wait_for_messages(stack, before, count):
    def arrived():
        new = set(stack.kafka.listed()) - before
        return new if len(new) == count else None

    return wait_until(arrived, f"there are not {count} new dead letters", 60)


def test_page_shows_every_message_with_its_command(stack, filled_shop, page):
    listed = stack.kafka.listed()
    page.goto("/dead-letters")
    shown = read_messages(page, len(listed))
    assert set(shown) == set(listed)
    for key, facts in listed.items():
        for value in (key, *facts.values()):
            assert value in shown[key]["text"], f"{value} is not shown with {key}"
    expect(page.get_by_text("No messages are waiting.").filter(visible=True)).to_have_count(0)
    expect(alerts(page)).to_have_count(0)


def test_only_an_existing_order_has_a_link(stack, filled_shop, page):
    listed = stack.kafka.listed()
    orders = existing_orders(stack)
    page.goto("/dead-letters")
    shown = read_messages(page, len(listed))
    for key, facts in listed.items():
        order = facts["order"]
        expected = [[order, f"/orders/{order}"]] if order in orders else []
        assert shown[key]["links"] == expected, key
    order = filled_shop.orders["paid"].id
    page.get_by_role("link", name=order, exact=True).first.click()
    expect(heading(page)).to_have_text(f"Order {order}")


def test_message_that_was_sent_back_is_hidden(stack, filled_shop, admin, page):
    order = filled_shop.orders["paid"].id
    waiting, sent = (save_dead_letter(stack, envelope(order), order) for _ in range(2))
    assert {waiting, sent} <= set(api_messages(admin))
    page.goto("/dead-letters")
    before = read_messages(page, len(stack.kafka.listed()))
    assert {waiting, sent} <= set(before)

    result = stack.kafka.tool("send", sent)

    assert result.returncode == 0, result.stderr
    assert sent not in api_messages(admin)
    refresh(page)
    after = read_messages(page, len(before) - 1)
    assert waiting in after and sent not in after


def test_html_in_a_message_is_text(filled_shop, page):
    page.goto("/dead-letters")
    expect(commands(page).first).to_be_visible()
    text = visible_text(page)
    assert IMAGE_TAG.format("letter") in text
    assert SCRIPT_TAG.format("letter") in text
    expect_nothing_ran(page)


def test_reading_messages_leaves_no_trace_in_kafka(stack, filled_shop, admin):
    before = stack.settled_snapshot()
    assert any(name.startswith("__consumer_offsets/") for name in before["topics"])
    for _ in range(3):
        api_messages(admin)
    after = stack.snapshot()
    assert after["topics"] == before["topics"]
    assert after["groups"] == before["groups"]
