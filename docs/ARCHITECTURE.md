# Architecture

This document describes the system **as it exists in this repository today**.

## Overview

The platform is a set of independently deployable Spring Boot services that
communicate asynchronously over Apache Kafka. There are **three** services,
each owning its own PostgreSQL database. Services never call each other
synchronously and never share a database; the only integration point is Kafka.
A small web page, **storefront**, uses the order API like any other client. A second
page, **admin**, is for the person who runs the shop. It is the one exception to the
database rule: it reads two databases directly, and it can only read.

```mermaid
flowchart LR
    browser([browser])
    client([HTTP client])
    storefront["storefront (:3000)<br/>nginx: shop page"]
    admin["admin (:3001)<br/>read-only page"]

    subgraph order["order-service (:8080)"]
        orderapi["REST API<br/>/api/products<br/>/api/orders<br/>/api/accounts<br/>/api/session"]
        orderdb[("PostgreSQL<br/>commerce :5433<br/>products,<br/>orders, order_items,<br/>accounts, sessions,<br/>processed_events,<br/>outbox_events")]
    end

    subgraph inventory["inventory-service (no HTTP API)"]
        invlogic["reservation +<br/>release logic"]
        invdb[("PostgreSQL<br/>inventory :5434<br/>inventory_items,<br/>inventory_reservations,<br/>order_inventory_state,<br/>processed_events,<br/>outbox_events")]
    end

    subgraph payment["payment-service (no HTTP API)"]
        paylogic["simulated gateway<br/>&lt; 1000.00 approves<br/>&ge; 1000.00 declines"]
        paydb[("PostgreSQL<br/>payment :5435<br/>payments,<br/>processed_events,<br/>outbox_events")]
    end

    ordertopic{{"order.events"}}
    inventorytopic{{"inventory.events"}}
    paymenttopic{{"payment.events"}}

    browser --> storefront
    storefront -- "/api/" --> orderapi
    client --> orderapi
    browser --> admin
    admin -. "reads" .-> orderdb
    admin -. "reads" .-> invdb
    admin -. "reads topics and .DLT topics" .-> ordertopic
    admin -. "reads" .-> inventorytopic
    admin -. "reads" .-> paymenttopic
    orderapi --- orderdb
    orderdb -- "outbox publisher" --> ordertopic
    ordertopic --> invlogic
    ordertopic --> paylogic
    invlogic --- invdb
    invdb -- "outbox publisher" --> inventorytopic
    inventorytopic --> orderapi
    paylogic --- paydb
    paydb -- "outbox publisher" --> paymenttopic
    paymenttopic --> orderapi
```

Every hop uses the same mechanism: a business transaction writes domain state
**and** an outbox row in one database transaction, and a scheduled,
multi-replica-safe publisher later ships unpublished outbox rows to Kafka. See
[EVENT_FLOW.md](EVENT_FLOW.md) for the message contracts and the outbox
mechanics.

## Runtime components

| Component | Image / module | Local endpoint | Notes |
|---|---|---|---|
| storefront | `nginx:1.30-alpine` | `http://localhost:${STOREFRONT_PORT:-3000}` | Compose service `storefront`; serves the page in `storefront/public` and passes `/api/` to order-service unchanged, with the host name and port that the browser used; healthcheck on the page |
| admin | `admin` | `http://localhost:${ADMIN_PORT:-3001}` | Compose service `admin`; Flask run by gunicorn; reads the order and inventory databases and Kafka; no login, only on `127.0.0.1`; healthcheck on `/health` |
| order-service | `services/order-service` | `http://localhost:8080` | Spring MVC REST API + Actuator (`health`, `info`); runs as a Compose container built from its `Dockerfile` |
| inventory-service | `services/inventory-service` | none | No web dependency; Kafka consumer/publisher process; runs as a Compose container built from its `Dockerfile` |
| payment-service | `services/payment-service` | none | No web dependency; runs as a Compose container built from its `Dockerfile` |
| PostgreSQL (orders) | `postgres:17-alpine` | `localhost:${POSTGRES_PORT:-5433}` | Compose service `postgres`; credentials have local defaults that `.env` can replace; `pg_isready` healthcheck |
| PostgreSQL (inventory) | `postgres:17-alpine` | `localhost:${INVENTORY_POSTGRES_PORT:-5434}` | Compose service `inventory-postgres`; `pg_isready` healthcheck |
| PostgreSQL (payment) | `postgres:17-alpine` | `localhost:${PAYMENT_POSTGRES_PORT:-5435}` | Compose service `payment-postgres`; `pg_isready` healthcheck |
| Kafka | `apache/kafka:4.0.0` | `localhost:${KAFKA_PORT:-29092}` | Compose service `kafka`, single-node KRaft (broker + controller), 3 default partitions, broker-API healthcheck |

All Compose services join one bridge network and use
`restart: unless-stopped`. The databases, Kafka, order-service, storefront and admin
declare healthchecks; inventory-service and payment-service deliberately do not (they
expose nothing to probe), so `docker compose up -d --wait` returns once those
healthchecks pass and the other two containers are running — the readiness of
their Spring applications is confirmed from their logs, not by `--wait`. See
[DEVELOPMENT.md](DEVELOPMENT.md#2-start-the-shop).

All three services are built on the Spring Boot `4.1.1` parent with
`<java.version>21</java.version>`, use Flyway for schema migrations, and run
with `spring.jpa.hibernate.ddl-auto=validate` — the JPA mappings are validated
against the Flyway-managed schema at startup, never generated from it.

## storefront responsibilities

Source: `storefront/public` (HTML, CSS and JavaScript, no build step) and
`storefront/nginx.conf`.

1. **Keep the chosen products in the page until submit.** Each added item reserves
   stock at once, and the API cannot remove an item. So the page creates the order,
   adds the items and submits only when the customer submits.
2. **Never order twice.** If adding an item fails, the next try uses a new order and
   the old one is never submitted. If only the submit fails, the next try submits the
   same order again.
3. **Show the status.** The order id is in the page address. The page asks for the
   order every 500 ms, for up to 30 seconds, until it is paid or cancelled.
4. **The login is optional.** A guest order gets a new random customer id. For a
   logged-in customer order-service ignores that id and uses the account. The login is
   in a cookie that the page's code cannot read, so the page asks `/api/session` who is
   logged in.

## admin responsibilities

Source: `admin/app.py`, `admin/public` (HTML, CSS and JavaScript, no build step) and
`scripts/dead_letters.py`, whose reading code it uses unchanged.

1. **Show, never change.** Every method except GET and HEAD gets `405`. Its database
   connections have `default_transaction_read_only=on`. Its Kafka reader saves no
   position and joins no group. Sending a dead letter back stays a command.
2. **Stay private.** It has its own port on `127.0.0.1` and no login. It is not behind
   the storefront, because everything under `/api/` there is public. A request with
   another host name than `localhost` or `127.0.0.1` gets `400`, so another website
   cannot read it through the browser (DNS rebinding).
3. **Keep unfinished orders apart.** Pending orders that were never submitted have
   their own list, like the Draft tab of WooCommerce and the abandoned checkouts of
   Shopify. Status and payment status are two columns, as in Medusa. Available and
   reserved are two numbers, as in Shopify and Medusa.
4. **Survive a broken part.** Each source has its own time limit, also when it is
   frozen: connected, but silent. Then only that part answers `503`, and the page names
   it. `/health` says only that the program runs.

It knows the names of the tables in both databases, as `load-products` does. So a
change to those tables can break it. `scripts/verify-admin.sh` finds that.

## order-service responsibilities

Source: `services/order-service/src/main/java/com/ahmetkeles/orderservice`

1. **Own the order aggregate.** `Order` and `OrderItem` (`domain/`) enforce the
   invariants: a customer id and a non-blank currency are required, item
   quantity must be positive, unit price must be non-negative, `totalAmount` is
   recomputed from item subtotals, and a new order starts as `PENDING`,
   unsubmitted, with `payment_status = NOT_STARTED`. The aggregate root carries
   a JPA `@Version` column: concurrent writes (`addItem` vs `submit`, a
   reservation vs a cancellation) serialize into exactly one committed
   ordering, never a silent lost update.
2. **Expose the public REST API** (`api/`):

   | Method | Path | Behavior |
   |---|---|---|
   | `GET` | `/api/products` | Returns `id`, `name`, `price` and `currency` of every product, sorted by name; an empty list when there are none |
   | `POST` | `/api/orders` | Creates a `PENDING` order from `{customerId, currency}`, returns `201`; with a login the order belongs to the account and the sent `customerId` is ignored |
   | `GET` | `/api/orders` | Returns the submitted orders of the logged-in customer, newest first; no paging |
   | `GET` | `/api/orders/{orderId}` | Returns the order with its items, submission flag, status, and `paymentStatus`; the other order answers have the same fields |
   | `POST` | `/api/orders/{orderId}/items` | Adds `{productId, quantity}` at the catalog price; `quantity` must be a whole number above 0, so `1.0` is stored as 1 and `1.5` is refused; a `unitPrice` in the request is ignored; allowed only while the order is `PENDING` **and not yet submitted** |
   | `POST` | `/api/orders/{orderId}/submit` | Finalizes assembly; requires at least one item; duplicate submits are no-ops |
   | `POST` | `/api/accounts` | Creates an account from `{email, password}`, returns `201` with the email; does not log in |
   | `POST` | `/api/session` | Logs in with `{email, password}`, returns the email and sets the cookie |
   | `GET` | `/api/session` | Returns the email of the logged-in customer, or `null` |
   | `DELETE` | `/api/session` | Logs out on this device, returns `204` |

   `RestExceptionHandler` maps these to `ApiError {status, error, message}`:

   | HTTP | `error` | When |
   |---|---|---|
   | `404` | `not_found` | Unknown order id, or an order of another customer |
   | `401` | `login_failed` | Wrong password or unknown email, always the same answer |
   | `401` | `not_logged_in` | The order list without a login |
   | `403` | `other_website` | A call that changes something and does not come from the shop's own page |
   | `409` | `email_taken` | Sign-up with an email that has an account |
   | `429` | `too_many_attempts` | A login after 10 wrong passwords for that email; it must wait 15 minutes |
   | `503` | `too_busy` | 50 sign-ups and logins are already running or waiting |
   | `404` | `product_not_found` | `addItem` with a product that is not in the catalog |
   | `409` | `currency_mismatch` | `addItem` with a product in another currency than the order |
   | `409` | `order_not_modifiable` | `addItem` on a submitted or terminal order; `submit` on a cancelled order |
   | `409` | `order_empty` | `submit` on an order with no items |
   | `409` | `concurrent_modification` | An optimistic-lock race lost to a concurrent write; the client retries |
   | `400` | `validation_error` / `invalid_argument` | Bean-validation (such as a quantity of `0` or `1.5`), path-type, or argument failures. A body that cannot be read, such as a quantity of `"abc"` or none at all, also gets `400`, but with the Spring error body instead of `ApiError`. For sign-up and login it is an `ApiError`, because the Spring way writes a piece of the body, maybe the password, to the log |

3. **Write outbox events in the same transaction as the state change.**
   `ORDER_CREATED` with the order, `ORDER_ITEM_ADDED` with each item,
   `ORDER_CONFIRMED` with the confirming transition (not for a total of 0),
   `ORDER_CANCELLED` with each cancellation — each emitted exactly once, in the transaction that
   performed the transition.
4. **Publish the outbox to Kafka** (`order.events`) through the shared
   multi-replica-safe publisher.
5. **Apply inventory and payment outcomes idempotently.** Two consumers with a
   shared `processed_events` ledger (claimed via `ON CONFLICT DO NOTHING`
   inside the mutation's transaction, so a rolled-back mutation releases its
   claim): `InventoryEventsConsumer` marks items reserved
   (`INVENTORY_RESERVED`) or cancels the order
   (`INVENTORY_RESERVATION_FAILED`); `PaymentEventsConsumer` settles the
   payment leg (`PAYMENT_COMPLETED`) or cancels the confirmed order
   (`PAYMENT_FAILED`).
6. **Own the product catalog.** The `products` table holds the name, price and
   currency of each product. An order item copies the price when it is added, so
   a later price change does not touch existing orders. Stock is not in the
   catalog, because it belongs to inventory-service. `scripts/seed_catalog.py`
   fills the table from a CSV file (see
   [DEVELOPMENT.md](DEVELOPMENT.md#load-the-product-catalog)).
7. **Own the accounts and the login** (`account/`, with the web part in `api/`).
   - **Who may see an order.** `OrderService` checks the owner in the one place that
     finds an order for a caller, so reading, adding an item and submitting cannot
     forget it. Kafka messages use another method without this check. Everyone who knows
     the id of a guest order can use it.
   - **Session.** Spring Session keeps logins in PostgreSQL, so they survive a restart.
     A login ends after 24 hours without use and after 7 days at most
     (`app.session.max-age`, also the age of the cookie). Each login gets a new random
     id. The cookie is `HttpOnly` and `SameSite=Strict`. It is `Secure` too, but the local
     Compose file turns that off with `SERVER_SERVLET_SESSION_COOKIE_SECURE`.
   - **Origin check.** `OtherWebsiteInterceptor` runs before every call that changes
     something. If the browser sent `Sec-Fetch-Site`, it must be `same-origin`. If it sent
     `Origin`, that must be the address of the request, or `APP_WEBSITE_PUBLICORIGIN` if
     that is set. A call with neither header, such as curl, passes only without a session
     cookie. `X-Forwarded-*` headers are ignored.
   - **Passwords.** 15 to 128 characters. `PasswordHasher` stores Argon2id hashes
     (19 MiB, 2 rounds, 1 lane). At most 4 are computed at once and 46 wait, without
     holding a database connection.
   - **Wrong passwords.** `LoginThrottle` counts a try in the database before it checks the
     password, so many tries at once cannot pass the limit. Unknown emails count too and
     take about as long, so a login does not tell who has an account. Sign-up does tell it.
   - **Limits.** Nothing checks that an email belongs to the customer. A password cannot be
     changed or reset. An email must be plain ASCII. There is no limit per network
     address, only per email.
8. **Expose health.** `management.endpoints.web.exposure.include=health,info`.

### order-service schema

Migrations `V1`–`V11`: the order and item tables, the outbox, per-item
`reserved` flags, the `processed_events` ledger, the optimistic-lock
`version`, the `submitted` flag, the `payment_status` column, a hardening
pass (NOT NULL and CHECK constraints, publisher-shaped partial indexes,
retention indexes), the `products` table, the `NOT_REQUIRED` payment
status, and the accounts: `accounts`, `login_throttle`, `orders.account_id` (empty for
a guest order), `spring_session` and `spring_session_attributes`.

## inventory-service responsibilities

Source: `services/inventory-service/src/main/java/com/ahmetkeles/inventoryservice`

1. **Own per-product stock.** `InventoryItem` holds `availableQuantity`,
   `reservedQuantity`, and a JPA `@Version` column: two racing reservations for
   the last unit produce exactly one winner.
2. **Reserve per order item, idempotently and transactionally.**
   `OrderEventsConsumer` acts on `ORDER_ITEM_ADDED`. In one transaction the
   service dedups on the envelope's `eventId` (`processed_events`), then either
   moves stock from available to reserved and records the reservation in the
   `inventory_reservations` ledger (keyed by order item id), or catches the
   business failure and records it — both paths commit and emit an outbox row:
   `INVENTORY_RESERVED`, or `INVENTORY_RESERVATION_FAILED` with `reason`
   `INSUFFICIENT_INVENTORY` / `INVENTORY_ITEM_NOT_FOUND`. A reservation
   failure is a modelled outcome, never a consumer error.
3. **Release stock when an order cancels (compensation).** The same consumer
   acts on `ORDER_CANCELLED`: the order is marked cancelled in
   `order_inventory_state` and every still-`RESERVED` ledger row for the order
   is returned to the available pool — all in one transaction, exactly once
   across redeliveries. Reserve and release both lock the order's state row
   first, so a late `ORDER_ITEM_ADDED` arriving after the cancellation
   reserves nothing instead of leaking stock.
4. **Publish the outbox** (`inventory.events`).
5. **No HTTP surface.** No API or migration creates `inventory_items` rows.
   `scripts/seed_catalog.py` adds them from the catalog file (see
   [DEVELOPMENT.md](DEVELOPMENT.md#load-the-product-catalog)).

### inventory-service schema

Migrations `V1`–`V4`: stock and `processed_events` tables, the outbox, the
reservation ledger (`inventory_reservations`, `order_inventory_state`), and a
hardening pass (foreign keys, publisher-shaped partial indexes, retention
indexes).

## payment-service responsibilities

Source: `services/payment-service/src/main/java/com/ahmetkeles/paymentservice`

1. **Charge confirmed orders.** `OrderEventsConsumer` acts on
   `ORDER_CONFIRMED` from `order.events` (all other event types on the topic
   are ignored) and charges the order's `totalAmount` through the
   `PaymentGateway` abstraction.
2. **Simulated, deterministic gateway.** `SimulatedPaymentGateway` computes
   the outcome locally — no money moves anywhere:
   - amount **strictly below** `app.payment.gateway.decline-threshold`
     (default `1000.00`) → **approved**;
   - amount **at or above** the threshold → **declined** with a fixed reason.

   The gateway reference is derived deterministically from the idempotency
   key, so a replayed charge yields the identical reference and outcome —
   the behavior a real provider's idempotency keys give. Swapping the bean
   for a real provider is the intended path to production.
3. **Charge at most once, three layers deep.** The `processed_events` ledger
   dedups a redelivered `eventId`; a **unique constraint on
   `payments.order_id`** absorbs a re-emitted confirmation with a fresh
   `eventId`; and the gateway idempotency key **is the order id**, so a crash
   between charge and commit replays into the original outcome. A payment's
   terminal outcome is immutable — no code path updates a `payments` row.
4. **Emit the outcome** through the outbox to `payment.events`:
   `PAYMENT_COMPLETED` or `PAYMENT_FAILED` (a declined charge is a business
   outcome, never a retry and never a dead letter).
5. **No HTTP surface**; runs as a Compose container.

### payment-service schema

Migrations `V1`–`V2`: `payments` (unique `order_id`, amount and status
CHECKs), `processed_events`, the outbox, and retention indexes.

## Order lifecycle

`OrderStatus`: `PENDING`, `CONFIRMED`, `CANCELLED`. Orthogonally,
`payment_status`: `NOT_STARTED`, `PENDING`, `COMPLETED`, `FAILED`,
`NOT_REQUIRED`.

```
        POST /api/orders
               │
               ▼
          ┌─────────┐   POST …/items   (only while PENDING and unsubmitted)
          │ PENDING │◀──────────────
          │         │   POST …/submit (needs ≥1 item; finalizes assembly)
          └─────────┘
               │
   submitted AND every item reserved          any INVENTORY_RESERVATION_FAILED,
               │                              or PAYMENT_FAILED on a CONFIRMED order
               ▼                                             │
         ┌───────────┐                                       ▼
         │ CONFIRMED │  payment_status → PENDING       ┌───────────┐
         └───────────┘  ORDER_CONFIRMED emitted        │ CANCELLED │
               │         (total 0: → NOT_REQUIRED,     └───────────┘
               │          no event, ends here)               ▲
   PAYMENT_COMPLETED → payment_status COMPLETED              │
   PAYMENT_FAILED    → payment_status FAILED ────────────────┘
                       (order cancelled, ORDER_CANCELLED emitted,
                        inventory released)
```

The rules, as coded in the aggregate:

- **Explicit submission.** `addItem` is rejected (`409 order_not_modifiable`)
  the moment the order is submitted or terminal, mutating nothing. `submit`
  requires at least one item, is idempotent, and participates in optimistic
  locking.
- **Confirmation has one site.** `PENDING → CONFIRMED` happens iff the order
  is **submitted AND every item is reserved** — whichever half completes last
  performs the transition. A fast reservation cannot confirm an order still
  being assembled; reservations that finish before submission confirm inside
  the submitting transaction itself. The same mutation opens the payment leg
  and emits `ORDER_CONFIRMED`, exactly once.
- **A free order skips the payment.** An order with a total of 0 confirms with
  `payment_status` `NOT_REQUIRED`. It emits no `ORDER_CONFIRMED`, so
  payment-service is never asked to charge it, and a payment message for it
  changes nothing.
  It still needs stock. An order with a free and a paid product has a total
  above 0, so it is paid as usual.
- **Terminal states latch.** A confirmed order is never cancelled by a late
  reservation failure; a cancelled order is never confirmed by a late
  reservation. The one exception is deliberate: `PAYMENT_FAILED` cancels a
  *confirmed* order through a dedicated payment-failure transition, and the
  first terminal payment outcome wins — `COMPLETED` never becomes `FAILED`,
  and vice versa, across any redelivery.
- **Cancellation always compensates.** Every `PENDING → CANCELLED` and
  payment-failure cancellation emits `ORDER_CANCELLED` in the same
  transaction, and inventory-service releases the order's held stock.

## Cross-cutting patterns

- **Transactional outbox** in all three services, with a
  `FOR UPDATE SKIP LOCKED` claim, bounded lock hold, and a cross-replica
  per-order ordering guard — see
  [EVENT_FLOW.md](EVENT_FLOW.md#transactional-outbox-pattern).
- **Consumer idempotency** in all three services via `processed_events`,
  claimed inside the mutation's transaction.
- **Bounded retries with exponential backoff, then `<topic>.DLT`** in all
  three services — see [EVENT_FLOW.md](EVENT_FLOW.md#failure-behavior).
- **Optimistic locking** on the order aggregate (`orders.version`) and on
  `inventory_items`.
- **Bounded retention** in all three services for published outbox rows and
  expired ledger rows — see [EVENT_FLOW.md](EVENT_FLOW.md#retention).
- **Flyway migrations** with `ddl-auto=validate` everywhere; schemas hardened
  with NOT NULL and CHECK constraints so no write path can persist an
  unrepresentable row.
- **Testcontainers test suites** per service (order 346, inventory 99,
  payment 73) plus a 17-test cross-service end-to-end suite that runs all
  three boot jars as containers against real Kafka and three PostgreSQL
  instances.
- **Browser tests** of the shop page: 78 with a faked API and 6 against the running
  shop.
- **Tests of the admin page**: 138, in a real browser and over HTTP, against the running
  shop.
- **GitHub Actions CI** running all of these tests for every push to
  `main` and every pull request — see
  [DEVELOPMENT.md](DEVELOPMENT.md#continuous-integration).

## Not implemented (by design, for now)

- **notification-service** — no code in this repository. The shop sends no email, so it
  has no email check and no password reset.
- Redis or any distributed cache.
- Metrics/tracing beyond Actuator health and info on order-service.
- Load testing, continuous **deployment**, and cloud infrastructure (CI itself
  is implemented).
- A real payment provider — the gateway is explicitly simulated; the
  `PaymentGateway` interface is the seam for a real integration.
