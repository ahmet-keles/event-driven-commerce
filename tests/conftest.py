import socket
import socketserver
import struct
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, replace
from pathlib import Path

import psycopg
import pytest
from confluent_kafka import Consumer, KafkaException, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, NewTopic, OffsetSpec

IMAGE = "apache/kafka:4.0.0"
POSTGRES_IMAGE = "postgres:17-alpine"
SOURCE_TOPICS = ["order.events", "inventory.events", "payment.events"]
TOPICS = SOURCE_TOPICS + [f"{topic}.DLT" for topic in SOURCE_TOPICS]
PARTITIONS = 3
PRODUCE_REQUEST = 0
FETCH_REQUEST = 1
LIST_OFFSETS_REQUEST = 2
SERVICES = Path(__file__).resolve().parent.parent / "services"
MIGRATED = "migrated"


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=120)


def wait_for(action, error=KafkaException):
    deadline = time.monotonic() + 60
    while True:
        try:
            return action()
        except error:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.5)


class ReplyDroppingProxy(socketserver.ThreadingTCPServer):
    """Passes Kafka traffic through. After the first Produce request, no reply gets back.

    With stall_topic set, reads work until a client asks for the offsets of that topic.
    From then on, Fetch requests never reach Kafka, so they get no answer.
    """

    daemon_threads = True

    def __init__(self, broker_port):
        super().__init__(("127.0.0.1", 0), ProxyConnection)
        self.broker_port = broker_port
        self.address = f"127.0.0.1:{self.server_address[1]}"
        self.dropping = threading.Event()
        self.stall_topic = None
        self.stalled = threading.Event()


class ProxyConnection(socketserver.StreamRequestHandler):
    def handle(self):
        with socket.create_connection(("127.0.0.1", self.server.broker_port)) as broker:
            threading.Thread(target=self.pass_replies, args=(broker,), daemon=True).start()
            while size := self.rfile.read(4):
                request = self.rfile.read(struct.unpack(">i", size)[0])
                kind = struct.unpack(">h", request[:2])[0]
                if kind == PRODUCE_REQUEST:
                    self.server.dropping.set()
                topic = self.server.stall_topic
                if kind == LIST_OFFSETS_REQUEST and topic and topic.encode() in request:
                    self.server.stalled.set()
                if kind == FETCH_REQUEST and self.server.stalled.is_set():
                    continue
                broker.sendall(size + request)

    def pass_replies(self, broker):
        try:
            while reply := broker.recv(65536):
                if not self.server.dropping.is_set():
                    self.request.sendall(reply)
        except OSError:
            pass


class Kafka:
    def __init__(self, address, proxy):
        self.address = address
        self.proxy = proxy
        self.admin = AdminClient({"bootstrap.servers": address, "log_level": 0})

    def consumer(self, group="test-reader"):
        return Consumer(
            {
                "bootstrap.servers": self.address,
                "group.id": group,
                "enable.auto.commit": False,
            }
        )

    def topics(self):
        return self.admin.list_topics(timeout=10).topics

    def write(self, topic, partition, key, value, headers=(), timestamp=0):
        delivered = []
        producer = Producer({"bootstrap.servers": self.address})
        producer.produce(
            topic,
            partition=partition,
            key=key,
            value=value,
            headers=list(headers),
            timestamp=timestamp,
            on_delivery=lambda error, message: delivered.append((error, message)),
        )
        producer.flush(30)
        [(error, message)] = delivered
        assert error is None, error
        return message.offset()

    def end_offsets(self):
        partitions = [
            TopicPartition(name, number)
            for name, topic in self.topics().items()
            for number in topic.partitions
        ]
        latest = self.admin.list_offsets({p: OffsetSpec.latest() for p in partitions})
        return {(p.topic, p.partition): f.result(10).offset for p, f in latest.items()}

    def read(self, topic, partition, start):
        end = self.end_offsets()[topic, partition]
        consumer = self.consumer()
        try:
            consumer.assign([TopicPartition(topic, partition, start)])
            records = [consumer.poll(30) for _ in range(start, end)]
        finally:
            consumer.close()
        assert all(record and not record.error() for record in records)
        return records

    def reset(self):
        self.proxy.dropping.clear()
        self.proxy.stall_topic = None
        self.proxy.stalled.clear()
        missing = [name for name in TOPICS if name not in self.topics()]
        if missing:
            created = self.admin.create_topics([NewTopic(name, PARTITIONS, 1) for name in missing])
            for result in created.values():
                result.result(30)
        ends = [
            TopicPartition(topic, partition, end)
            for (topic, partition), end in wait_for(self.end_offsets).items()
            if topic in TOPICS
        ]
        for result in self.admin.delete_records(ends).values():
            result.result(30)

    def commit_as_running_service(self):
        consumer = self.consumer("inventory-service")
        try:
            consumer.commit(offsets=[TopicPartition("order.events", 0, 0)], asynchronous=False)
        finally:
            consumer.close()


@pytest.fixture(scope="session")
def broker():
    if docker("info").returncode != 0:
        pytest.fail("Docker is not running, and these tests need it. Open Docker Desktop first.")

    container = f"dead-letters-test-{uuid.uuid4().hex[:8]}"
    direct_port, proxied_port = free_port(), free_port()
    address = f"127.0.0.1:{direct_port}"
    proxy = ReplyDroppingProxy(proxied_port)
    settings = {
        "NODE_ID": "1",
        "PROCESS_ROLES": "broker,controller",
        "CONTROLLER_QUORUM_VOTERS": "1@localhost:9093",
        "CONTROLLER_LISTENER_NAMES": "CONTROLLER",
        "INTER_BROKER_LISTENER_NAME": "DIRECT",
        "LISTENERS": "DIRECT://:9092,CONTROLLER://:9093,PROXIED://:9094",
        "ADVERTISED_LISTENERS": f"DIRECT://{address},PROXIED://{proxy.address}",
        "LISTENER_SECURITY_PROTOCOL_MAP": (
            "DIRECT:PLAINTEXT,CONTROLLER:PLAINTEXT,PROXIED:PLAINTEXT"
        ),
        "OFFSETS_TOPIC_REPLICATION_FACTOR": "1",
        "OFFSETS_TOPIC_NUM_PARTITIONS": "1",
        "LOG_RETENTION_MS": "-1",
    }
    environment = [part for k, v in settings.items() for part in ("-e", f"KAFKA_{k}={v}")]
    ports = ["-p", f"{address}:9092", "-p", f"127.0.0.1:{proxied_port}:9094"]
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    try:
        started = docker("run", "-d", "--name", container, *ports, *environment, IMAGE)
        assert started.returncode == 0, started.stderr
        kafka = Kafka(address, proxy)
        wait_for(kafka.topics)
        kafka.reset()
        kafka.commit_as_running_service()
        yield kafka
    finally:
        docker("rm", "-f", "-v", container)
        proxy.shutdown()
        proxy.server_close()


@pytest.fixture
def kafka(broker):
    broker.reset()
    return broker


@dataclass(frozen=True)
class Database:
    port: int
    user: str
    password: str
    name: str = "postgres"
    host: str = "127.0.0.1"

    def connect(self, autocommit=True):
        return psycopg.connect(
            host=self.host,
            port=self.port,
            dbname=self.name,
            user=self.user,
            password=self.password,
            autocommit=autocommit,
            connect_timeout=10,
        )

    def run(self, sql, *values):
        with self.connect() as connection:
            connection.execute(sql, values or None)

    def rows(self, sql, *values):
        with self.connect() as connection:
            return connection.execute(sql, values or None).fetchall()

    def settings(self, prefix):
        return {
            f"{prefix}HOST": self.host,
            f"{prefix}PORT": str(self.port),
            f"{prefix}DB": self.name,
            f"{prefix}USER": self.user,
            f"{prefix}PASSWORD": self.password,
        }


@dataclass(frozen=True)
class Shop:
    orders: Database
    inventory: Database

    def settings(self):
        return {
            **self.orders.settings("POSTGRES_"),
            **self.inventory.settings("INVENTORY_POSTGRES_"),
        }


def start_postgres(container, user):
    server = Database(port=free_port(), user=user, password=f"secret-{uuid.uuid4().hex}")
    settings = {"POSTGRES_USER": user, "POSTGRES_PASSWORD": server.password}
    environment = [part for k, v in settings.items() for part in ("-e", f"{k}={v}")]
    port = f"{server.host}:{server.port}:5432"
    started = docker("run", "-d", "--name", container, "-p", port, *environment, POSTGRES_IMAGE)
    assert started.returncode == 0, started.stderr
    return server


def migrate(server, service):
    wait_for(lambda: server.rows("SELECT 1"), psycopg.OperationalError)
    server.run(f"CREATE DATABASE {MIGRATED}")
    folder = SERVICES / service / "src/main/resources/db/migration"
    files = sorted(folder.glob("V*.sql"), key=lambda file: int(file.name[1:].split("__")[0]))
    assert files, f"no migrations in {folder}"
    with replace(server, name=MIGRATED).connect() as connection:
        for file in files:
            connection.execute(file.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def database_servers():
    if docker("info").returncode != 0:
        pytest.fail("Docker is not running, and these tests need it. Open Docker Desktop first.")

    run_id = uuid.uuid4().hex[:8]
    containers = [f"seed-test-{run_id}-orders", f"seed-test-{run_id}-inventory"]
    try:
        orders = start_postgres(containers[0], "commerce_user")
        inventory = start_postgres(containers[1], "inventory_user")
        migrate(orders, "order-service")
        migrate(inventory, "inventory-service")
        yield orders, inventory
    finally:
        docker("rm", "-f", "-v", *containers)


@pytest.fixture
def new_shop(database_servers):
    def create():
        databases = []
        for server, kind in zip(database_servers, ["orders", "inventory"]):
            name = f"{kind}_{uuid.uuid4().hex[:8]}"
            server.run(f"CREATE DATABASE {name} TEMPLATE {MIGRATED}")
            databases.append(replace(server, name=name))
        return Shop(*databases)

    return create


@pytest.fixture
def shop(new_shop):
    return new_shop()
