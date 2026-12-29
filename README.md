# Event-Driven Commerce Platform

A production-style distributed commerce backend built with Java and Spring Boot:
three services that never call each other synchronously and never share a
database, coordinating an order → inventory → payment saga over Apache Kafka
with transactional outboxes, idempotent consumers, and compensating actions.

## Documentation

- [docs/QUICK_START.md](docs/QUICK_START.md) — from `git clone` to a paid order with only Docker, Git and curl, then changing ports and removing everything
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — services, responsibilities, databases, the order lifecycle, and the reservation/payment/compensation flows
- [docs/EVENT_FLOW.md](docs/EVENT_FLOW.md) — Kafka topics, the message envelope, every event contract, outbox mechanics, idempotency, retries/DLT, and retention
- [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) — requirements, environment setup, running the services, and running all test suites
- [docs/order-domain.md](docs/order-domain.md) — order domain model reference
- [integration-tests/README.md](integration-tests/README.md) — the cross-service end-to-end suite

## Architecture

- **storefront** — a small web page to choose products, order them and watch the
  order, as a guest or with an account. nginx serves it and passes `/api/` to order-service.
- **admin** — a private, read-only web page with the orders, the stock and the
  dead letters. It changes nothing.
- **order-service** — the only HTTP API (`/api/products`, `/api/orders`,
  `/api/accounts`, `/api/session`):
  clients read the product catalog, assemble an order item by item, then
  explicitly **submit** it. Prices always come from the catalog, never from the
  client. Owns the customer accounts and the login. Owns the order state machine, emits order events through its outbox, and applies inventory and
  payment outcomes idempotently.
- **inventory-service** — Kafka-only. Reserves stock per order item
  (optimistically locked, idempotent), reports success or failure as events,
  and **releases reservations** when an order cancels.
- **payment-service** — Kafka-only. Charges confirmed orders through a
  **simulated, deterministic gateway**: amounts
  **below 1000.00 approve**, amounts **at or above 1000.00 decline**. Emits
  `PAYMENT_COMPLETED` / `PAYMENT_FAILED`; a decline cancels the order and the
  reserved stock is returned.
- **Apache Kafka** — single-node KRaft broker; topics `order.events`,
  `inventory.events`, `payment.events`, plus a `<topic>.DLT` dead-letter topic
  per consumed topic.
- **PostgreSQL 17** — one database per service (`5433`/`5434`/`5435`), schema
  managed by Flyway, JPA mappings validated at startup.

### The saga

```
create order ──▶ add items ──▶ submit
                                 │
              ORDER_ITEM_ADDED   ▼            per item
order-service ────────────────▶ inventory-service ──▶ INVENTORY_RESERVED
                                                  └─▶ INVENTORY_RESERVATION_FAILED
submitted AND all items reserved ⇒ CONFIRMED ── ORDER_CONFIRMED ──▶ payment-service
any reservation failure          ⇒ CANCELLED                            │
                                                    PAYMENT_COMPLETED ◀─┴─▶ PAYMENT_FAILED
                                                    (order settles)          (order CANCELLED,
                                                                             stock released)
```

An order confirms only when the client has **explicitly submitted it** and
every item is reserved — a fast reservation can never confirm an order that is
still being assembled. Every cancellation (reservation failure or payment
decline) triggers compensation: inventory-service returns each still-held
reservation to the available pool, exactly once. An order with a total of 0
confirms without a payment.

## Reliability patterns

- **Transactional outbox** in all three services — state change and event
  committed atomically, published by a multi-replica-safe poller
  (`FOR UPDATE SKIP LOCKED`, bounded lock hold, per-order ordering preserved)
- **Idempotent consumers** in all three services — a `processed_events` ledger
  keyed by event id, claimed in the same transaction as the mutation, so
  at-least-once delivery never double-applies an effect
- **Bounded retries + dead-letter topics** — transient errors retry with
  exponential backoff (4 attempts, 500 ms → 5 s); contract violations go
  straight to `<topic>.DLT`; business failures (insufficient stock, declined
  charge) are modelled as events and never dead-letter
- **Optimistic locking** on the order aggregate and inventory rows — concurrent
  `addItem` / `submit` / reservation / cancellation writes serialize into
  exactly one committed ordering; REST callers see `409 concurrent_modification`
- **Deterministic payment idempotency** — the gateway idempotency key is the
  order id, `payments.order_id` is unique, and terminal outcomes are immutable:
  a replayed confirmation can never charge twice
- **Bounded retention** — published outbox rows and expired ledger rows are
  deleted in size-capped, lock-skipping batches; unpublished events are
  structurally undeletable

## Tech Stack

- Java 21, Spring Boot 4.1.1, Spring Kafka
- PostgreSQL 17, Flyway
- Apache Kafka 4.0 (KRaft)
- Docker / Docker Compose / Testcontainers
- Maven (wrapper included per module)

## Local Development

Full instructions, including environment variables, loading products,
developing on the host, and inspecting state, are in
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

### Requirements

To start the shop and load the products:

- Docker
- Git, to clone the repository

For more than that:

- [uv](https://docs.astral.sh/uv/) runs the Python and browser tests, and the
  Python scripts outside Docker
- Google Chrome runs the browser tests of the two pages
- Java 21 runs the services on the host and the Java tests

### Start the shop

```bash
docker compose up -d --wait
```

This starts the shop page, the admin page, all three services, Kafka and the three
databases. No `.env` file is needed. The first run builds the images, so it takes longer.

The shop page is on `http://localhost:3000`. It is empty until you
[load the products](#load-the-products). The order API is on
`http://localhost:8080`:

```bash
curl http://localhost:8080/actuator/health   # says "status":"UP"
```

`--wait` proves that the databases, Kafka, order-service and the two pages are healthy.
inventory-service and payment-service have no health check, so look at their
logs:

```bash
docker compose logs inventory-service payment-service
```

All published ports listen only on this computer (`127.0.0.1`): `3000` for the
shop page, `3001` for the admin page, `8080` for the order API, `5433`, `5434` and `5435` for the databases, and `29092` for Kafka. To
change a port, a name or a password, see
[Environment variables](docs/DEVELOPMENT.md#1-environment-variables-optional).

Data lives in named volumes and survives `docker compose down`.
`docker compose down -v` deletes it.

### Load the products

A new shop starts with no products and no stock. Load them from the repository
root:

```bash
docker compose run --rm load-products                       # loads data/catalog.csv
docker compose run --rm load-products data/my-products.csv  # or loads your own file
```

Put your own file in the `data/` folder, because the loader sees no other folder.
The first run builds a small image, so it takes longer.

The file needs the columns `code,name,price,currency,stock`. The rules, and what
a second run changes, are in
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#load-the-product-catalog).

### Open the admin page

Open `http://localhost:3001`. It shows the orders with their items, the stock of
every product, and the messages that a service gave up on (dead letters). It only
reads. It shows the command that sends a dead letter back, but does not run it.

**The admin page has no login.** It is private only because its port listens on
`127.0.0.1`, so other computers cannot reach it. Everyone who uses this computer can
open it. Do not publish the port to a network as it is.

A real shop must add these first:

- a login for each person, and a record of who looked at what
- HTTPS
- database users that can only read. The page asks the databases for read-only
  connections, but it uses the same users as the services, and those may write
- a Kafka user that can only read, and encrypted connections to Kafka and the
  databases
- its own strong passwords instead of the default ones
- its own host name in the list of allowed names, which now has only `localhost` and
  `127.0.0.1`

### Walk the saga

Order on the page, or use the API:

```bash
# list the products and pick the id of one in USD
curl -s localhost:8080/api/products

# create an order, add an item, then submit it
curl -s -X POST localhost:8080/api/orders \
  -H 'Content-Type: application/json' \
  -d '{"customerId":"11111111-1111-1111-1111-111111111111","currency":"USD"}'

curl -s -X POST localhost:8080/api/orders/<orderId>/items \
  -H 'Content-Type: application/json' \
  -d '{"productId":"<productId>","quantity":2}'

curl -s -X POST localhost:8080/api/orders/<orderId>/submit
```

The server takes the price from the catalog. An unknown product is refused with
`404 product_not_found`, and a product in another currency than the order with
`409 currency_mismatch`.

Once inventory reserves every item the order confirms, payment runs (a total
below 1000.00 → approved; 1000.00+ → declined and the order cancels with its
stock released). An order with a total of 0 confirms without a payment.

### Develop on the host

You can run order-service and inventory-service with `./mvnw` instead, and keep
the rest in Docker. Stop the full stack first, so there is only one copy of each
service. The steps are in
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md#4-run-order-service-and-inventory-service-on-the-host).

### Run the tests

Docker must be running — the integration tests start real PostgreSQL and Kafka
containers via Testcontainers.

```bash
(cd services/order-service && ./mvnw test)        # 346 tests
(cd services/inventory-service && ./mvnw test)    # 99 tests
(cd services/payment-service && ./mvnw test)      # 73 tests
```

The cross-service end-to-end suite (17 tests: full saga, compensation,
duplicate delivery, dead-lettering, payment outcomes, wire contracts) builds
all three boot jars and runs them as containers against real Kafka and three
PostgreSQL instances — see
[integration-tests/README.md](integration-tests/README.md).

All four suites run in CI (`.github/workflows/ci.yml`) on Java 21, on every
push to `main` and every pull request into `main`. So do three scripts:

- `scripts/verify-start.sh` proves that a fresh copy starts with one command and
  can sell a product from the catalog.
- `scripts/verify-storefront.sh` orders from the page in a real browser.
- `scripts/verify-admin.sh` compares the admin page with the databases and Kafka in a
  real browser.

## Project Status

v1.0 — the order → inventory → payment saga is complete and tested end to
end. Customers can sign up and log in. Do not make the shop public yet: email addresses
are not checked and a forgotten password cannot be reset. One Docker Compose command starts the shop page, the admin page, all three services, Kafka,
and the three PostgreSQL databases on your computer. Natural next steps: a notification
service, metrics/tracing beyond Actuator health, and cloud deployment.
