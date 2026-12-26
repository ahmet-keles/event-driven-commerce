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
kafka_address="127.0.0.1:$((10000 + id % 10000))"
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
  kafka:
    container_name: !reset null
    ports: !override ["$kafka_address:29092"]
    environment:
      KAFKA_ADVERTISED_LISTENERS: PLAINTEXT://kafka:9092,EXTERNAL://$kafka_address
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
up=""
finish() {
  if [ -n "$up" ]; then pkill -P "$up" || true; wait "$up" || true; fi
  dc logs --no-color > "$out/apps.log" 2>&1 || true
  dc down -v >/dev/null 2>&1 || true
}
trap finish EXIT

sql() { dc exec -T "$1" psql -qtA -U "$2" -d "$3" -c "$4"; }
orders() { sql postgres commerce_user commerce "$1"; }
stock() { sql inventory-postgres inventory_user inventory "$1"; }
payments() { sql payment-postgres payment_user payment "$1"; }
fail() { echo "FAILED: $1" | tee -a "$report" >&2; exit 1; }
proof() { echo "- $1" | tee -a "$report"; }
post() { curl -fsS -X POST "$url$1" -H 'Content-Type: application/json' -d "${2:-}"; }
startup_limit=300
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
limit() { perl -e 'alarm shift; exec @ARGV' "$@"; }
is_ready() {
  if [ "$1" = order-service ]; then
    curl -fsS --max-time 5 "$url/actuator/health" >/dev/null 2>&1
  else
    limit 5 docker logs "$name-$1-1" 2>&1 | grep 'partitions assigned: \[order.events-' >/dev/null
  fi
}
check_services() {
  local service container problem
  local format='{{.State.Status}}/{{.RestartCount}}/{{if .State.Health}}{{.State.Health.Status}}{{end}}'
  not_ready=""; crashed=no
  for service in kafka postgres inventory-postgres payment-postgres order-service inventory-service payment-service; do
    container=$(limit 5 docker inspect -f "$format" "$name-$service-1" 2>/dev/null) || container=missing
    case "$container" in
      running/0/healthy) continue ;;
      running/0/) if is_ready "$service"; then continue; fi; problem="still starting" ;;
      running/0/*) problem=${container##*/} ;;
      created/*) problem="waiting for the others" ;;
      missing) problem="not running" ;;
      *) problem=crashed; crashed=yes ;;
    esac
    not_ready="$not_ready, $service ($problem)"
  done
  not_ready=${not_ready#, }
}
start_services() {
  local start=$SECONDS reason=""
  { dc up -d || echo "docker compose up failed"; } > "$out/start.log" 2>&1 &
  up=$!
  while true; do
    if grep -q "^docker compose up failed" "$out/start.log"; then reason="Docker could not start everything"; fi
    check_services
    if [ -z "$not_ready" ]; then break; fi
    if [ "$crashed" = yes ]; then reason="a service crashed while starting"; fi
    if [ $((SECONDS - start)) -ge "$startup_limit" ]; then reason="time ran out after $startup_limit seconds"; fi
    if [ -n "$reason" ]; then
      tail -5 "$out/start.log" >&2
      fail "$reason. Not ready: $not_ready. Logs: target/verify/start.log and apps.log"
    fi
    sleep 1
  done
  wait "$up"; up=""
  echo "All services were ready after $((SECONDS - start)) seconds"
}
dead_letters() { KAFKA_BOOTSTRAP_SERVERS="$kafka_address" uv run python scripts/dead_letters.py "$@"; }
wait_for_dead_letter() {
  for _ in $(seq 1 60); do
    dead_letters list > "$out/dead-letters.txt"
    if grep -q "$1" "$out/dead-letters.txt"; then return 0; fi
    sleep 0.5
  done
  fail "order $1 is not in the dead-letter list"
}

echo "# Proof from the running services, $(date '+%Y-%m-%d %H:%M'), commit $(git rev-parse --short HEAD)" > "$report"
echo "Starting everything, order API on $url ..."
start_services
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

payments "alter table payments rename to payments_broken" >/dev/null
order=$(place_order 1 30.00); wait_for "$order" CONFIRMED/PENDING
wait_for_dead_letter "$order"
payments "alter table payments_broken rename to payments" >/dev/null
[ "$(state "$order")" = CONFIRMED/PENDING ] || fail "order changed while its message was a dead letter"
dead_letter=$(grep -B 2 "$order" "$out/dead-letters.txt" | grep -m 1 '\.DLT/')
proof "The payments table was missing for a moment. The order's message failed every retry and the tool listed it as $dead_letter"
dead_letters send "$dead_letter"
wait_for "$order" CONFIRMED/COMPLETED; wait_for_stock 96
[ "$(payments "select count(*) from payments where order_id='$order'")" = 1 ] || fail "expected exactly one payment"
dead_letters list > "$out/dead-letters-after.txt"
if grep -q "$order" "$out/dead-letters-after.txt"; then fail "$dead_letter is still in the list after it was sent"; fi
proof "The table came back and the tool sent the message back. The order was paid exactly once and left the list"
echo "All real-app checks passed. Proof: target/verify/report.md"
