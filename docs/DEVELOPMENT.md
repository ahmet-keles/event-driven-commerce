# Local Development

Everything below reflects the current repository layout: three independent
Maven projects under `services/`, a cross-service e2e module under
`integration-tests/`, no root aggregator POM, and two Compose files that together
start the whole shop.

## Requirements

Docker is all you need to start the shop and load products, and Git to clone it.
The rest is for development and tests.

| Requirement | Why |
|---|---|
| **Docker** (Docker Desktop, Colima, or any Docker-API-compatible engine) | Builds and runs the whole shop via Compose, **and** is required for the test suites — the integration tests use Testcontainers and start real containers. |
| **Git** | Source control. |
| **[uv](https://docs.astral.sh/uv/)** | Only for the Python and browser tests, and for running the Python scripts outside Docker. |
| **Google Chrome** | Only for the browser tests of the shop page and the admin page. |
| **Java 21** | Only for running a service or the Java tests on the host. All three services' `pom.xml` files set `<java.version>21</java.version>` and inherit the Spring Boot `4.1.1` parent, whose baseline is Java 21. The build will not run on an older JDK. |

No local Maven installation is needed: use the `./mvnw` wrapper inside each
service directory.

Check your toolchain:

```bash
docker info      # must succeed; the daemon has to be running
uv --version     # for the Python tests and scripts
java -version    # for host runs and Java tests: must report 21 (or the JDK your JAVA_HOME points at)
```

On Windows, a clone made before the `.gitattributes` files were added to
inventory-service and payment-service can still have `mvnw` files with Windows
line endings, which break the image build. After you pull, delete
`services/inventory-service/mvnw` and `services/payment-service/mvnw`, then run
`git checkout -- services/inventory-service/mvnw services/payment-service/mvnw`.

## Repository layout

```
compose.yaml                    postgres, inventory-postgres, payment-postgres, kafka, payment-service
compose.override.yaml           adds order-service, inventory-service, storefront, admin and the load-products command
.env.example                    the Compose defaults, to copy and change
.github/workflows/ci.yml        CI: service suites, e2e, Python checks, one-command start, shop page, admin page
.github/workflows/quick-start.yml   CI: the quick start on an empty machine
data/catalog.csv                the included products (your own file goes in data/ too)
docs/                           this documentation
integration-tests/              cross-service e2e suite
scripts/seed_catalog.py         loads products and stock from a CSV file
scripts/Dockerfile              the image that load-products runs that script in
scripts/verify-start.sh         proves that a fresh copy starts with one command
scripts/verify-storefront.sh    orders from the shop page in a real browser
scripts/verify-quick-start.sh   runs the commands of the quick start on an empty machine
storefront/public/              the shop page: HTML, CSS and JavaScript, no build step
storefront/nginx.conf           serves the page and passes /api/ to order-service
storefront/tests/               browser tests of the page
scripts/verify-admin.sh         checks the admin page in a real browser
admin/app.py                    the admin page's server: reads both databases and Kafka
admin/public/                   the admin page: HTML, CSS and JavaScript, no build step
admin/requirements.txt          the admin page's own packages, with exact versions
admin/Dockerfile                the image that the admin page runs in
admin/tests/                    tests of the admin page
services/order-service/         Spring Boot app, REST API + Kafka
services/inventory-service/     Spring Boot app, Kafka only (no HTTP)
services/payment-service/       Spring Boot app, Kafka only (no HTTP)
```

## 1. Environment variables (optional)

You can skip this step to start the shop: Compose has a default for every value
it needs. Create a `.env` file when you want other values, or when you run a service
or a Python script on the host:

```bash
cp .env.example .env
```

The values in `.env.example` are the same as the Compose defaults. Compose reads
`.env` from the repository root by itself, and its values replace the defaults.
Services on the host and the Python scripts do not open `.env`. Load it into your
terminal for them, as shown in the steps below.

| Variable | Used for | Default in Compose | Default on the host |
|---|---|---|---|
| `POSTGRES_DB` | order database | `commerce` | **none, must be set** |
| `POSTGRES_USER` | order database | `commerce_user` | **none, must be set** |
| `POSTGRES_PASSWORD` | order database | `change_me` | **none, must be set** |
| `POSTGRES_HOST` | order database | not used | `127.0.0.1` |
| `POSTGRES_PORT` | order database, published port | `5433` | `5433` |
| `INVENTORY_POSTGRES_DB` | inventory database | `inventory` | `inventory` |
| `INVENTORY_POSTGRES_USER` | inventory database | `inventory_user` | `inventory_user` |
| `INVENTORY_POSTGRES_PASSWORD` | inventory database | `change_me` | **none, must be set** |
| `INVENTORY_POSTGRES_HOST` | inventory database | not used | `127.0.0.1` |
| `INVENTORY_POSTGRES_PORT` | inventory database, published port | `5434` | `5434` |
| `PAYMENT_POSTGRES_DB` | payment database | `payment` | `payment` |
| `PAYMENT_POSTGRES_USER` | payment database | `payment_user` | `payment_user` |
| `PAYMENT_POSTGRES_PASSWORD` | payment database | `change_me` | **none, must be set** |
| `PAYMENT_POSTGRES_HOST` | payment database | not used | `127.0.0.1` |
| `PAYMENT_POSTGRES_PORT` | payment database, published port | `5435` | `5435` |
| `ORDER_SERVICE_PORT` | order API, published port | `8080` | not used, the service listens on `8080` |
| `STOREFRONT_PORT` | shop page, published port | `3000` | not used |
| `ADMIN_PORT` | admin page, published port | `3001` | not used |
| `KAFKA_PORT` | Kafka, published port | `29092` | not used, set the port in `KAFKA_BOOTSTRAP_SERVERS` |
| `KAFKA_BOOTSTRAP_SERVERS` | Kafka address | not used | `localhost:29092` |

"On the host" means a service started with `./mvnw`, or a Python script. Each
service needs only the variables of its own database, plus Kafka.
`scripts/seed_catalog.py` needs those of the order and inventory databases. In
Docker, Compose gives them to `load-products`.

The containers always reach each other by service name and internal port, for
example `postgres:5432` and `kafka:9092`. So the `*_HOST` variables and
`KAFKA_BOOTSTRAP_SERVERS` change nothing inside Docker, and the `*_PORT` variables
change only the port on your computer.

### Settings for a shop behind HTTPS

order-service has two settings for the login. Compose does not read them from `.env`.

| Variable | Used for | In Compose | Default on the host |
|---|---|---|---|
| `SERVER_SERVLET_SESSION_COOKIE_SECURE` | the browser sends the login cookie only over HTTPS | `false`, because the local shop has no HTTPS | `true` |
| `APP_WEBSITE_PUBLICORIGIN` | the address of the shop page, such as `https://shop.example`; calls from other websites are refused | not set | empty: the address of each request is used |

Behind a proxy that adds HTTPS, set the second one. order-service sees only plain HTTP
there and would refuse its own page. Write no `/` at the end, or the service does not
start.

A database keeps the name, user and password it was created with. If you change
them in `.env` later, the services can no longer connect. Put the old values
back, or run `docker compose down -v` and start again. **That deletes all data.**

`.env` is git-ignored — never commit it.

## 2. Start the shop

```bash
docker compose up -d --wait
```

This starts the shop page, the admin page, all three services, Kafka and the three
databases. The first run downloads the base images and builds the service images, so it takes
longer. The jars are built inside the images, so Java is not needed. After you change or pull
service code, add `--build`: Compose does not rebuild an existing image by itself.

`docker compose` reads `compose.yaml` and `compose.override.yaml` together. The
containers below run on the `commerce-net` bridge network, all with
`restart: unless-stopped`:

| Compose service | Container | Host port | Healthcheck |
|---|---|---|---|
| `postgres` | `commerce-postgres` | `${POSTGRES_PORT:-5433}` → 5432 | `pg_isready` over TCP, 15 s start period |
| `inventory-postgres` | `commerce-inventory-postgres` | `${INVENTORY_POSTGRES_PORT:-5434}` → 5432 | `pg_isready` over TCP, 15 s start period |
| `payment-postgres` | `commerce-payment-postgres` | `${PAYMENT_POSTGRES_PORT:-5435}` → 5432 | `pg_isready` over TCP, 15 s start period |
| `kafka` | `commerce-kafka` | `${KAFKA_PORT:-29092}` → 29092 (EXTERNAL listener) | `kafka-broker-api-versions.sh`, 30 s start period |
| `order-service` | `commerce-order-service` | `${ORDER_SERVICE_PORT:-8080}` → 8080 | `/actuator/health`, 300 s start period |
| `storefront` | `commerce-storefront` | `${STOREFRONT_PORT:-3000}` → 80 | the page itself |
| `admin` | `commerce-admin` | `${ADMIN_PORT:-3001}` → 8000 | `/health` |
| `inventory-service` | `commerce-inventory-service` | — (no HTTP surface) | none |
| `payment-service` | `commerce-payment-service` | — (no HTTP surface) | none |

All published ports listen only on this computer (`127.0.0.1`). Each service
starts after its own database and Kafka are healthy. The shop page starts after
order-service is healthy, and the admin page after the order database, the inventory
database and Kafka.

`--wait` returns when the databases, Kafka, order-service, storefront and admin are
healthy and the other two containers are **running**. inventory-service and payment-service have
no HTTP surface to probe, so `--wait` does **not** prove that they are ready.
Look at their logs for `Started InventoryServiceApplication` and
`Started PaymentServiceApplication`:

```bash
docker compose logs inventory-service payment-service
```

The PostgreSQL healthchecks probe `127.0.0.1:5432` rather than the unix socket
on purpose: during `initdb` the bootstrap server listens on the socket only, so
a socket probe would report ready before the database accepts client
connections.

Kafka runs as a single-node KRaft cluster (broker + controller in one process)
with 3 default partitions per topic, and `KAFKA_LOG_DIRS` pointed at the
`kafka_data` volume — so **topics and consumer offsets survive
`docker compose down`** along with all databases' data. Use
`docker compose down -v` to wipe every volume and start clean. The broker
gets a 30 s `stop_grace_period` for an orderly shutdown.

To bring up only part of the stack, name the services:
`docker compose up -d --wait postgres kafka`.

Check state:

```bash
docker compose ps          # includes each container's health status
docker compose logs -f kafka
```

## 3. Use the shop

### The page

The page is on `http://localhost:3000`, or on your `STOREFRONT_PORT` if you set one.
A new shop has no products, and the page shows the command that
[loads them](#load-the-product-catalog). Add products, submit the order and watch
its status until it is paid or cancelled. The order id is in the page address, so
you can reload the page.

nginx serves the files in `storefront/public/` straight from your copy of the
project. Change one and reload the page to see it. After a change to
`storefront/nginx.conf`, run `docker compose restart storefront`.

The page uses the order API below, through `/api/` on its own address. The API cannot
cancel an order. So if adding a product fails halfway, the unfinished order keeps its
reserved stock.

### The admin page

The admin page is on `http://localhost:3001`, or on your `ADMIN_PORT` if you set one.
It has no login. What a real shop must add is in the
[README](../README.md#open-the-admin-page).

- **Orders** has every order that was submitted or cancelled, newest first, 50 at a
  time. Click an order id to see its items.
- **Not submitted** has orders that are still being put together, or were left behind.
- **Stock** has what is available and what is reserved. Reserved includes sold items,
  because the project has no shipping step that takes them out.
- **Dead letters** has the same messages as `scripts/dead_letters.py list`. Run the
  command under a message to send it back. It uses uv on your computer, not Docker.

The page loads its data once. Press Refresh to load it again. If a database or Kafka
does not answer, only the pages that need it say so.

The files are inside the image. After a change in `admin/` or in
`scripts/dead_letters.py`, build it again:

```bash
docker compose up -d --build --wait admin
```

`admin/requirements.txt` has exact versions and the hash of every file, so the image
always gets the same packages. To change a version, write the new numbers here and
run it from the repository root:

```bash
printf '%s\n' flask==3.1.3 gunicorn==27.0.1 confluent-kafka==2.16.2 'psycopg[binary]==3.3.11' \
  | uv pip compile - --generate-hashes --no-annotate --no-header \
    --python-version 3.13 --python-platform linux -o admin/requirements.txt
```

### The order API

The API listens on `http://localhost:8080`, or on your `ORDER_SERVICE_PORT` if you
set one for Docker.

Health check:

```bash
curl http://localhost:8080/actuator/health
# says "status":"UP"
```

Exercise the API. A new shop has no products, so first
[load the product catalog](#load-the-product-catalog):

```bash
# 1. list the products and pick the id of one in USD
curl -s http://localhost:8080/api/products

# 2. create an order
curl -s -X POST http://localhost:8080/api/orders \
  -H 'Content-Type: application/json' \
  -d '{"customerId":"11111111-1111-1111-1111-111111111111","currency":"USD"}'

# 3. add an item (drives the inventory reservation flow)
curl -s -X POST http://localhost:8080/api/orders/<ORDER_ID>/items \
  -H 'Content-Type: application/json' \
  -d '{"productId":"<PRODUCT_ID>","quantity":2}'

# 4. submit the order — assembly is finished, no more items coming
curl -s -X POST http://localhost:8080/api/orders/<ORDER_ID>/submit

# 5. read the final state
curl -s http://localhost:8080/api/orders/<ORDER_ID>
```

You send only the product and the quantity. The server takes the price from the
catalog and ignores a `unitPrice` in the request. These requests are refused, and
the order stays as it was:

- a product that is not in the catalog: `404 product_not_found`
- a product in another currency than the order: `409 currency_mismatch`
- a quantity that is not a whole number above 0, such as `1.5`: `400 validation_error`

An order is confirmed only once it has been **submitted and every item is
reserved** — inventory reservation alone never confirms it; whichever of the
two happens last performs the transition. Confirmation then publishes
`ORDER_CONFIRMED` and starts the payment leg. If the charge is approved,
`status` stays CONFIRMED. If it is declined, `status` becomes CANCELLED and the
reserved stock is released. `status` is also CANCELLED if inventory could not be
reserved at all.

`paymentStatus` in the response shows the payment:

- `NOT_STARTED`: the order is not confirmed yet, or it was cancelled before the
  payment
- `PENDING`: the order is confirmed and the charge is not finished
- `COMPLETED`: the charge was approved
- `FAILED`: the charge was declined
- `NOT_REQUIRED`: the total is 0. The order is confirmed without a charge, and no
  `ORDER_CONFIRMED` is published

To see the charge itself, [look in the payment database](#inspecting-state).

## 4. Run order-service and inventory-service on the host

This is for development. It needs Java 21 and a `.env` file
([step 1](#1-environment-variables-optional)). Stop the full stack first, then
start only the databases, Kafka and payment-service:

```bash
docker compose down
docker compose -f compose.yaml up -d --wait
```

Do not skip `docker compose down`. The second command does not stop the
order-service and inventory-service containers. Both copies of order-service would
then want port `8080`, and both copies of each service would share one Kafka
consumer group, so each copy would get only part of the messages.

Start order-service from the repository root:

```bash
cd services/order-service

set -a
source ../../.env
set +a

./mvnw spring-boot:run
```

Start inventory-service the same way in a second terminal, from
`services/inventory-service`.

Flyway applies the migrations on startup and Hibernate validates the mappings against
the result.

inventory-service has **no HTTP endpoint and no actuator** — it is a Kafka
consumer/publisher process. Verify it by watching its log (`Processed inventory
reservation for order …`) or by querying its database.

The shop page and the admin page are not part of this setup. They are in
`compose.override.yaml`, together with the order-service container. Use the API on port `8080`.

To go back, stop both services with Ctrl+C and run `docker compose up -d --wait`.

To run only one of the two on the host, keep the full stack and stop just its
container, for example `docker compose stop order-service`. Then start that
service with `./mvnw` as above.

## 5. payment-service

payment-service is in `compose.yaml`, so it runs as a container in both setups
above. Inside the network it talks to `payment-postgres:5432` and the broker's
internal listener `kafka:9092`. The database name, user and password from `.env`
apply to both the container and a host run.

For a faster dev loop you can run it on the host instead — stop the container
first so two instances don't compete in the same consumer group:

```bash
docker compose stop payment-service

cd services/payment-service

set -a
source ../../.env
set +a

./mvnw spring-boot:run
```

Like inventory-service, this is a Kafka consumer/publisher process with **no
HTTP endpoint and no actuator** — which is also why its container declares no
healthcheck: there is nothing meaningful to probe, so its readiness ordering
comes from `depends_on` and its liveness from
`docker compose logs -f payment-service`. It consumes `ORDER_CONFIRMED` from
`order.events`, charges through the **simulated** gateway, records the result
in its `payments` table (at most one payment per order, enforced by a unique
constraint), and publishes `PAYMENT_COMPLETED` or `PAYMENT_FAILED` to
`payment.events` — which order-service consumes and deduplicates by eventId.

The gateway is deterministic and never touches real money: totals **strictly
below** `app.payment.gateway.decline-threshold` (default `1000.00`) are
approved, totals at or above it are declined. So a `2 × 9.99` order pays
successfully, while a single item at `1000.00` produces a `PAYMENT_FAILED`
with a decline reason — useful for exercising both saga branches on purpose.

Verify it by watching its log (`Recorded completed payment …` /
`Recorded failed payment …` on the order-service side) or by querying its
database (see below).

## Load the product catalog

The catalog is the list of products the shop sells. Name, price and currency are
in the `products` table of the order database. Stock is in the `inventory_items`
table of the inventory database. One script fills both from a CSV file.

A new shop starts with empty databases: no products and no stock. The services
create the tables when they start, so [start the shop](#2-start-the-shop) first.

From the repository root:

```bash
docker compose run --rm load-products
```

This loads `data/catalog.csv`, a set of invented products in USD. Some cost
1000.00 or more, so you can see a declined payment. One has no stock left, so you
can see a cancelled order.

The first run builds a small image with Python and the database driver. The script
and the `data/` folder are not in the image, so you can change them without a new
build. The command does not start, stop or replace any container of the shop, and it
removes its own container at the end. It uses the names, users and passwords from
`.env` if you have one. Compose does not rebuild this image by itself, so after a
change to `uv.lock` or `scripts/Dockerfile` run
`docker compose run --rm --build load-products` once.

A table can be missing while its service is still starting. The script waits up to 60
seconds for it. If the table is still missing then, the script names it, stops and
writes nothing. Look at the logs of order-service and inventory-service, then run it
again. To change the limit, give the number of seconds:

```bash
docker compose run --rm load-products --wait 120
```

### Use your own products

Replace `data/catalog.csv`, or put another file in `data/` and give its path. The
command sees no other folder:

```bash
docker compose run --rm load-products data/my-products.csv
```

Save the file as UTF-8, with commas between the values, a header row and these
columns:

| Column | Rule |
|---|---|
| `code` | Your own product code. Not empty, and used only once in the file |
| `name` | Not empty |
| `price` | Zero or more, at most 2 decimals, with a dot: `12.50`. At most 36 digits before the dot |
| `currency` | 3 capital letters, for example `USD` |
| `stock` | A whole number from 0 to 2147483647 |

Each of these columns must appear exactly once in the header. Other columns are
allowed and ignored. Put double quotes around a value that contains a comma:
`"Shelf, wide"`.

The script checks the whole file before it writes anything. It stops at the first
problem, gives the reason and writes nothing. If the problem is in one row, it
also gives the row number:

- Counting starts at 1 with the first row of the file, normally the header.
- A row with only empty cells is skipped, but it still counts.
- A line break inside a quoted cell does not start a new row. After such a cell,
  the row number is lower than the line number in a text editor.
- For broken quotes, it is the row where the broken row starts.

Some versions of Excel save a CSV file with semicolons. The script refuses such a
file and asks you to save it with commas. Check the prices too: `12,50` must
become `12.50`.

The product ID is made from the code, so the same code always gives the same ID.
If you change a code, the shop gets a new product and the old one stays.

### Run it again

You can run the script as often as you like, also after it stopped halfway. The
next run completes the work.

| A new run does | A new run does not |
|---|---|
| Update the name, price and currency of products in the file | Change stock that already exists. It does not restock |
| Add new products with their stock | Remove products that are missing from the file |
| Add stock for a product that has no stock row | Change the price of items already in an order |

Stock is saved before products. If the script stops in between, there can be
stock for a product that is not listed yet, but never a listed product without a
stock row.

### Run the script without Docker

When you work on the script itself, you can run it with uv while the shop is
running. The script does not open `.env`, so load that file into your terminal first:

```bash
cp .env.example .env   # only if you have no .env yet

set -a
source .env
set +a

uv run python scripts/seed_catalog.py
```

It takes the same options, and your file can be in any folder.

## Inspecting state

These commands use the default database names and users. Change them if your
`.env` has other values.

```bash
# orders and their outbox
docker exec -it commerce-postgres psql -U commerce_user -d commerce \
  -c "SELECT id, status, total_amount FROM orders ORDER BY created_at DESC LIMIT 5;" \
  -c "SELECT event_type, published_at FROM outbox_events ORDER BY occurred_at DESC LIMIT 10;"

# inventory, de-duplication log and outbox
docker exec -it commerce-inventory-postgres psql -U inventory_user -d inventory \
  -c "SELECT * FROM inventory_items;" \
  -c "SELECT event_id, event_type FROM processed_events ORDER BY processed_at DESC LIMIT 10;"

# payments and the payment outbox
docker exec -it commerce-payment-postgres psql -U payment_user -d payment \
  -c "SELECT order_id, amount, status, failure_reason FROM payments ORDER BY created_at DESC LIMIT 5;" \
  -c "SELECT event_type, published_at FROM outbox_events ORDER BY occurred_at DESC LIMIT 10;"

# topic contents (also works for inventory.events and payment.events)
docker exec -it commerce-kafka \
  /opt/kafka/bin/kafka-console-consumer.sh \
  --bootstrap-server localhost:9092 --topic order.events --from-beginning
```

## Check the one-command start

```bash
bash scripts/verify-start.sh
```

It copies the project without `.env` and without built jars, like a fresh clone,
and starts everything with `docker compose up -d --wait`. It needs Docker, Git,
`curl` and `python3`, but not uv.
It uses its own container names, volumes and ports, so it does not touch your
running shop, and it removes them at the end. It proves that:

- Compose works without `.env`, and values from `.env` replace the defaults
- all published ports are limited to `127.0.0.1`
- `docker compose run --rm load-products` loads `data/catalog.csv` into the new shop,
  and another file from `data/`
- a bad file and a missing file are refused with the reason, and nothing changes
- loading does not start, stop or replace any container of the shop
- an order for a product from that file is confirmed and paid at the catalog
  price, and the stock goes down
- an order for more than the stock is cancelled, and the stock stays the same

The proof is in `target/verify-start/report.md`. The `start` job on GitHub runs the
same script on every pull request into `main`.

## Check the shop page

```bash
bash scripts/verify-storefront.sh
```

It starts a fresh copy like the script above, with its own names and a free port,
and uses the page in a real browser. It also needs uv and Google Chrome. It proves
that:

- the empty shop shows the load command, and after loading the page lists the whole
  catalog
- a normal order is paid, one of 1000.00 or more is declined, and a sold-out product
  is cancelled
- the page handles wrong quantities, errors, retries and reloads, and sign-up, login and
  "Your orders". These 78 tests use a faked API. The other 6 use the running shop
- a second start loads nothing and keeps a changed price and stock
- the page still reaches order-service after that container gets a new address

The proof is in `target/verify-storefront/report.md`. The `storefront` job on GitHub
runs the same script. `scripts/check.sh` does not run the browser tests.

While you work on the page, you can run only the tests with the faked API against
your running shop:

```bash
uv sync --group browser
STOREFRONT_URL=http://127.0.0.1:3000 uv run --no-sync pytest storefront/tests \
  -m "not running_shop and not empty_shop"
```

## Check the admin page

```bash
bash scripts/verify-admin.sh
```

It starts a fresh copy like the scripts above, with its own names and ports, and needs
Docker, uv and Google Chrome. It takes between 8 and 25 minutes. Close other heavy
programs first, because on a very busy computer a test can run out of time. It proves
that:

- the empty shop has a clear text on every page
- orders, items, stock and dead letters are the same as in the databases and in
  `scripts/dead_letters.py list`
- with a database or Kafka stopped or frozen, only its own part is missing, and it
  comes back without a restart
- the page cannot write, and using all of it changes nothing
- other host names are refused, and the ports of the shop page and the order API show
  nothing of it

The proof is in `target/verify-admin/report.md`. The `admin` job on GitHub runs the
same script. `scripts/check.sh` does not run these tests.

## Check the quick start

```bash
bash scripts/verify-quick-start.sh
```

It starts an empty Docker inside one container, clones the project there and runs
the commands of [the quick start](QUICK_START.md) unchanged. It checks the result of
every step and measures the time, with nothing downloaded before and again with the
images kept. It fails if the way from the clone to a paid order takes more than 10
minutes. It needs Docker, Git and `python3`, and the container runs with
`--privileged`. The script removes the container at the end.

The run needs a lot of CPU, so it first waits until no other container and no Maven
runs. `--now` skips that. `QUICK_START_IGNORE` is a pattern for containers that it
should not wait for.

The commands come from the guide, so a changed guide is a changed test. Each `bash`
block there needs a line `<!-- step: NAME -->` above it. A new published port must
also be changed in the guide's `change-ports` step.

To check only the form of the guide, without Docker, add `--check-guide`. The times
and logs are in `target/verify-quick-start/`. The `quick-start` job on GitHub runs the
same script and shows the times, also when it fails.

## Running the test suites

The suites are independent; run each from its own service directory. **Docker
must be running** — Testcontainers starts `postgres:17-alpine` and
`apache/kafka:4.0.0` containers per test class that needs them, and the first
run pulls those images. The tests do **not** use `.env` or the Compose stack:
each test registers its container's JDBC URL and bootstrap servers through
`@DynamicPropertySource`, so no environment variables are required.

```bash
# from the repository root, one suite at a time
(cd services/order-service && ./mvnw test)
(cd services/inventory-service && ./mvnw test)
(cd services/payment-service && ./mvnw test)
```

Run a single class or method with the Surefire filter:

```bash
./mvnw test -Dtest=OrderApiIntegrationTest
./mvnw test -Dtest='OrderTest#addItemUpdatesTotal'
```

### What each suite covers

**order-service** (`services/order-service/src/test`)

| Test | Type | Covers |
|---|---|---|
| `domain/OrderTest`, `domain/OrderItemTest` | plain unit | Invariants, totals, `confirm()`/`cancel()` idempotency, terminal-state guards (a confirmed order is not cancelled and vice versa), defensive item list |
| `service/OrderServiceTest` | unit (mocks) | Confirming and cancelling a pending order, cancellation idempotency, cancelling an unknown order |
| `messaging/InventoryEventsConsumerTest` | unit (mocks) | `INVENTORY_RESERVED` and `INVENTORY_RESERVATION_FAILED` handling (including the `INVENTORY_ITEM_NOT_FOUND` reason), ignoring other types, rejecting malformed messages |
| `outbox/OutboxPublisherTest` | unit (mocks) | Publish success marks the row; failure leaves it for retry |
| `PostgreSQLIntegrationTest` | Testcontainers base | Starts PostgreSQL; sets `app.kafka.enabled=false` so subclasses need no broker |
| `OrderServiceApplicationTests`, `repository/OrderRepositoryIntegrationTest`, `api/OrderApiIntegrationTest`, `outbox/OrderOutboxIntegrationTest` | Postgres integration | Context load, persistence, full REST surface incl. validation/404s, outbox writes and transactional rollback |
| `outbox/KafkaOutboxIntegrationTest` | Postgres + Kafka | An `ORDER_CREATED` outbox row really reaches `order.events` |

**inventory-service** (`services/inventory-service/src/test`)

| Test | Type | Covers |
|---|---|---|
| `InventoryItemTest` | plain unit | Reservation rules, negative/zero quantities, invalid construction |
| `OrderEventsConsumerTest` | unit (mocks) | `ORDER_ITEM_ADDED` handling, ignoring other types, rejecting malformed messages |
| `InventoryReservationServiceTest` | unit (mocks) | Duplicate events short-circuit before any reservation attempt; insufficient stock and unknown items each write exactly one `INVENTORY_RESERVATION_FAILED` event; success still writes `INVENTORY_RESERVED` |
| `InventoryOutboxPublisherTest` | unit (mocks) | Publish success/failure bookkeeping |
| `PostgreSQLIntegrationTest` | Testcontainers base | Starts PostgreSQL; disables listener auto-startup and the outbox publisher so subclasses need no broker |
| `InventoryReservationIntegrationTest` | Postgres integration | Reserve + `processed_events` + outbox in one transaction, duplicate suppression, and a committed `INVENTORY_RESERVATION_FAILED` row for both insufficient stock and unknown items |
| `KafkaInventoryIntegrationTest` | Postgres + Kafka | A real `ORDER_ITEM_ADDED` message reserves stock once, even when delivered twice |

### Troubleshooting tests

- *`Could not find a valid Docker environment`* — the Docker daemon is not
  running or your user cannot reach the socket. If the attempted-configuration
  detail shows *`client version 1.32 is too old. Minimum supported API version
  is 1.40`*, the daemon is fine — the failure means an old Testcontainers 1.x
  client: Docker 29 raised the daemon's minimum API version above what 1.x
  pins. All modules here use Testcontainers 2.x, which negotiates the API
  version, so no `DOCKER_API_VERSION` / `DOCKER_MIN_API_VERSION` override is
  ever needed; if you see this error, the module is somehow resolving an old
  Testcontainers — check `./mvnw dependency:list -DincludeGroupIds=org.testcontainers`.
- *Image pull timeouts on the first run* — pre-pull with
  `docker pull postgres:17-alpine && docker pull apache/kafka:4.0.0`
  (plus `docker pull eclipse-temurin:21-jre` for the e2e suite).
- *Port conflicts* — Testcontainers uses random host ports and does not clash
  with the Compose stack; conflicts on `3000`/`3001`/`5433`/`5434`/`5435`/`8080`/`29092` come
  from another Compose stack, a service on the host, or a local PostgreSQL/Kafka
  install.

## Continuous integration

`.github/workflows/ci.yml` runs on every push to `main` and every pull request
targeting `main`:

- A matrix job per service (`inventory-service`, `order-service`,
  `payment-service`) on
  `ubuntu-latest`, with `fail-fast: false` so every service's result is
  reported — the workflow still fails if any service fails.
- An independent `e2e` job that builds all three boot jars and runs the
  cross-service suite in `integration-tests/`.
- An independent `python` job that runs `uv run ruff check .` and
  `uv run pytest -q`, the same commands as `scripts/check.sh`.
- An independent `start` job that runs
  `scripts/verify-start.sh` ([what it proves](#check-the-one-command-start)). If
  it fails, the job prints the proof and the logs.
- An independent `storefront` job that runs `scripts/verify-storefront.sh`
  ([what it proves](#check-the-shop-page)) with the Chrome that the runner has. If it
  fails, the job prints the proof and the logs too.
- An independent `admin` job that runs `scripts/verify-admin.sh`
  ([what it proves](#check-the-admin-page)), also with the Chrome of the runner and with
  the same output if it fails.
- In the matrix and `e2e` jobs, `actions/setup-java@v4` with the Temurin
  distribution, `java-version: '21'`, and a per-job Maven cache: each matrix leg
  keys on its own service's `pom.xml`, and the `e2e` job keys on the `pom.xml` files of everything it
  builds — the three services and the e2e module. Cache entries are immutable per
  key, so jobs that run in parallel deliberately do not share a key.
- `.github/scripts/prepare-docker.sh` before the tests: fails fast with a
  readable error when the Docker daemon is unusable, logs the daemon's version
  and API range, and pre-pulls the images with retries so a registry
  hiccup or Docker Hub rate limit surfaces as an attributed pull failure
  instead of a Testcontainers startup error buried in a test log.
- `./mvnw -B --no-transfer-progress test` in the module directory — the same
  command you run locally.
- 30-minute timeout per job, 45 minutes for `start` and `storefront`, 90 minutes for `admin`, and read-only `contents`
  permission.

`.github/workflows/quick-start.yml` runs at the same times. Its one job,
`quick-start`, runs `scripts/verify-quick-start.sh` ([what it proves](#check-the-quick-start)).
It does not pull images first, so its times include every download. It has a 45-minute
timeout and shows the times also when it fails.

No further Docker setup is needed: `ubuntu-latest` runners ship with a running
Docker daemon, which is all Testcontainers requires to start the PostgreSQL and
Kafka containers. Only the `start`, `storefront`, `admin` and `quick-start` jobs use the Compose files. No job needs a
`.env` file.

CI runs the same commands you run locally, so a green `./mvnw test` in each
service directory is a reliable predictor of green service jobs.

## Building without tests

```bash
cd services/order-service && ./mvnw -DskipTests package
```

Produces an executable jar in `target/`. Each service must be built separately;
there is no parent POM that builds them all.

## Working with AI agents

A Claude Code hook, `scripts/docker_guard.py`, blocks agents from changing the
main Docker containers and their data. Read-only commands such as `docker ps`
still work.

Agents test with a separate Compose project, for example `-p commerce-check`.
The Compose files set fixed container names, ports and a network name, so a second
project also needs an override file that changes them. `scripts/verify.sh` shows
how.

The commands the hook can't catch are listed at the top of the script.
