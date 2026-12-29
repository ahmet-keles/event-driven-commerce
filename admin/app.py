import os
import re
import socket
import threading
from contextlib import contextmanager
from datetime import datetime
from uuid import UUID

import psycopg
from confluent_kafka import Consumer, KafkaException
from dead_letters import CLIENT_SETTINGS, ORIGINAL_TOPICS, describe, read_dead_letters
from flask import Flask, abort, jsonify, request
from psycopg.rows import dict_row

PAGE_SIZE = 50
CONNECT_SECONDS = 4
READ_SECONDS = 5
KAFKA_SECONDS = 8
UNFINISHED = "(status = 'PENDING' AND NOT submitted)"
LISTS = {"submitted": f"NOT {UNFINISHED}", "not-submitted": UNFINISHED}
ORDER_FIELDS = """
    id::text,
    to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') AS "createdAt",
    status,
    payment_status AS "paymentStatus",
    total_amount::text AS "totalAmount",
    currency
"""

app = Flask(__name__, static_folder="public", static_url_path="")


class SourceDown(Exception):
    pass


def connect(prefix):
    connection = psycopg.connect(
        host=os.environ[f"{prefix}HOST"],
        port=os.environ[f"{prefix}PORT"],
        dbname=os.environ[f"{prefix}DB"],
        user=os.environ[f"{prefix}USER"],
        password=os.environ[f"{prefix}PASSWORD"],
        connect_timeout=CONNECT_SECONDS,
        options="-c default_transaction_read_only=on",
        row_factory=dict_row,
    )
    connection.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ
    return connection


def connect_orders():
    return connect("POSTGRES_")


def connect_inventory():
    return connect("INVENTORY_POSTGRES_")


@contextmanager
def reading(connect_source, error):
    try:
        connection = connect_source()
        # WHY: a frozen database keeps the connection open and never answers, and psycopg has no
        # time limit for that. Cutting the connection ends the wait.
        with socket.socket(fileno=os.dup(connection.fileno())) as line:
            limit = threading.Timer(READ_SECONDS, line.shutdown, [socket.SHUT_RDWR])
            limit.start()
            try:
                with connection:
                    yield connection
            finally:
                limit.cancel()
    except psycopg.OperationalError as problem:
        app.logger.warning("%s: %s", error, problem)
        raise SourceDown(error) from problem


def reading_orders():
    return reading(connect_orders, "order_database_unavailable")


def reading_inventory():
    return reading(connect_inventory, "inventory_database_unavailable")


def parse_id(text):
    parsed = UUID(text)
    if str(parsed) != text.lower():
        raise ValueError(text)
    return parsed


def parse_cursor(text):
    time, _, order_id = text.partition("_")
    created_at = datetime.fromisoformat(time)
    if created_at.tzinfo is None:
        raise ValueError(text)
    return created_at, parse_id(order_id)


def is_id(text):
    try:
        return bool(parse_id(text))
    except ValueError:
        return False


@app.before_request
def refuse_strangers_and_writes():
    host = request.headers.get("Host", "")
    if not re.fullmatch(r"(localhost|127\.0\.0\.1)(:[0-9]+)?", host, re.IGNORECASE):
        abort(400)
    if request.method not in ("GET", "HEAD"):
        abort(405, valid_methods=["GET", "HEAD"])


@app.after_request
def protect(response):
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src data:; frame-ancestors 'none'"
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.errorhandler(SourceDown)
def source_down(problem):
    return jsonify(error=str(problem)), 503


@app.get("/")
@app.get("/not-submitted")
@app.get("/orders/<order_id>")
@app.get("/stock")
@app.get("/dead-letters")
def page(order_id=None):
    return app.send_static_file("index.html")


@app.get("/health")
def health():
    return jsonify(status="UP")


@app.get("/api/orders")
def orders():
    condition = LISTS.get(request.args.get("list"))
    if condition is None:
        return jsonify(error="invalid_list"), 400
    before = request.args.get("before")
    values = [PAGE_SIZE + 1]
    if before is not None:
        try:
            values = [*parse_cursor(before), *values]
        except ValueError:
            return jsonify(error="invalid_before"), 400
        condition += " AND (created_at, id) < (%s, %s)"
    with reading_orders() as connection:
        found = connection.execute(
            f"SELECT {ORDER_FIELDS} FROM orders WHERE {condition} "
            "ORDER BY created_at DESC, orders.id DESC LIMIT %s",
            values,
        ).fetchall()
    shown = found[:PAGE_SIZE]
    more = len(found) > PAGE_SIZE
    return jsonify(
        orders=shown, next=f"{shown[-1]['createdAt']}_{shown[-1]['id']}" if more else None
    )


@app.get("/api/orders/<order_id>")
def order(order_id):
    found = None
    if is_id(order_id):
        with reading_orders() as connection:
            found = connection.execute(
                f"SELECT {ORDER_FIELDS} FROM orders WHERE id = %s", [order_id]
            ).fetchone()
            items = connection.execute(
                'SELECT product_id::text AS "productId", name, quantity,'
                ' unit_price::text AS "unitPrice", (quantity * unit_price)::text AS subtotal'
                " FROM order_items LEFT JOIN products ON products.id = product_id"
                " WHERE order_id = %s ORDER BY name, order_items.id",
                [order_id],
            ).fetchall()
    if found is None:
        return jsonify(error="order_not_found"), 404
    return jsonify(**found, items=items)


@app.get("/api/stock")
def stock():
    with reading_orders() as connection:
        products = connection.execute("SELECT id::text, name FROM products").fetchall()
    with reading_inventory() as connection:
        numbers = {
            row.pop("id"): row
            for row in connection.execute(
                "SELECT product_id::text AS id, available_quantity AS available,"
                " reserved_quantity AS reserved FROM inventory_items"
            )
        }
    missing = {"available": None, "reserved": None}
    products.sort(key=lambda product: (product["name"].casefold(), product["id"]))
    return jsonify(products=[p | numbers.get(p["id"], missing) for p in products])


def waiting_messages():
    consumer = Consumer(
        {
            **CLIENT_SETTINGS,
            "group.id": "admin-page",
            "enable.auto.commit": False,
            "enable.partition.eof": True,
            "auto.offset.reset": "error",
            "fetch.wait.max.ms": 10,
        }
    )
    try:
        topics = consumer.list_topics(timeout=KAFKA_SECONDS).topics
        for original_topic in ORIGINAL_TOPICS:
            dead_letters, sent = read_dead_letters(consumer, topics, original_topic)
            for name, record in dead_letters.items():
                if name not in sent:
                    yield name, describe(name, record)
    finally:
        consumer.close()


def facts(description):
    _, *lines = description.split("\n")
    pairs = (line.split(":", 1) for line in lines)
    return {name.strip(): value.strip() for name, value in pairs}


def existing_orders(ids):
    with reading_orders() as connection:
        rows = connection.execute(
            "SELECT id::text FROM orders WHERE id = ANY(%s::uuid[])", [ids]
        ).fetchall()
    return {row["id"] for row in rows}


@app.get("/api/dead-letters")
def dead_letters():
    # WHY: the reading code of dead_letters.py ends its program when Kafka stops answering.
    try:
        messages = [{"id": name, **facts(text)} for name, text in waiting_messages()]
    except (KafkaException, SystemExit) as problem:
        app.logger.warning("Kafka: %s", problem)
        raise SourceDown("kafka_unavailable") from problem
    try:
        existing = existing_orders([m["order"] for m in messages if is_id(m["order"])])
    except SourceDown:
        existing = None
    for message in messages:
        message["orderExists"] = None if existing is None else message["order"].lower() in existing
    return jsonify(messages=messages)
