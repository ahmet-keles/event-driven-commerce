# Start, stop and quick start

**What it is**: One command starts the whole shop on your computer: the page, three services, three databases and Kafka. Also called "the stack" or "Docker Compose". [QUICK_START.md](../QUICK_START.md) is the guide from an empty folder to a paid order.

**How to reach it**: a terminal in the project folder, with Docker running. No `.env` file is needed.

**How to use it**

| You want to | Command |
|---|---|
| Start | `docker compose up -d --wait` |
| Load the products, needed once | `docker compose run --rm load-products` |
| See what runs | `docker compose ps` |
| Read the logs | `docker compose logs inventory-service payment-service` |
| Stop and keep the data | `docker compose down` |
| Stop and **delete all data** | `docker compose down -v` |
| Also delete the images built for the shop | `docker compose --profile '*' down -v --rmi local` |

To change ports, set the variables below in `.env` or in the terminal before the start command.

**How to check it works**: the start command ends with exit code 0, and `curl http://localhost:8080/actuator/health` answers `{"groups":["liveness","readiness"],"status":"UP"}`. inventory-service and payment-service have no health check, so also [place an order](order-api.md) and see it paid. Scripts: `scripts/verify-start.sh` and `scripts/verify-quick-start.sh`.

**Names to drive it**

- Ports, all on `127.0.0.1`: `STOREFRONT_PORT` 3000, `ORDER_SERVICE_PORT` 8080, `POSTGRES_PORT` 5433, `INVENTORY_POSTGRES_PORT` 5434, `PAYMENT_POSTGRES_PORT` 5435, `KAFKA_PORT` 29092.
- Services: `storefront`, `order-service`, `inventory-service`, `payment-service`, `postgres`, `inventory-postgres`, `payment-postgres`, `kafka`. `load-products` runs only when you call it.

**Known limits**

- Only one copy runs at a time, because the container names, the ports and the network `commerce-net` are fixed.
- For your own computer only: public default passwords, simulated payments, and accounts without an email check.
- Not checked: `down -v` without `--rmi local`, ports set in a `.env` file (they were set in the terminal), the fixed container names and `commerce-net` (this run used its own names), and Windows.
