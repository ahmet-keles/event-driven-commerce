#!/usr/bin/env bash
# Starts all three services, Kafka and three databases in Docker, places real orders,
# and writes the proof to target/verify/report.md. Each project copy gets its own ports.
set -euo pipefail
cd "$(dirname "$0")/.."
docker_app=/Applications/Docker.app/Contents/Resources/bin
if [ -d "$docker_app" ]; then export PATH="$docker_app:$PATH"; fi
if [ -x /usr/libexec/java_home ]; then JAVA_HOME=$(/usr/libexec/java_home -v 21); export JAVA_HOME; fi
id=$(pwd | cksum | cut -d' ' -f1)
port=$((20000 + id % 10000)); url="http://localhost:$port"; name="verify-$id"
out="$PWD/target/verify"; mkdir -p "$out"; report="$out/report.md"
export POSTGRES_DB=commerce POSTGRES_USER=commerce_user POSTGRES_PASSWORD=verify-only
export INVENTORY_POSTGRES_DB=inventory INVENTORY_POSTGRES_USER=inventory_user INVENTORY_POSTGRES_PASSWORD=verify-only
export PAYMENT_POSTGRES_DB=payment PAYMENT_POSTGRES_USER=payment_user PAYMENT_POSTGRES_PASSWORD=verify-only

echo "Building the three services ..."
for s in order inventory payment; do
  (cd "services/$s-service" && ./mvnw -B -q --no-transfer-progress -DskipTests package) > "$out/build-$s.log" 2>&1 \
    || { tail -40 "$out/build-$s.log" >&2; exit 1; }
  cp "$(ls services/$s-service/target/*.jar | head -1)" "$out/$s.jar"
done

cat > "$out/compose.verify.yaml" <<Y
x-app: &app
  image: eclipse-temurin:21-jre
  command: ["java", "-jar", "/app.jar"]
  networks: [commerce]
services:
  postgres: { container_name: !reset null, ports: !reset [] }
  inventory-postgres: { container_name: !reset null, ports: !reset [] }
  payment-postgres: { container_name: !reset null, ports: !reset [] }
  kafka: { container_name: !reset null, ports: !reset [] }
  payment-service:
    <<: *app
    build: !reset null
    container_name: !reset null
    volumes: ["$out/payment.jar:/app.jar:ro"]
  inventory-service:
    <<: *app
    volumes: ["$out/inventory.jar:/app.jar:ro"]
    environment:
      INVENTORY_POSTGRES_HOST: inventory-postgres
      INVENTORY_POSTGRES_PORT: 5432
      INVENTORY_POSTGRES_PASSWORD: verify-only
      KAFKA_BOOTSTRAP_SERVERS: kafka:9092
    depends_on: { inventory-postgres: { condition: service_healthy }, kafka: { condition: service_healthy } }
  order-service:
    <<: *app
    volumes: ["$out/order.jar:/app.jar:ro"]
    ports: ["$port:8080"]
    environment:
      POSTGRES_HOST: postgres
      POSTGRES_PORT: 5432
      POSTGRES_DB: commerce
      POSTGRES_USER: commerce_user
      POSTGRES_PASSWORD: verify-only
      KAFKA_BOOTSTRAP_SERVERS: kafka:9092
    depends_on: { postgres: { condition: service_healthy }, kafka: { condition: service_healthy } }
networks:
  commerce:
    name: $name
Y
dc() { docker compose -p "$name" -f compose.yaml -f "$out/compose.verify.yaml" "$@"; }
finish() { dc logs --no-color order-service inventory-service payment-service > "$out/apps.log" 2>&1 || true; dc down -v >/dev/null 2>&1 || true; }
trap finish EXIT

sql() { dc exec -T "$1" psql -qtA -U "$2" -d "$3" -c "$4"; }
orders() { sql postgres commerce_user commerce "$1"; }
stock() { sql inventory-postgres inventory_user inventory "$1"; }
payments() { sql payment-postgres payment_user payment "$1"; }
fail() { echo "FAILED: $1" | tee -a "$report" >&2; exit 1; }
proof() { echo "- $1" | tee -a "$report"; }
post() { curl -fsS -X POST "$url$1" -H 'Content-Type: application/json' -d "${2:-}"; }
product=22222222-2222-2222-2222-222222222222

place_order() {
  local order
  order=$(post /api/orders '{"customerId":"11111111-1111-1111-1111-111111111111","currency":"USD"}' \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])')
  post "/api/orders/$order/items" "{\"productId\":\"$product\",\"quantity\":$1,\"unitPrice\":\"$2\"}" >/dev/null
  post "/api/orders/$order/submit" >/dev/null
  echo "$order"
}
state() { orders "select status || '/' || payment_status from orders where id='$1'"; }
wait_for() {
  for _ in $(seq 1 200); do
    if [ "$(state "$1")" = "$2" ]; then return 0; fi
    sleep 0.5
  done
  fail "order $1 is $(state "$1"), expected $2"
}
available() { stock "select available_quantity from inventory_items where product_id='$product'"; }
wait_for_stock() {
  for _ in $(seq 1 60); do
    if [ "$(available)" = "$1" ]; then return 0; fi
    sleep 0.5
  done
  fail "stock is $(available), expected $1"
}

echo "# Proof from the running services, $(date '+%Y-%m-%d %H:%M'), commit $(git rev-parse --short HEAD)" > "$report"
echo "Starting everything, order API on $url ..."
dc up -d --wait > "$out/start.log" 2>&1 || { tail -40 "$out/start.log" >&2; exit 1; }
for _ in $(seq 1 120); do
  if curl -fsS "$url/actuator/health" >/dev/null 2>&1 \
    && [ "$(stock "select count(*) from information_schema.tables where table_name='processed_events'" 2>/dev/null)" = 1 ]; then break; fi
  sleep 0.5
done
stock "insert into inventory_items (product_id, available_quantity, reserved_quantity, version, updated_at) values ('$product', 100, 0, 0, now())"

order=$(place_order 2 12.50); wait_for "$order" CONFIRMED/COMPLETED; wait_for_stock 98
proof "A normal order was confirmed and paid. Stock went from 100 to 98"

order=$(place_order 500 1.00); wait_for "$order" CANCELLED/NOT_STARTED; wait_for_stock 98
proof "An order for more than we have was cancelled. Stock stayed at 98"

order=$(place_order 10 100.00); wait_for "$order" CANCELLED/FAILED; wait_for_stock 98
proof "A declined payment cancelled the order and gave the stock back (98 again)"

dc kill -s SIGKILL payment-service >/dev/null 2>&1
order=$(place_order 1 20.00); wait_for "$order" CONFIRMED/PENDING
sleep 5
[ "$(state "$order")" = CONFIRMED/PENDING ] || fail "order changed while payment-service was down"
proof "payment-service was killed, then an order arrived. The order was accepted and waited, unpaid"
dc up -d payment-service >/dev/null 2>&1
wait_for "$order" CONFIRMED/COMPLETED
[ "$(payments "select count(*) from payments where order_id='$order'")" = 1 ] || fail "expected exactly one payment"
proof "payment-service came back and charged that order exactly once. Nothing was lost"
echo "All real-app checks passed. Proof: target/verify/report.md"
