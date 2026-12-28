"""Checks the test data and the real services, without the admin page.

When these fail, the other tests prove nothing.
"""
import time

from stack import (
    COMBINATIONS,
    FAILED_AT_TEXT,
    PAGE_SIZE,
    database_orders,
    envelope,
    save_dead_letter,
)


def test_orders_are_stored_as_wanted(stack, filled_shop):
    stored = {facts[0]: facts for facts in database_orders(stack, "submitted")}
    unfinished = {facts[0]: facts for facts in database_orders(stack, "not-submitted")}
    for name in COMBINATIONS:
        order = filled_shop.orders[name]
        right, wrong = (unfinished, stored) if name == "being-assembled" else (stored, unfinished)
        assert right[order.id] == order.facts
        assert order.id not in wrong
    assert {o.id for o in filled_shop.bulk} <= set(stored)
    times = [facts[1] for facts in database_orders(stack, "submitted")]
    assert times[PAGE_SIZE - 1] == times[PAGE_SIZE]
    assert times[2 * PAGE_SIZE - 1] == times[2 * PAGE_SIZE]


def test_dead_letters_are_listed_by_the_real_tool(stack, filled_shop):
    listed = stack.kafka.listed()
    assert set(filled_shop.dead_letters.values()) <= set(listed)
    broken = listed[filled_shop.dead_letters["malformed json"]]
    assert broken == {
        "event": "unknown",
        "order": filled_shop.orders["paid"].id,
        "failed": FAILED_AT_TEXT,
        "service": "inventory-service",
        "reason": "Malformed order event envelope",
    }


def test_real_tool_sends_a_test_message_back(stack, filled_shop):
    order = filled_shop.orders["paid"].id
    message = save_dead_letter(stack, envelope(order), order)
    before = stack.kafka.listed()
    result = stack.kafka.tool("send", message)
    assert result.returncode == 0, result.stderr
    time.sleep(5)
    assert set(before) - set(stack.kafka.listed()) == {message}
    assert set(stack.kafka.listed()) < set(before), "a running service refused the test message"


def test_running_services_leave_the_test_data_alone(stack, filled_shop):
    before = stack.settled_snapshot()
    time.sleep(10)
    assert stack.snapshot() == before


def test_real_services_make_both_kinds_of_real_orders(stack, filled_shop):
    paid = filled_shop.place_order(filled_shop.products["mug"], 1)
    refused = filled_shop.place_order(filled_shop.products["sold out"], 1, submit=False)
    filled_shop.wait_for_order(paid, "CONFIRMED", "COMPLETED", True)
    filled_shop.wait_for_order(refused, "CANCELLED", "NOT_STARTED", False)
