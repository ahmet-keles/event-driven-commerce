import http.client
import json
import os
import re
import struct
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import psycopg
from confluent_kafka import KafkaException, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, OffsetSpec

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "scripts" / "dead_letters.py"
DATABASES = ["postgres", "inventory-postgres", "payment-postgres"]
ANSWER_LIMIT = 20
PAGE_SIZE = 50
# WHY: Kafka deletes messages older than 7 days while the tests run, so they need a recent time.
FAILED_AT = datetime.now(UTC).replace(microsecond=750_000) - timedelta(hours=1)
FAILED_AT_TEXT = f"{FAILED_AT:%Y-%m-%d %H:%M:%S} UTC"
IMAGE_TAG = "<img src=x onerror=\"window.injected='{0}'\">"
SCRIPT_TAG = "<script>window.injected='{0}'</script>"
FACTS = ["event", "order", "failed", "service", "reason"]

COMBINATIONS = {
    "being-assembled": ("PENDING", "NOT_STARTED", False),
    "waiting-for-stock": ("PENDING", "NOT_STARTED", True),
    "waiting-for-payment": ("CONFIRMED", "PENDING", True),
    "paid": ("CONFIRMED", "COMPLETED", True),
    "free": ("CONFIRMED", "NOT_REQUIRED", True),
    "payment-declined": ("CANCELLED", "FAILED", True),
    "out-of-stock": ("CANCELLED", "NOT_STARTED", True),
    "out-of-stock-before-submit": ("CANCELLED", "NOT_STARTED", False),
}


def docker(*args, timeout=90):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def docker_output(*args, timeout=90):
    result = docker(*args, timeout=timeout)
    assert result.returncode == 0, f"docker {' '.join(args)}: {result.stderr.strip()}"
    return result.stdout.strip()


def wait_until(check, what, limit=60, pause=0.5):
    deadline = time.monotonic() + limit
    while True:
        if result := check():
            return result
        assert time.monotonic() < deadline, f"after {limit} seconds, {what}"
        time.sleep(pause)


@dataclass
class Answer:
    status: int
    headers: dict
    body: bytes
    seconds: float

    @property
    def text(self):
        return self.body.decode()

    def json(self):
        assert self.headers.get("content-type", "").startswith("application/json"), self.headers
        return json.loads(self.body)


@dataclass
class Site:
    address: str

    @property
    def url(self):
        return f"http://{self.address}"

    def request(self, path, method="GET", body=None, headers=None, timeout=45):
        begin = time.monotonic()
        connection = http.client.HTTPConnection(self.address, timeout=timeout)
        try:
            connection.request(method, path, body=body, headers=headers or {})
            response = connection.getresponse()
            content = response.read()
        finally:
            connection.close()
        found = {name.lower(): value for name, value in response.getheaders()}
        return Answer(response.status, found, content, time.monotonic() - begin)

    def json(self, path):
        answer = self.request(path)
        assert answer.status == 200, f"{path} answered {answer.status}: {answer.text[:300]}"
        return answer.json()

    def post(self, path, body=None):
        answer = self.request(
            path, "POST", json.dumps(body or {}), {"Content-Type": "application/json"}
        )
        assert answer.status in (200, 201), f"{path} answered {answer.status}: {answer.text}"
        return answer.json()


class Kafka:
    def __init__(self, address):
        self.address = address
        self.admin = AdminClient({"bootstrap.servers": address, "log_level": 0})

    def write(self, topic, partition, key, value, headers=(), timestamp=FAILED_AT):
        delivered = []
        producer = Producer({"bootstrap.servers": self.address, "log_level": 0})
        producer.produce(
            topic,
            partition=partition,
            key=key,
            value=value,
            headers=list(headers),
            timestamp=int(timestamp.timestamp() * 1000),
            on_delivery=lambda error, message: delivered.append((error, message)),
        )
        producer.flush(30)
        [(error, message)] = delivered
        assert error is None, error
        return message.offset()

    def answers(self):
        try:
            return bool(AdminClient(
                {"bootstrap.servers": self.address, "log_level": 0}
            ).list_topics(timeout=3).topics)
        except KafkaException:
            return False

    def offsets(self):
        topics = self.admin.list_topics(timeout=10).topics
        partitions = [
            TopicPartition(name, number)
            for name, topic in topics.items()
            for number in topic.partitions
        ]
        first = self.admin.list_offsets({p: OffsetSpec.earliest() for p in partitions})
        last = self.admin.list_offsets({p: OffsetSpec.latest() for p in partitions})
        return {
            f"{p.topic}/{p.partition}": (first[p].result(10).offset, last[p].result(10).offset)
            for p in partitions
        }

    def groups(self):
        listed = self.admin.list_consumer_groups(request_timeout=10).result(15)
        assert not listed.errors, listed.errors
        return sorted(group.group_id for group in listed.valid)

    def tool(self, *args):
        return subprocess.run(
            [sys.executable, str(TOOL), *args],
            env={**os.environ, "KAFKA_BOOTSTRAP_SERVERS": self.address},
            capture_output=True,
            text=True,
            timeout=120,
        )

    def listed(self):
        result = self.tool("list")
        assert result.returncode == 0, result.stderr
        if result.stdout.strip() == "No messages are waiting.":
            return {}
        messages = {}
        for block in result.stdout.rstrip("\n").split("\n\n"):
            dead_letter_id, *lines = block.split("\n")
            facts = dict(re.fullmatch(r"  (\w+): +(.*)", line).groups() for line in lines)
            assert list(facts) == FACTS, block
            messages[dead_letter_id] = facts
        return messages


class Stack:
    def __init__(self, project):
        self.project = project

    def container(self, service):
        return f"{self.project}-{service}-1"

    def exists(self, service):
        return docker("inspect", self.container(service)).returncode == 0

    def inspect(self, service, template):
        return docker_output("inspect", "-f", template, self.container(service))

    def addresses(self, service):
        lines = docker_output("port", self.container(service)).splitlines()
        return dict(line.split(" -> ") for line in lines)

    def site(self, service, port):
        return Site(self.addresses(service)[f"{port}/tcp"])

    @property
    def order_api(self):
        return self.site("order-service", 8080)

    @property
    def kafka(self):
        return Kafka(self.addresses("kafka")["29092/tcp"])

    def connect(self, service):
        variables = dict(
            line.split("=", 1)
            for line in self.inspect(service, "{{range .Config.Env}}{{println .}}{{end}}").split("\n")
            if "=" in line
        )
        host, port = self.addresses(service)["5432/tcp"].split(":")
        return psycopg.connect(
            host=host,
            port=port,
            dbname=variables["POSTGRES_DB"],
            user=variables["POSTGRES_USER"],
            password=variables["POSTGRES_PASSWORD"],
            autocommit=True,
            connect_timeout=3,
        )

    def rows(self, service, sql, *values):
        with self.connect(service) as connection:
            return connection.execute(sql, values or None).fetchall()

    def run(self, service, sql, *values):
        with self.connect(service) as connection:
            connection.execute(sql, values or None)

    def answers(self, service):
        if not self.addresses(service):
            return False
        if service == "kafka":
            return self.kafka.answers()
        try:
            return self.rows(service, "SELECT 1") == [(1,)]
        except psycopg.OperationalError:
            return False

    def take_down(self, service, way):
        if way == "frozen":
            docker_output("pause", self.container(service))
            assert not self.answers(service), f"{service} still answers"
        else:
            docker_output("stop", "-t", "40", self.container(service))

    def bring_back(self, service):
        paused = self.inspect(service, "{{.State.Paused}}") == "true"
        docker_output("unpause" if paused else "start", self.container(service))
        wait_until(lambda: self.answers(service), f"{service} does not answer again", 120)

    def snapshot(self):
        state = {}
        for service in DATABASES:
            with self.connect(service) as connection:
                tables = connection.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'"
                ).fetchall()
                assert tables, f"{service} has no tables"
                for (table,) in tables:
                    state[f"{service}: {table}"] = connection.execute(
                        "SELECT count(*), md5(string_agg(t::text, '|' ORDER BY t::text)) "
                        f'FROM "{table}" t'
                    ).fetchone()
        kafka = self.kafka
        return {**state, "topics": kafka.offsets(), "groups": kafka.groups()}

    def settled_snapshot(self):
        previous = None

        def unchanged():
            nonlocal previous
            before, previous = previous, self.snapshot()
            return previous if before == previous else None

        return wait_until(unchanged, "the databases or topics still change", 90, pause=3)


@dataclass
class Item:
    product_id: str
    name: str | None
    quantity: int
    unit_price: Decimal

    @property
    def subtotal(self):
        return self.quantity * self.unit_price


@dataclass
class Order:
    status: str
    payment_status: str
    submitted: bool
    created_at: datetime
    items: list = field(default_factory=list)
    total: Decimal = None
    currency: str = "USD"
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    def __post_init__(self):
        if self.total is None:
            self.total = sum((item.subtotal for item in self.items), Decimal("0.00"))

    @property
    def facts(self):
        return self.id, self.created_at, self.status, self.payment_status, self.total, self.currency


def save_orders(stack, orders):
    with stack.connect("postgres") as connection, connection.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO orders (id, customer_id, created_at, status, payment_status, total_amount,"
            " currency, submitted, updated_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())",
            [
                (order.id, str(uuid.uuid4()), *order.facts[1:], order.submitted)
                for order in orders
            ],
        )
        items = [
            (str(uuid.uuid4()), item.product_id, item.quantity, item.unit_price, order.id)
            for order in orders
            for item in order.items
        ]
        if items:
            cursor.executemany(
                "INSERT INTO order_items (id, product_id, quantity, unit_price, order_id) "
                "VALUES (%s, %s, %s, %s, %s)",
                items,
            )


def remove_orders(stack, orders):
    stack.run("postgres", "DELETE FROM orders WHERE id = ANY(%s::uuid[])", [o.id for o in orders])


def save_product(stack, name, price="99.99", available=None, reserved=0):
    product_id = str(uuid.uuid4())
    stack.run("postgres", "INSERT INTO products VALUES (%s, %s, %s, 'USD')", product_id, name, price)
    if available is not None:
        save_stock(stack, product_id, available, reserved)
    return product_id


def save_stock(stack, product_id, available, reserved=0):
    stack.run(
        "inventory-postgres",
        "INSERT INTO inventory_items (product_id, available_quantity, reserved_quantity, updated_at)"
        " VALUES (%s, %s, %s, now())",
        product_id,
        available,
        reserved,
    )


def database_orders(stack, listed):
    """The orders as the database has them, newest first. The list is decided per order here."""
    rows = stack.rows(
        "postgres",
        "SELECT id::text, created_at, status, payment_status, total_amount, currency, submitted "
        "FROM orders ORDER BY created_at DESC, id",
    )
    unfinished = [row for row in rows if row[2] == "PENDING" and not row[6]]
    chosen = unfinished if listed == "not-submitted" else [r for r in rows if r not in unfinished]
    return [row[:6] for row in chosen]


def envelope(order, event_type="ORDER_CREATED"):
    return json.dumps(
        {
            "eventId": str(uuid.uuid4()),
            "aggregateType": "Order",
            "aggregateId": order,
            "eventType": event_type,
            "payload": json.dumps({"orderId": order}),
            "occurredAt": "2026-01-01T11:59:00Z",
        }
    ).encode()


def save_dead_letter(stack, value, key=None, topic="order.events", partition=1, **headers):
    facts = {"service": b"inventory-service", "reason": b"lock timeout", **headers}
    offset = stack.kafka.write(
        f"{topic}.DLT",
        partition,
        key,
        value,
        [
            ("kafka_dlt-original-topic", topic.encode()),
            ("kafka_dlt-original-partition", struct.pack(">i", 2)),
            ("kafka_dlt-original-consumer-group", facts["service"]),
            ("kafka_dlt-exception-message", facts["reason"]),
        ],
    )
    return f"{topic}.DLT/{partition}/{offset}"


class Shop:
    """Rows and messages for exact states. The running services never look at any of them."""

    def __init__(self, stack):
        self.stack = stack
        self.tag = uuid.uuid4().hex[:6]
        self.add_products()
        self.add_orders()
        self.add_dead_letters()

    def add_products(self):
        self.names = {
            "mug": f"Admin mug {self.tag}",
            "sold out": f"Sold out bowl {self.tag}",
            "no record": f"Unstocked lamp {self.tag}",
            "image": f"{IMAGE_TAG.format('product')} {self.tag}",
            "script": f"{SCRIPT_TAG.format('product')} Grüße & \"Tee\" {self.tag}",
        }
        stock = {"mug": (7, 3), "sold out": (0, 5), "no record": (None, 0)}
        self.products = {
            key: save_product(self.stack, name, "99.99", *stock.get(key, (4, 1)))
            for key, name in self.names.items()
        }
        for number in range(110):
            save_product(self.stack, f"Bulk product {self.tag} {number:03}", "1.00", number, 1)
        self.stock_without_product = str(uuid.uuid4())
        save_stock(self.stack, self.stock_without_product, 9)

    def item(self, key, quantity, price):
        return Item(self.products[key], self.names[key], quantity, Decimal(price))

    def add_orders(self):
        start = datetime(2026, 3, 1, 23, 30, 5, 987654, tzinfo=UTC)
        self.orders = {
            name: Order(
                *states,
                start - timedelta(hours=number),
                [
                    self.item("mug", number + 2, "0.00" if name == "free" else "12.50"),
                    self.item("sold out", 1, "0.00" if name == "free" else "3.10"),
                ],
            )
            for number, (name, states) in enumerate(COMBINATIONS.items())
        }
        paid = COMBINATIONS["paid"]
        self.missing_product = str(uuid.uuid4())
        self.orders["many items"] = Order(
            *paid,
            start - timedelta(days=1),
            [
                self.item("mug", 2, "12.50"),
                self.item("mug", 1, "11.00"),
                Item(self.missing_product, None, 3, Decimal("0.10")),
                self.item("image", 1, "5.00"),
                self.item("script", 4, "7.95"),
            ],
            currency="EUR",
        )
        self.orders["without items"] = Order("PENDING", "NOT_STARTED", False, start)
        self.orders["huge"] = Order(
            *paid, start - timedelta(days=2), total=Decimal("12345678901234567890.12")
        )
        older = start - timedelta(days=3)
        same_time = older - timedelta(days=1)
        self.bulk = [Order(*paid, older - timedelta(seconds=n), total=Decimal(n)) for n in range(20)]
        self.bulk += [Order(*paid, same_time, total=Decimal(n)) for n in range(100)]
        self.bulk += [
            Order(*paid, same_time - timedelta(microseconds=n + 1), total=Decimal(n))
            for n in range(25)
        ]
        save_orders(self.stack, [*self.orders.values(), *self.bulk])

    def add_dead_letters(self):
        paid = self.orders["paid"].id
        unknown = str(uuid.uuid4())
        image, script = IMAGE_TAG.format("letter"), SCRIPT_TAG.format("letter")

        def save(*args, **kwargs):
            return save_dead_letter(self.stack, *args, **kwargs)

        self.dead_letters = {
            "order exists": save(envelope(paid), paid),
            "order unknown": save(envelope(unknown), unknown),
            "order id is no uuid": save(envelope("order-42"), "order-42"),
            "order id is a number": save(envelope(42), None),
            "malformed json": save(b"not json {", paid, reason=b"Malformed order event envelope"),
            "json list": save(b"[]", "key-of-a-list"),
            "empty message": save(None),
            "html": save(
                envelope(script, image), None, service=image.encode(), reason=script.encode()
            ),
            "odd reason": save(envelope(paid), paid, reason=b"first line\n\tsecond \xff line"),
            "inventory": save(envelope(paid, "INVENTORY_RESERVED"), paid, "inventory.events", 0),
            "payment": save(envelope(paid, "PAYMENT_COMPLETED"), paid, "payment.events", 2),
        }

    def place_order(self, product_id, quantity, submit=True):
        api = self.stack.order_api
        order = api.post(
            "/api/orders", {"customerId": str(uuid.uuid4()), "currency": "USD"}
        )["id"]
        api.post(f"/api/orders/{order}/items", {"productId": product_id, "quantity": quantity})
        if submit:
            api.post(f"/api/orders/{order}/submit")
        return order

    def wait_for_order(self, order, *states):
        def reached():
            found = self.stack.rows(
                "postgres",
                "SELECT status, payment_status, submitted FROM orders WHERE id = %s",
                order,
            )
            return found == [states]

        wait_until(reached, f"order {order} did not become {states}", 90)
