#!/usr/bin/env bash
# Checks that a fresh clone starts with one command: copies the project without .env and jars,
# checks the Compose configuration, starts everything under its own name and places real orders.
# Writes the proof to target/verify-start/report.md. Each project copy gets its own port.
set -euo pipefail
cd "$(dirname "$0")/.."
docker_app=/Applications/Docker.app/Contents/Resources/bin
if [ -d "$docker_app" ]; then export PATH="$docker_app:$PATH"; fi
unset KAFKA_BOOTSTRAP_SERVERS ORDER_SERVICE_PORT
for variable in $(compgen -e | grep -E '^((INVENTORY_|PAYMENT_)?POSTGRES|COMPOSE)_' || true); do unset "$variable"; done
id=$(pwd | cksum | cut -d' ' -f1)
port=$((30000 + id % 2768)); url="http://127.0.0.1:$port"; name="start-$id"
start_limit=1200; wait_limit=120
out="$PWD/target/verify-start"; mkdir -p "$out"; report="$out/report.md"
apps="order-service inventory-service payment-service"
everything="postgres inventory-postgres payment-postgres kafka $apps"
product=22222222-2222-2222-2222-222222222222
copy=$(mktemp -d); started=""

fail() { echo "FAILED: $1" | tee -a "$report" >&2; exit 1; }
proof() { echo "- $1" | tee -a "$report"; }
limit() {
  python3 -c '
import os, signal, subprocess, sys
process = subprocess.Popen(sys.argv[2:], start_new_session=True)
try:
    code = process.wait(int(sys.argv[1]))
except (KeyboardInterrupt, subprocess.TimeoutExpired) as stopped:
    os.killpg(process.pid, signal.SIGKILL)
    code = 130 if isinstance(stopped, KeyboardInterrupt) else 124
sys.exit(code)' "$@"
}
dc() {
  limit "$1" docker compose -p "$name" -f compose.yaml -f compose.override.yaml -f "$out/names.yaml" "${@:2}"
}
clean() { dc 180 down -v --rmi local --timeout 5 > "$out/cleanup.log" 2>&1; }
finish() {
  local code=$?
  if [ -n "$started" ]; then
    dc 60 logs --no-color > "$out/apps.log" 2>&1 || true
    if ! clean; then echo "Cleanup of $name failed, see target/verify-start/cleanup.log" >&2; code=1; fi
  fi
  rm -rf "$copy"
  exit "$code"
}
trap finish EXIT

config() {
  local file=$1 when=$2; shift 2
  if ! limit 60 docker compose "$@" > "$out/$file" 2> "$out/config.log"; then
    tail -3 "$out/config.log" >&2
    fail "'docker compose $*' does not work $when"
  fi
}
check_config() {
  local problem
  problem=$(python3 - "$out/plain.json" "$out/custom.json" "$out/alone.json" "$out/custom.env" <<'P'
import json, sys
plain, custom, alone = (json.load(open(path))["services"] for path in sys.argv[1:4])
wanted = dict(line.split("=", 1) for line in open(sys.argv[4]).read().split())
databases = {
    "postgres": ("", "order-service"),
    "inventory-postgres": ("INVENTORY_", "inventory-service"),
    "payment-postgres": ("PAYMENT_", "payment-service"),
}

def problem(text):
    print(text)
    sys.exit()

def expect(service, what, actual, value):
    if actual != value:
        problem(f"{service} ignores .env: {what} is {actual}, expected {value}")

seven = {*databases, "kafka", *(app for _, app in databases.values())}
if set(plain) != seven:
    problem(f"plain 'docker compose config' lists {sorted(plain)}, expected {sorted(seven)}")
infrastructure = [*databases, "kafka"]
for when, services, names in (
    ("without .env", plain, [*infrastructure, "order-service"]),
    ("with .env", custom, [*infrastructure, "order-service"]),
    ("with compose.yaml alone", alone, infrastructure),
):
    for service in names:
        ports = services.get(service, {}).get("ports") or problem(f"{service} publishes no port {when}")
        for port in ports:
            if port.get("host_ip") != "127.0.0.1":
                problem(f"{service} port {port.get('published')} is not limited to 127.0.0.1 {when}")
published = lambda service: [port.get("published") for port in custom[service]["ports"]]
for database, (prefix, app) in databases.items():
    for key in "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD":
        value = wanted[prefix + key]
        expect(database, key, custom[database]["environment"].get(key), value)
        expect(app, prefix + key, custom[app]["environment"].get(prefix + key), value)
    expect(database, "the published port", published(database), [wanted[prefix + "POSTGRES_PORT"]])
    for key in prefix + "POSTGRES_HOST", prefix + "POSTGRES_PORT", "KAFKA_BOOTSTRAP_SERVERS":
        before, after = (s[app]["environment"].get(key) for s in (plain, custom))
        if before != after:
            problem(f"{app} takes {key}={after} from .env, but that address only works outside Docker")
expect("order-service", "the published port", published("order-service"), [wanted["ORDER_SERVICE_PORT"]])
P
) || fail "the Compose configuration could not be checked"
  if [ -n "$problem" ]; then fail "$problem"; fi
}
check_names() {
  local problem
  problem=$(python3 - "$out/started.json" "$name" "$port" <<'P'
import json, sys
config, name, port = json.load(open(sys.argv[1])), sys.argv[2], sys.argv[3]
for service, settings in config["services"].items():
    if "container_name" in settings:
        print(f"{service} has the fixed name {settings['container_name']}. ", end="")
    for published in settings.get("ports") or []:
        if published.get("published") != port:
            print(f"{service} publishes port {published.get('published')}. ", end="")
for kind in "networks", "volumes":
    for item in config.get(kind, {}).values():
        if not item["name"].startswith(name):
            print(f"{kind} has the shared name {item['name']}. ", end="")
P
) || fail "the names could not be checked"
  if [ -n "$problem" ]; then fail "not started, it could touch another stack: $problem"; fi
}
check_running() {
  local service state
  for service in $everything; do
    state=$(limit 20 docker inspect -f '{{.State.Status}}, {{.RestartCount}} restarts' "$name-$service-1" 2>/dev/null) || state=missing
    if [ "$state" != "running, 0 restarts" ]; then
      fail "$service is $state, expected running, 0 restarts. Logs: target/verify-start/apps.log"
    fi
  done
}
wait_for() {
  local what=$1 expected=$2 end=$((SECONDS + wait_limit)) actual; shift 2
  while true; do
    actual=$("$@" 2>/dev/null) || actual="not available"
    if [ "$actual" = "$expected" ]; then return 0; fi
    if [ "$SECONDS" -ge "$end" ]; then break; fi
    sleep 1
  done
  check_running
  fail "$what is '$actual' after $wait_limit seconds, expected '$expected'. Logs: target/verify-start/apps.log"
}
sql() { dc 20 exec -T "$1" sh -c 'psql -qtA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' sh "$2"; }
state() { sql postgres "select status || '/' || payment_status from orders where id='$1'"; }
available() { sql inventory-postgres "select available_quantity from inventory_items where product_id='$product'"; }
stock_table() { sql inventory-postgres "select count(*) from inventory_items"; }
health() { curl -fsS --max-time 5 "$url/actuator/health" | python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])'; }
post() { curl -fsS --max-time 30 -X POST "$url$1" -H 'Content-Type: application/json' -d "${2:-}"; }
place_order() {
  local order
  order=$(post /api/orders '{"customerId":"11111111-1111-1111-1111-111111111111","currency":"USD"}' \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])') \
    && post "/api/orders/$order/items" "{\"productId\":\"$product\",\"quantity\":$1,\"unitPrice\":\"$2\"}" >/dev/null \
    && post "/api/orders/$order/submit" >/dev/null \
    && echo "$order"
}

echo "# Proof that a fresh clone starts, $(date '+%Y-%m-%d %H:%M'), commit $(git rev-parse --short HEAD)" > "$report"
git ls-files -coz --exclude-standard | tar --null -T - -cf - | tar -xf - -C "$copy"
cd "$copy"
[ ! -e .env ] || fail "the copy has a .env file, so it is not like a fresh clone"
[ -f compose.override.yaml ] || fail "compose.override.yaml is missing, so 'docker compose up' cannot start order-service and inventory-service"

echo "Checking the Compose configuration ..."
config plain.json "without .env" config --format json
config alone.json "without .env" -f compose.yaml config --format json
cat > .env <<E
POSTGRES_DB=env_orders
POSTGRES_USER=env_orders_user
POSTGRES_PASSWORD=env_orders_password
POSTGRES_HOST=127.0.0.1
POSTGRES_PORT=30001
INVENTORY_POSTGRES_DB=env_stock
INVENTORY_POSTGRES_USER=env_stock_user
INVENTORY_POSTGRES_PASSWORD=env_stock_password
INVENTORY_POSTGRES_HOST=127.0.0.1
INVENTORY_POSTGRES_PORT=30002
PAYMENT_POSTGRES_DB=env_payments
PAYMENT_POSTGRES_USER=env_payments_user
PAYMENT_POSTGRES_PASSWORD=env_payments_password
PAYMENT_POSTGRES_HOST=127.0.0.1
PAYMENT_POSTGRES_PORT=30003
KAFKA_BOOTSTRAP_SERVERS=localhost:29092
ORDER_SERVICE_PORT=30004
E
cp .env "$out/custom.env"
config custom.json "with .env" config --format json
rm .env
check_config
proof "Without .env, plain 'docker compose config' lists all seven services"
proof "The database ports, Kafka's port and the order API port are limited to 127.0.0.1, with compose.yaml alone too"
proof "Names, users, passwords and ports from .env replace the defaults in the databases and the services"
config base.txt "without .env" -f compose.yaml config --services
base=$(sort "$out/base.txt" | tr '\n' ' ')
[ "$base" = "inventory-postgres kafka payment-postgres payment-service postgres " ] \
  || fail "compose.yaml alone starts: $base- expected only the databases, kafka and payment-service"
proof "compose.yaml alone still has only the databases, Kafka and payment-service"

{
  echo "services:"
  for service in postgres inventory-postgres payment-postgres kafka; do
    echo "  $service: { container_name: !reset null, ports: !reset [] }"
  done
  for service in $apps; do echo "  $service: { container_name: !reset null }"; done
  echo "networks: { commerce: { name: $name } }"
} > "$out/names.yaml"
export ORDER_SERVICE_PORT=$port
dc 60 config --format json > "$out/started.json" || fail "the configuration with test names does not work"
check_names

echo "Building and starting everything, order API on $url ..."
started=yes
clean || fail "leftovers of an earlier run could not be removed, see target/verify-start/cleanup.log"
begin=$SECONDS; code=0
dc "$start_limit" up -d --wait > "$out/start.log" 2>&1 || code=$?
if [ "$code" != 0 ]; then
  tail -20 "$out/start.log" >&2
  if [ "$code" = 124 ]; then fail "'docker compose up -d --wait' did not finish in $start_limit seconds"; fi
  fail "'docker compose up -d --wait' ended with exit code $code. Logs: target/verify-start/start.log and apps.log"
fi
check_running
proof "'docker compose up -d --wait' built and started all seven containers in $((SECONDS - begin)) seconds"
address=$(dc 20 port order-service 8080)
[ "$address" = "127.0.0.1:$port" ] || fail "the order API listens on $address, expected 127.0.0.1:$port"
wait_for "order API health" UP health
proof "The order API answers UP on $address"

wait_for "number of products in stock" 0 stock_table
sql inventory-postgres "insert into inventory_items (product_id, available_quantity, reserved_quantity, version, updated_at) values ('$product', 100, 0, 0, now())" \
  || fail "stock could not be added"
order=$(place_order 2 12.50) || fail "the order API did not accept the normal order"
wait_for "the normal order" CONFIRMED/COMPLETED state "$order"
wait_for "stock after the normal order" 98 available
proof "A normal order was confirmed and paid. Stock went from 100 to 98"
order=$(place_order 500 1.00) || fail "the order API did not accept the order for too many"
wait_for "the order for more than the stock" CANCELLED/NOT_STARTED state "$order"
wait_for "stock after the cancelled order" 98 available
proof "An order for more than we have was cancelled. Stock stayed at 98"
check_running
proof "All seven containers were still running at the end, with no restarts"
echo "All start checks passed. Proof: target/verify-start/report.md"
