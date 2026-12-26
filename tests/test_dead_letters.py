import json
import os
import re
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path

import pytest
from conftest import PARTITIONS, free_port

TOOL = Path(__file__).resolve().parent.parent / "scripts" / "dead_letters.py"
ORDER = "9b1c2d3e-4f50-6172-8394-000000000021"
OTHER_ORDER = "9b1c2d3e-4f50-6172-8394-000000000026"
OCCURRED_AT = "2025-12-30T12:00:00Z"
ORIGINAL_AT = 1767182400000
FAILED_AT = 1767268800000
FAILED_ON = "2026-01-01"
ORIGINAL_PARTITION = 2
DLT_PARTITION = 1


def run_tool(address, *args):
    assert TOOL.is_file(), f"{TOOL} does not exist"
    return subprocess.run(
        [sys.executable, str(TOOL), *args],
        env={**os.environ, "KAFKA_BOOTSTRAP_SERVERS": address},
        capture_output=True,
        text=True,
        timeout=180,
    )


def listed_ids(kafka):
    result = run_tool(kafka.address, "list")
    assert result.returncode == 0, result.stderr
    return set(re.findall(r"[\w.]+\.DLT/\d+/\d+", result.stdout))


def assert_clear_error(result):
    # WHY: librdkafka prints its own log lines, starting with %, to stderr.
    message = [line for line in result.stderr.splitlines() if not line.startswith("%")]
    assert result.returncode != 0
    assert "".join(message).strip()
    assert "Traceback" not in result.stderr


def event(event_type, order):
    return json.dumps(
        {
            "eventId": "0f0d1a2b-3c4d-5e6f-7081-92a3b4c5d6e7",
            "aggregateType": "Order",
            "aggregateId": order,
            "eventType": event_type,
            "payload": json.dumps({"orderId": order, "note": "Grüße"}),
            "occurredAt": OCCURRED_AT,
        },
        ensure_ascii=False,
    ).encode()


def spring_headers(topic, partition, offset, service, reason, carried=()):
    """What Spring Kafka 4.1.1 writes. It keeps headers the failed record already had."""
    wrapper = "org.springframework.kafka.listener.ListenerExecutionFailedException"
    message = "Listener method 'public void consume(java.lang.String)' threw exception"
    return [
        *[(name, value) for name, value in carried if "dlt-exception" not in name],
        ("kafka_dlt-exception-fqcn", wrapper.encode()),
        ("kafka_dlt-exception-cause-fqcn", b"java.lang.IllegalStateException"),
        ("kafka_dlt-exception-message", f"{message}; {reason}".encode()),
        ("kafka_dlt-exception-stacktrace", f"{wrapper}: {message}\n\tat Consumer.java".encode()),
        ("kafka_dlt-original-topic", topic.encode()),
        ("kafka_dlt-original-partition", struct.pack(">i", partition)),
        ("kafka_dlt-original-offset", struct.pack(">q", offset)),
        ("kafka_dlt-original-timestamp", struct.pack(">q", ORIGINAL_AT)),
        ("kafka_dlt-original-timestamp-type", b"CreateTime"),
        ("kafka_dlt-original-consumer-group", service.encode()),
    ]


def dead_letter(
    kafka,
    topic="order.events",
    order=ORDER,
    value=None,
    service="inventory-service",
    reason="database is down",
):
    value = value or event("ORDER_ITEM_ADDED", order)
    offset = kafka.write(topic, ORIGINAL_PARTITION, order, value, timestamp=ORIGINAL_AT)
    headers = spring_headers(topic, ORIGINAL_PARTITION, offset, service, reason)
    dlt = f"{topic}.DLT"
    dlt_offset = kafka.write(dlt, DLT_PARTITION, order, value, headers, FAILED_AT)
    return f"{dlt}/{DLT_PARTITION}/{dlt_offset}"


def fail_again(kafka, sent):
    headers = spring_headers(
        sent.topic(),
        sent.partition(),
        sent.offset(),
        "payment-service",
        "still down",
        carried=sent.headers() or [],
    )
    dlt = f"{sent.topic()}.DLT"
    offset = kafka.write(dlt, DLT_PARTITION, sent.key(), sent.value(), headers, FAILED_AT)
    return f"{dlt}/{DLT_PARTITION}/{offset}"


def original_topic_end(kafka):
    return kafka.end_offsets()["order.events", ORIGINAL_PARTITION]


@pytest.mark.parametrize(
    "topic, event_type, service",
    [
        ("order.events", "ORDER_CONFIRMED", "payment-service"),
        ("inventory.events", "INVENTORY_RESERVED", "order-service"),
        ("payment.events", "PAYMENT_COMPLETED", "order-service"),
    ],
)
def test_list_shows_the_details_of_a_message(kafka, topic, event_type, service):
    value = event(event_type, ORDER)
    dead_letter_id = dead_letter(kafka, topic, value=value, service=service, reason="lock timeout")

    result = run_tool(kafka.address, "list")

    assert result.returncode == 0, result.stderr
    for detail in [dead_letter_id, event_type, ORDER, FAILED_ON, service, "lock timeout"]:
        assert detail in result.stdout


def test_list_shows_messages_from_all_three_topics(kafka):
    waiting = {
        dead_letter(kafka, "order.events"),
        dead_letter(kafka, "order.events", OTHER_ORDER),
        dead_letter(kafka, "inventory.events"),
        dead_letter(kafka, "payment.events"),
    }

    assert listed_ids(kafka) == waiting


@pytest.mark.parametrize("value", [b"not json {", b"[]"])
def test_list_shows_a_message_that_is_not_an_event(kafka, value):
    dead_letter_id = dead_letter(kafka, value=value, reason="Malformed event")

    result = run_tool(kafka.address, "list")

    assert result.returncode == 0, result.stderr
    for detail in [dead_letter_id, "inventory-service", "Malformed event"]:
        assert detail in result.stdout


def test_list_with_nothing_waiting_succeeds(kafka):
    assert listed_ids(kafka) == set()


def test_list_changes_nothing_in_kafka(kafka):
    dead_letter(kafka)
    before = kafka.end_offsets()

    listed_ids(kafka)

    assert "__consumer_offsets" in {topic for topic, _ in before}
    assert kafka.end_offsets() == before


def test_list_does_not_create_a_missing_topic(kafka):
    waiting = dead_letter(kafka)
    kafka.admin.delete_topics(["payment.events.DLT"])["payment.events.DLT"].result(30)

    assert listed_ids(kafka) == {waiting}
    # WHY: Kafka creates topics in the background, shortly after it has answered.
    time.sleep(2)
    assert "payment.events.DLT" not in kafka.topics()


def test_send_puts_the_same_message_on_the_original_partition(kafka):
    assert zlib.crc32(ORDER.encode()) % PARTITIONS != ORIGINAL_PARTITION
    dead_letter_id = dead_letter(kafka)
    before = kafka.end_offsets()

    result = run_tool(kafka.address, "send", dead_letter_id)

    assert result.returncode == 0, result.stderr
    assert "sent" in result.stdout.lower()
    start = before["order.events", ORIGINAL_PARTITION]
    [sent] = kafka.read("order.events", ORIGINAL_PARTITION, start)
    assert sent.key() == ORDER.encode()
    assert sent.value() == event("ORDER_ITEM_ADDED", ORDER)
    assert kafka.end_offsets() == {**before, ("order.events", ORIGINAL_PARTITION): start + 1}


def test_only_the_sent_message_leaves_the_list(kafka):
    before, chosen, after = dead_letter(kafka), dead_letter(kafka), dead_letter(kafka)
    elsewhere = dead_letter(kafka, "payment.events")

    result = run_tool(kafka.address, "send", chosen)

    assert result.returncode == 0, result.stderr
    assert listed_ids(kafka) == {before, after, elsewhere}


def test_a_sent_message_that_fails_again_is_a_new_message(kafka):
    first = dead_letter(kafka)
    start = original_topic_end(kafka)
    assert run_tool(kafka.address, "send", first).returncode == 0
    [sent] = kafka.read("order.events", ORIGINAL_PARTITION, start)

    second = fail_again(kafka, sent)
    assert listed_ids(kafka) == {second}
    details = run_tool(kafka.address, "list").stdout
    assert "payment-service" in details and "still down" in details
    assert "inventory-service" not in details

    assert run_tool(kafka.address, "send", second).returncode == 0
    assert original_topic_end(kafka) == start + 2
    assert listed_ids(kafka) == set()


@pytest.mark.parametrize(
    "bad_id",
    [
        "order.events.DLT/1/{next_offset}",
        "order.events.DLT/99/0",
        "",
        "order.events.DLT",
        "order.events.DLT/1",
        "order.events.DLT/x/1",
        "order.events.DLT/1/x",
        "order.events.DLT/1/-1",
        "order.events.DLT/1/0/0",
        "order.events/2/{original_offset}",
        "unknown.events.DLT/0/0",
    ],
)
def test_send_refuses_a_bad_id(kafka, bad_id):
    waiting = dead_letter(kafka)
    before = kafka.end_offsets()
    next_offset = before["order.events.DLT", DLT_PARTITION]
    original_offset = before["order.events", ORIGINAL_PARTITION] - 1
    bad_id = bad_id.format(next_offset=next_offset, original_offset=original_offset)

    result = run_tool(kafka.address, "send", bad_id)

    assert_clear_error(result)
    assert listed_ids(kafka) == {waiting}
    assert kafka.end_offsets() == before


def test_send_refuses_a_message_already_sent_back(kafka):
    dead_letter_id = dead_letter(kafka)
    assert run_tool(kafka.address, "send", dead_letter_id).returncode == 0
    before = kafka.end_offsets()

    result = run_tool(kafka.address, "send", dead_letter_id)

    assert_clear_error(result)
    assert kafka.end_offsets() == before


def test_send_without_confirmation_says_the_result_is_unknown(kafka):
    dead_letter_id = dead_letter(kafka)
    start = original_topic_end(kafka)

    result = run_tool(kafka.proxy.address, "send", dead_letter_id)

    assert kafka.proxy.dropping.is_set()
    assert_clear_error(result)
    assert "sent" not in result.stdout.lower()
    assert "unknown" in result.stderr.lower()
    assert "list" in result.stderr.lower()
    assert original_topic_end(kafka) > start
    assert listed_ids(kafka) == set()


def test_send_refuses_a_message_without_its_original_partition(kafka):
    headers = [
        (name, value)
        for name, value in spring_headers("order.events", 0, 0, "inventory-service", "down")
        if name != "kafka_dlt-original-partition"
    ]
    value = event("ORDER_ITEM_ADDED", ORDER)
    offset = kafka.write("order.events.DLT", DLT_PARTITION, ORDER, value, headers, FAILED_AT)
    dead_letter_id = f"order.events.DLT/{DLT_PARTITION}/{offset}"
    before = kafka.end_offsets()

    result = run_tool(kafka.address, "send", dead_letter_id)

    assert_clear_error(result)
    assert not result.stdout.strip()
    assert kafka.end_offsets() == before
    assert listed_ids(kafka) == {dead_letter_id}


def test_list_is_an_error_when_kafka_stops_answering_halfway(kafka):
    dead_letter(kafka, "order.events")
    dead_letter(kafka, "payment.events")
    kafka.proxy.stall_topic = "payment.events.DLT"

    result = run_tool(kafka.proxy.address, "list")

    assert kafka.proxy.stalled.is_set()
    assert_clear_error(result)
    assert not result.stdout.strip()


@pytest.mark.parametrize("command", [["list"], ["send", "order.events.DLT/1/0"]])
def test_an_unreachable_kafka_is_an_error(command):
    result = run_tool(f"127.0.0.1:{free_port()}", *command)

    assert_clear_error(result)
    assert not result.stdout.strip()
