# Quick start

This guide takes you from an empty folder to a paid order in a shop that runs on
your computer. It also shows how to look for failed messages, change ports, stop
the shop and delete it again.

**For your own computer only, not for production.** Customers can have an account, but
nobody checks that an email address is theirs. The database passwords are public and
the payments are simulated. See
[Before you run a real shop](#before-you-run-a-real-shop).

## What you need

| Requirement | Why |
|---|---|
| Docker with Compose v2 | Builds and runs everything. `docker compose version` must work, and Docker must be running |
| Git | Downloads the project |
| curl | Talks to the order API |

We measured what the shop uses. These are not minimums: the running containers used
about 1.8 GB of memory when idle, and the disk held 2.2 GB of images and 2.3 GB of
build cache. The memory used while building was not measured.

You do not need Java, Maven or Python. The commands are for a macOS or Linux
terminal. Windows is not tested.

These ports must be free: `3000`, `3001`, `8080`, `5433`, `5434`, `5435` and `29092`. If one is
taken, [change the ports](#change-the-ports) before you start.

Run only one copy of the shop at a time. The container names are fixed, so a
second copy in another folder cannot start.

## How long it takes

Measured on 2026-12-28, in seconds, on a GitHub machine with 4 CPUs and 15.6 GB of
memory for Docker:

| Step | First time | Again, with new data |
|---|---|---|
| Get the project | 0 | - |
| Start the shop | 96 | 44 |
| Load the products | 6 | 1 |
| Place an order and wait until it is paid | 3 | 5 |
| **Total** | **105** | **50** |

"First time" is an empty Docker: no images and no build cache. "Again" is after
the data was deleted and the images were kept. This was one run. Installing Docker
is not included.

Your computer can be much slower. On a busy M-series laptop with 7.7 GB of memory
for Docker, two first runs took 513 and 552 seconds. The first run also depends on
your internet connection, because it downloads base images and Java libraries.

The slowest parts on GitHub were the builds of the three services (34, 27 and 17
seconds, which includes waiting for each other). The largest downloads took 7 seconds
each. The `quick-start` job measures the times again on every change.

## 1. Get the project

<!-- step: clone -->
```bash
git clone https://github.com/ahmet-keles/event-driven-commerce.git
cd event-driven-commerce
```

Run all other commands in this folder and in the same terminal.

## 2. Start the shop

<!-- step: start -->
```bash
docker compose up -d --wait
```

The first run builds the images. When the command ends without an error, 9
containers are running: the shop page, the admin page, three services, three
databases and Kafka.

It also proves that the databases, Kafka, the order API and both pages are healthy.
inventory-service and payment-service have no health check, so for them it only
proves that the container is running. A paid order in step 5 proves that they work.

## 3. Load the products

A new shop has no products and no stock.

<!-- step: load-products -->
```bash
docker compose run --rm load-products
```

The last line is:

```text
Loaded 24 products. Added stock for 24 that had none.
```

These are invented products. To load your own CSV file, see
[Use your own products](DEVELOPMENT.md#use-your-own-products).

## 4. Place an order

This lists the products, creates an order, adds 2 stoneware coffee mugs of 12.50
USD and submits the order:

<!-- step: place-order -->
```bash
curl -s -w '\n' http://localhost:8080/api/products

ORDER_ID=$(curl -s -X POST http://localhost:8080/api/orders \
  -H 'Content-Type: application/json' \
  -d '{"customerId":"11111111-1111-1111-1111-111111111111","currency":"USD"}' \
  | cut -d'"' -f4)
echo "Order: $ORDER_ID"

curl -s -w '\n' -X POST "http://localhost:8080/api/orders/$ORDER_ID/items" \
  -H 'Content-Type: application/json' \
  -d '{"productId":"fdf43539-c122-54c2-b11d-dcea580c2144","quantity":2}'

curl -s -w '\n' -X POST "http://localhost:8080/api/orders/$ORDER_ID/submit"
```

The first line of output is the product list. Then comes the ID of your new order,
for example:

```text
Order: 119ce3bc-f162-4fb9-8177-f310675cbebd
```

The last two lines show the order after each change. The last one contains
`"submitted":true`.

The mug has the same product ID in every shop, because the ID is made from its
product code. To order something else, take another `id` from the product list. The
server takes the price from the catalog, so you send only the product and the
quantity.

## 5. Check that it is paid

<!-- step: check-order -->
```bash
curl -s "http://localhost:8080/api/orders/$ORDER_ID"
```

The services work in the background, so the order is not paid at once. Run the
command again until `status` is `CONFIRMED` and `paymentStatus` is `COMPLETED`. It
took 2 to 5 seconds when we measured it. The response, shortened and with line
breaks added:

```text
{
  "id": "119ce3bc-f162-4fb9-8177-f310675cbebd",
  "status": "CONFIRMED",
  "paymentStatus": "COMPLETED",
  "submitted": true,
  "totalAmount": 25.00,
  "currency": "USD",
  "items": [
    {
      "productId": "fdf43539-c122-54c2-b11d-dcea580c2144",
      "quantity": 2,
      "unitPrice": 12.50,
      "subtotal": 25.00
    }
  ]
}
```

The payment is simulated and no money moves. A total of 1000.00 or more is
declined, and the order is then cancelled. All statuses are explained in
[The order API](DEVELOPMENT.md#the-order-api).

## Pages of the shop

### Shop page

Open `http://localhost:3000` in a browser. You can do the same there without curl:

1. Choose "Add" next to a product. Change the quantity under "Your order" if you
   want more.
2. Choose "Submit order".
3. Watch the status until it says "Paid".

You do not need an account to order. With one, you can find your orders again:

1. Choose "Sign up". Enter an email address and a password of at least 15 characters.
2. Log in with them. Signing up does not log you in.
3. Orders you place now belong to your account. "Your orders" lists them.

An order you started before you logged in stays a guest order. **If you forget your
password, you cannot get back into the account.** There is no way to reset it yet.

An order of 1000.00 or more ends as "Cancelled: payment declined". A product without
stock, such as the camping lantern, ends as "Cancelled: out of stock".

If the page says that the shop has no products yet, do
[step 3](#3-load-the-products) and reload the page. To change how the page looks, see
[The page](DEVELOPMENT.md#the-page).

### Admin page

Open `http://localhost:3001` in a browser. This page is for the person who runs the
shop. It shows:

- the orders, newest first, with the items of each order
- the orders that were started but never submitted
- how much of each product is available and reserved
- the [failed messages](#look-for-failed-messages) that wait for you

It only reads and changes nothing. It shows new data when you choose "Refresh".

**The admin page has no login.** It is private only because other computers cannot
reach it. Everyone who uses this computer can open it.

Under each failed message is a command that sends it back. That command needs
[uv](https://docs.astral.sh/uv/) on your computer. Without uv, use the command in
[Look for failed messages](#look-for-failed-messages).

## Look for failed messages

The services send each other messages through Kafka. A message that a service
cannot process is moved to a separate topic, so it does not block the others. It is
then called a dead letter. This lists the ones that wait for you:

<!-- step: dead-letters -->
```bash
docker run --rm --network commerce-net \
  -e KAFKA_BOOTSTRAP_SERVERS=kafka:9092 \
  -v "$PWD/scripts:/scripts:ro" \
  ghcr.io/astral-sh/uv:python3.13-bookworm-slim \
  uv run -q --no-project --with confluent-kafka python /scripts/dead_letters.py list
```

The first run downloads a small Python image. In a healthy shop the last line is:

```text
No messages are waiting.
```

We sent a broken message to the shop to see what a dead letter looks like:

```text
inventory.events.DLT/0/0
  event:   unknown
  order:   unknown
  failed:  2026-12-27 20:19:10 UTC
  service: order-service
  reason:  Listener method 'public void com.ahmetkeles.orderservice.messaging.InventoryEventsConsumer.consume(java.lang.String)' threw exception; Malformed inventory event envelope
```

The first line is the ID of the message. `service` is the one that failed, and
`reason` says why. For a readable message, `event` and `order` are filled in too.

To send a message back, fix the cause first. Then run the same command with
`send` and the ID in place of `list`, for example
`send inventory.events.DLT/0/0`. A broken message like this one fails again. Read
[Dead letters](EVENT_FLOW.md#dead-letters-list-and-send-back) before you send
anything.

## Stop the shop

<!-- step: stop -->
```bash
docker compose down
```

This removes the containers. Your products and orders stay. To start again, use
the command from [step 2](#2-start-the-shop).

## Change the ports

Every port on your computer has a variable:

| Variable | Default | Used for |
|---|---|---|
| `STOREFRONT_PORT` | `3000` | Shop page |
| `ADMIN_PORT` | `3001` | Admin page |
| `ORDER_SERVICE_PORT` | `8080` | Order API |
| `POSTGRES_PORT` | `5433` | Order database |
| `INVENTORY_POSTGRES_PORT` | `5434` | Inventory database |
| `PAYMENT_POSTGRES_PORT` | `5435` | Payment database |
| `KAFKA_PORT` | `29092` | Kafka |

Docker Compose reads them from a file named `.env` in the project folder. You need
only the ones you want to change. This example changes all seven and starts the shop.

**It overwrites your `.env` file if you already have one.**

<!-- step: change-ports -->
```bash
printf '%s\n' \
  STOREFRONT_PORT=13000 \
  ADMIN_PORT=13001 \
  ORDER_SERVICE_PORT=18080 \
  POSTGRES_PORT=15433 \
  INVENTORY_POSTGRES_PORT=15434 \
  PAYMENT_POSTGRES_PORT=15435 \
  KAFKA_PORT=19092 > .env
docker compose up -d --wait
```

- The shop page is now on `http://localhost:13000`, and the admin page on
  `http://localhost:13001`.
- The `curl` commands in this guide need the new port, here
  `http://localhost:18080`.
- The services in Docker still find each other. The command for failed messages
  also stays the same.
- A program that runs on your computer, outside Docker, needs the new Kafka
  address: `KAFKA_BOOTSTRAP_SERVERS=localhost:19092`.
- To go back to the default ports, delete `.env` and run the start command again.

## Delete the data

**This deletes all products, stock, orders, payments and messages. You cannot undo
it.**

<!-- step: wipe-data -->
```bash
docker compose down -v
```

The images stay, so the next start is quick. The new shop is empty, so
[load the products](#3-load-the-products) again. A `.env` file also stays, with
the ports in it.

## Delete everything

**This also deletes all data.** It removes the containers, the data, the network
and the images that were built for the shop:

<!-- step: wipe-everything -->
```bash
docker compose --profile '*' down -v --rmi local
```

These things remain:

- The project folder. Delete it yourself.
- The downloaded images of PostgreSQL, Kafka, nginx and the Python tool. Other
  projects on your computer may use them too.
- About 2 GB of build cache. `docker builder prune` removes unused build cache, but
  also that of your other projects. Their next build is then slower.

## Before you run a real shop

This project does not include:

- **Email checks.** The shop sends no email. Anyone can sign up with an address that is
  not theirs, and a forgotten password means a lost account. Do not make the shop public
  before this is added.
- **Protection for guest orders.** Only its own customer can open an order placed with an
  account. Anyone who knows the ID of a guest order can read it, and can change it until
  it is submitted.
- **A limit on calls.** After 10 wrong passwords an email address must wait 15 minutes.
  There is no limit for one computer that tries many addresses.
- **A login for the admin page.** Anyone who can
  reach the admin page can read all orders, the stock and the failed messages. On your
  computer the ports accept only local connections. The README lists what
  [the admin page needs](../README.md#open-the-admin-page) before others may reach it.
- **Real payments.** The payment gateway is simulated and decides only by the
  total.
- **Taxes.** The total is price times quantity.
- **Shipping.** An order has no address and no delivery.

You must also change this setup:

- **Passwords.** The defaults of the databases are in this public repository.
- **HTTPS.** On your computer the login cookie also works without HTTPS. A real shop needs
  HTTPS and the [two settings for it](DEVELOPMENT.md#settings-for-a-shop-behind-https).
- **Kafka.** It runs as one node with one copy of each message, and without a
  password or encryption. If its disk is lost, the messages are lost.

## If something goes wrong

**A port is already in use.** Stop the other program, or
[change the ports](#change-the-ports).

**`The container name "/commerce-kafka" is already in use`**, or the same with
another name. Another copy of the shop exists on this computer. Run
`docker compose down` in the folder of that copy. Its data stays. Then start again.

**`container commerce-order-service is unhealthy`.** The order API did not answer
within about 7 minutes. On a slow or busy computer, close other programs and run
`docker compose up -d --wait` again. If it fails again, read the reason with
`docker compose logs order-service`.

**The order is not paid yet.** Wait a few seconds and run the command from
[step 5](#5-check-that-it-is-paid) again. If nothing changes, read the logs with
`docker compose logs order-service inventory-service payment-service`.

## Read more

- [Local development](DEVELOPMENT.md): all settings, your own products, running a
  service outside Docker, and the tests
- [Architecture](ARCHITECTURE.md): the services and the life of an order
- [Event flow](EVENT_FLOW.md): the Kafka topics, retries and dead letters
