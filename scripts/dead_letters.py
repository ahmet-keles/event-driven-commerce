import argparse
import json
import os
import re
import struct
import sys
from datetime import UTC, datetime

from confluent_kafka import Consumer, KafkaError, KafkaException, Producer, TopicPartition

ORIGINAL_TOPICS = ["order.events", "inventory.events", "payment.events"]
SENT_MARK = "dead-letter-id"
CLIENT_SETTINGS = {
    "bootstrap.servers": os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:29092"),
    "allow.auto.create.topics": False,
    "log_level": 0,
}


def read_topic(consumer, topics, topic):
    if topic not in topics:
        return
    if topics[topic].error:
        raise KafkaException(topics[topic].error)
    for partition in topics[topic].partitions:
        incomplete = f"Kafka stopped answering while reading {topic}/{partition}. Try again."
        offsets = consumer.get_watermark_offsets(TopicPartition(topic, partition), timeout=10)
        if offsets is None:
            sys.exit(incomplete)
        position, end = offsets
        consumer.assign([TopicPartition(topic, partition, position)])
        while position < end:
            record = consumer.poll(10)
            if record is None:
                sys.exit(incomplete)
            if record.error() is None:
                yield record
                position = record.offset() + 1
            elif record.error().code() == KafkaError._PARTITION_EOF:
                position = record.offset()
            else:
                raise KafkaException(record.error())


def read_dead_letters(consumer, topics, original_topic):
    dead_letters = {
        f"{record.topic()}/{record.partition()}/{record.offset()}": record
        for record in read_topic(consumer, topics, f"{original_topic}.DLT")
    }
    if not dead_letters:
        return {}, set()
    marks = {last_headers(r).get(SENT_MARK) for r in read_topic(consumer, topics, original_topic)}
    return dead_letters, {name for name in dead_letters if name.encode() in marks}


def last_headers(record):
    return dict(record.headers() or [])


def readable(value):
    text = value.decode(errors="replace") if isinstance(value, bytes) else str(value or "")
    printable = "".join(char if char.isprintable() else " " for char in text)
    return " ".join(printable.split()) or "unknown"


def parse_event(record):
    try:
        event = json.loads(record.value() or b"")
    except (ValueError, RecursionError):
        return {}
    return event if isinstance(event, dict) else {}


def failure_time(record):
    _, milliseconds = record.timestamp()
    return f"{datetime.fromtimestamp(milliseconds / 1000, UTC):%Y-%m-%d %H:%M:%S} UTC"


def describe(dead_letter_id, record):
    event, headers = parse_event(record), last_headers(record)
    return "\n".join(
        [
            dead_letter_id,
            f"  event:   {readable(event.get('eventType'))}",
            f"  order:   {readable(event.get('aggregateId') or record.key())}",
            f"  failed:  {failure_time(record)}",
            f"  service: {readable(headers.get('kafka_dlt-original-consumer-group'))}",
            f"  reason:  {readable(headers.get('kafka_dlt-exception-message'))}",
        ]
    )


def list_waiting(consumer):
    topics = consumer.list_topics(timeout=10).topics
    waiting = []
    for original_topic in ORIGINAL_TOPICS:
        dead_letters, sent = read_dead_letters(consumer, topics, original_topic)
        waiting += [describe(name, dead_letters[name]) for name in dead_letters if name not in sent]
    print("\n\n".join(waiting) or "No messages are waiting.")


def send_back(consumer, dead_letter_id):
    match = re.fullmatch(r"(.+)\.DLT/[0-9]+/[0-9]+", dead_letter_id)
    if not match or match[1] not in ORIGINAL_TOPICS:
        sys.exit(f"{dead_letter_id!r} is not a dead letter ID. Example: order.events.DLT/1/42")
    original_topic = match[1]
    topics = consumer.list_topics(timeout=10).topics
    dead_letters, sent = read_dead_letters(consumer, topics, original_topic)
    if dead_letter_id not in dead_letters:
        sys.exit(f"{dead_letter_id} does not exist. Nothing was sent.")
    if dead_letter_id in sent:
        sys.exit(f"{dead_letter_id} was already sent back. Nothing was sent.")

    record = dead_letters[dead_letter_id]
    header = last_headers(record).get("kafka_dlt-original-partition") or b""
    partition = struct.unpack(">i", header)[0] if len(header) == 4 else None
    if original_topic not in topics or partition not in topics[original_topic].partitions:
        sys.exit(f"The original partition of {dead_letter_id} is unknown. Nothing was sent.")
    deliver(record, dead_letter_id, original_topic, partition)


def deliver(record, dead_letter_id, topic, partition):
    kept_headers = [
        (name, value)
        for name, value in record.headers() or []
        if name != SENT_MARK and not name.startswith("kafka_dlt-")
    ]
    reports = []
    producer = Producer(
        {**CLIENT_SETTINGS, "enable.idempotence": True, "delivery.timeout.ms": 30000}
    )
    producer.produce(
        topic,
        partition=partition,
        key=record.key(),
        value=record.value(),
        headers=[*kept_headers, (SENT_MARK, dead_letter_id.encode())],
        on_delivery=lambda error, message: reports.append(error),
    )
    try:
        producer.flush(40)
    except KeyboardInterrupt:
        pass
    if not reports or reports[0] is not None:
        reason = reports[0].str() if reports else "no answer from Kafka"
        sys.exit(
            f"Result unknown for {dead_letter_id}: {reason}.\n"
            "It may or may not be on the original topic. Run the list again before retrying."
        )
    print(f"Sent {dead_letter_id} to {topic}/{partition}.")


def main():
    parser = argparse.ArgumentParser(description="List dead letters and send one back.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show the messages that are waiting")
    send = commands.add_parser("send", help="send one message back to its original topic")
    send.add_argument("id", help="for example order.events.DLT/1/42")
    arguments = parser.parse_args()

    consumer = Consumer(
        {
            **CLIENT_SETTINGS,
            "group.id": "dead-letters-tool",
            "enable.auto.commit": False,
            "enable.partition.eof": True,
            "auto.offset.reset": "error",
        }
    )
    try:
        if arguments.command == "list":
            list_waiting(consumer)
        else:
            send_back(consumer, arguments.id)
    except KafkaException as error:
        sys.exit(f"Kafka error, nothing was changed: {error.args[0].str()}")
    finally:
        consumer.close()


if __name__ == "__main__":
    main()
