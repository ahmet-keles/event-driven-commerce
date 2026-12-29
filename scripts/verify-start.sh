#!/usr/bin/env bash
# Checks that a fresh clone starts with one command: copies the project without .env and jars,
# checks the Compose configuration, starts everything under its own name, loads data/catalog.csv
# and a file of its own with Docker, and orders a product. Docker picks the test port on 127.0.0.1.
# Writes the proof to target/verify-start/report.md.
set -euo pipefail
cd "$(dirname "$0")/.."
docker_app=/Applications/Docker.app/Contents/Resources/bin
if [ -d "$docker_app" ]; then export PATH="$docker_app:$PATH"; fi
unset KAFKA_BOOTSTRAP_SERVERS ORDER_SERVICE_PORT STOREFRONT_PORT ADMIN_PORT
for variable in $(compgen -e | grep -E '^(((INVENTORY_|PAYMENT_)?POSTGRES|COMPOSE)_|PG)' || true); do unset "$variable"; done
id=$(pwd | cksum | cut -d' ' -f1)
name="start-$id"
start_limit=1200; load_limit=300; wait_limit=120
out="$PWD/target/verify-start"; mkdir -p "$out"; report="$out/report.md"
apps="order-service inventory-service payment-service"
everything="postgres inventory-postgres payment-postgres kafka $apps storefront admin"
quantity=2; payment_limit=1000.00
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
containers() { limit 20 docker ps -aq --no-trunc --filter "label=com.docker.compose.project=$name"; }
clean() {
  local left
  dc 180 --profile '*' down -v --rmi local --remove-orphans --timeout 5 > "$out/cleanup.log" 2>&1 || return 1
  left=$(containers && limit 20 docker image ls -q --filter "reference=$name-*") || return 1
  if [ -n "$left" ]; then echo "Still there: $left" >> "$out/cleanup.log"; return 1; fi
}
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
  problem=$(python3 - "$out/plain.json" "$out/custom.json" "$out/alone.json" "$out/loader.json" "$out/custom.env" <<'P'
import json, sys
plain, custom, alone, every = (json.load(open(path))["services"] for path in sys.argv[1:5])
wanted = dict(line.split("=", 1) for line in open(sys.argv[5]).read().split())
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

nine = {*databases, "kafka", "storefront", "admin", *(app for _, app in databases.values())}
if set(plain) != nine:
    problem(f"plain 'docker compose config' lists {sorted(plain)}, expected {sorted(nine)}")
infrastructure = [*databases, "kafka"]
for when, services, names in (
    ("without .env", plain, [*infrastructure, "order-service", "storefront", "admin"]),
    ("with .env", custom, [*infrastructure, "order-service", "storefront", "admin"]),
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
expect("storefront", "the published port", published("storefront"), [wanted["STOREFRONT_PORT"]])
expect("admin", "the published port", published("admin"), [wanted["ADMIN_PORT"]])
loader = every.get("load-products") or problem("there is no service load-products to load the products with")
if loader.get("depends_on"):
    problem("load-products has depends_on, so loading could start other containers")
for database, prefix in ("postgres", ""), ("inventory-postgres", "INVENTORY_"):
    for reader in "load-products", "admin":
        actual = every[reader].get("environment") or {}
        for key in "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD":
            expect(reader, prefix + key, actual.get(prefix + key), wanted[prefix + key])
        for key, value in ("POSTGRES_HOST", database), ("POSTGRES_PORT", "5432"):
            if actual.get(prefix + key) != value:
                problem(f"{reader} has {prefix + key}={actual.get(prefix + key)}, expected {value} inside Docker")
P
) || fail "the Compose configuration could not be checked"
  if [ -n "$problem" ]; then fail "$problem"; fi
}
check_names() {
  local problem
  problem=$(python3 - "$out/started.json" "$name" <<'P'
import json, sys
config, name = json.load(open(sys.argv[1])), sys.argv[2]
wanted = {"order-service": [8080], "storefront": [80], "admin": [8000]}
if "load-products" not in config["services"]:
    print("load-products was not checked. ", end="")
for service, settings in config["services"].items():
    if "container_name" in settings:
        print(f"{service} has the fixed name {settings['container_name']}. ", end="")
    if "build" in settings and "image" in settings:
        print(f"{service} builds the fixed image {settings['image']}. ", end="")
    ports = settings.get("ports") or []
    for port in ports:
        if port.get("published") not in (None, "", "0"):
            print(f"{service} publishes the fixed port {port['published']}. ", end="")
        if port.get("host_ip") != "127.0.0.1":
            print(f"{service} port {port['target']} is not limited to 127.0.0.1. ", end="")
    targets = [port["target"] for port in ports]
    if targets != wanted.get(service, []):
        print(f"{service} publishes {targets}, expected {wanted.get(service, [])}. ", end="")
for kind in "networks", "volumes":
    for item in config.get(kind, {}).values():
        if not item["name"].startswith(name):
            print(f"{kind} has the shared name {item['name']}. ", end="")
P
) || fail "the names could not be checked"
  if [ -n "$problem" ]; then fail "not started, it could touch another stack: $problem"; fi
}
read_port() {
  address=$(dc 20 port "$1" "$2") || address="no port"
  case "$address" in
    127.0.0.1:[1-9]*) ;;
    *) fail "$1 listens on $address, expected 127.0.0.1 and a port picked by Docker" ;;
  esac
}
choose_product() {
  python3 - data/catalog.csv "$quantity" "$payment_limit" <<'P'
import csv, sys
from decimal import Decimal
path, quantity, limit = sys.argv[1], int(sys.argv[2]), Decimal(sys.argv[3])
try:
    with open(path, encoding="utf-8-sig", newline="") as file:
        rows = [[cell.strip() for cell in row] for row in csv.reader(file)]
    header, *rows = [row for row in rows if any(row)]
    products = [dict(zip(header, row)) for row in rows]
    names = [product["name"] for product in products]
    for product in products:
        name, total = product["name"], quantity * Decimal(product["price"])
        unique = names.count(name) == 1 and name.isprintable()
        if unique and int(product["stock"]) >= quantity and 0 < total < limit:
            print(name, product["price"], product["currency"], product["stock"], f"{total:.2f}", len(products), sep="\n")
            sys.exit()
except (OSError, ValueError, KeyError, ArithmeticError) as error:
    sys.exit(f"{path} cannot be read: {error!r}")
sys.exit(f"{path} has no suitable product. It needs one with a name used once, "
         f"a stock of at least {quantity}, and a price above 0 that keeps {quantity} of them below {limit}")
P
}
load_products() {
  local log="$out/$1.log" code=0; shift
  dc "$load_limit" run --rm load-products "$@" > "$log" 2>&1 < /dev/null || code=$?
  if [ "$code" != 0 ]; then tail -20 "$log" >&2; fi
  if [ "$code" = 124 ]; then fail "'docker compose run --rm load-products $*' did not finish in $load_limit seconds"; fi
  return "$code"
}
refuse_file() {
  local log=$1 path=$2 reason=$3 before after code=0
  before=$(shop_contents) || fail "the products and stock could not be read before loading $path"
  load_products "$log" "$path" || code=$?
  if [ "$code" = 0 ]; then fail "'docker compose run --rm load-products $path' ended without an error. Log: target/verify-start/$log.log"; fi
  grep -q "Cannot load .*$path: $reason" "$out/$log.log" \
    || fail "the loader did not give the reason for refusing $path, expected '$reason'. Log: target/verify-start/$log.log"
  after=$(shop_contents) || fail "the products and stock could not be read after loading $path"
  [ "$after" = "$before" ] || fail "$path was refused, but the products or the stock changed"
}
find_product() {
  curl -fsS --max-time 30 "$url/api/products" > "$out/products.json" || return 1
  python3 - "$out/products.json" "$@" <<'P'
import json, sys
from decimal import Decimal
path, name, price, currency, listed = sys.argv[1:]
with open(path, encoding="utf-8") as file:
    products = json.load(file, parse_float=Decimal)
if len(products) != int(listed):
    sys.exit(f"the API lists {len(products)} products, expected {listed}")
found = [product for product in products if product["name"] == name]
if len(found) != 1:
    sys.exit(f"the API lists '{name}' {len(found)} times, expected once")
actual = found[0]
if (actual["price"], actual["currency"]) != (Decimal(price), currency):
    sys.exit(f"the API sells '{name}' for {actual['price']} {actual['currency']}, the file says {price} {currency}")
print(actual["id"])
P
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
snapshot() {
  local ids
  ids=$(containers) || return 1
  limit 20 docker inspect -f '{{.Name}} {{.Id}} {{.State.StartedAt}}' $ids | sort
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
total() { sql postgres "select total_amount || ' ' || currency from orders where id='$1'"; }
available() { sql inventory-postgres "select available_quantity from inventory_items where product_id='$1'"; }
shop_contents() {
  sql postgres "select * from products order by id" && sql inventory-postgres "select * from inventory_items order by product_id"
}
health() { curl -fsS --max-time 5 "$url/actuator/health" | python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])'; }
post() { curl -fsS --max-time 30 -X POST "$url$1" -H 'Content-Type: application/json' -d "${2:-}"; }
place_order() {
  local order
  order=$(post /api/orders "{\"customerId\":\"11111111-1111-1111-1111-111111111111\",\"currency\":\"$currency\"}" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["id"])') \
    && post "/api/orders/$order/items" "{\"productId\":\"$product\",\"quantity\":$1}" >/dev/null \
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
STOREFRONT_PORT=30005
ADMIN_PORT=30006
E
cp .env "$out/custom.env"
config custom.json "with .env" config --format json
config loader.json "with .env" --profile '*' config --format json
rm .env
check_config
proof "Without .env, plain 'docker compose config' lists all nine services"
proof "The database ports, Kafka's port, the order API port and the ports of the shop page and the admin page are limited to 127.0.0.1, with compose.yaml alone too"
proof "Names, users, passwords and ports from .env replace the defaults in the databases and the services"
proof "load-products is not one of the nine. It and the admin page get names, users and passwords from .env, but always reach the databases inside Docker"
config base.txt "without .env" -f compose.yaml config --services
base=$(sort "$out/base.txt" | tr '\n' ' ')
[ "$base" = "inventory-postgres kafka payment-postgres payment-service postgres " ] \
  || fail "compose.yaml alone starts: $base- expected only the databases, kafka and payment-service"
proof "compose.yaml alone still has only the databases, Kafka and payment-service"

chosen=$(choose_product 2>&1) || fail "$chosen"
{
  read -r product_name; read -r price; read -r currency; read -r stock; read -r expected_total; read -r listed
} <<< "$chosen"
left=$((stock - quantity))

{
  echo "services:"
  for service in postgres inventory-postgres payment-postgres kafka; do
    echo "  $service: { container_name: !reset null, ports: !reset [] }"
  done
  for service in inventory-service payment-service; do echo "  $service: { container_name: !reset null }"; done
  echo "  order-service: { container_name: !reset null, ports: !override ['127.0.0.1::8080'] }"
  echo "  storefront: { container_name: !reset null, ports: !override ['127.0.0.1::80'] }"
  echo "  admin: { container_name: !reset null, ports: !override ['127.0.0.1::8000'] }"
  echo "networks: { commerce: { name: $name } }"
} > "$out/names.yaml"
dc 60 --profile '*' config --format json > "$out/started.json" || fail "the configuration with test names does not work"
check_names

echo "Building and starting everything ..."
started=yes
clean || fail "leftovers of an earlier run could not be removed, see target/verify-start/cleanup.log"
begin=$SECONDS; code=0
dc "$start_limit" up -d --wait > "$out/start.log" 2>&1 || code=$?
if [ "$code" != 0 ]; then
  tail -20 "$out/start.log" >&2
  if [ "$code" = 124 ]; then fail "'docker compose up -d --wait' did not finish in $start_limit seconds"; fi
  fail "'docker compose up -d --wait' ended with exit code $code. Logs: target/verify-start/start.log and apps.log"
fi
start_time=$((SECONDS - begin))
before_loads=$(snapshot) || fail "the containers could not be listed after the start"
running=$(cut -d' ' -f1 <<< "$before_loads")
expected=$(for service in $everything; do echo "/$name-$service-1"; done | sort)
[ "$running" = "$expected" ] || fail "'docker compose up -d --wait' made these containers, expected only the nine: $(tr '\n' ' ' <<< "$running")"

load_products load || fail "'docker compose run --rm load-products' failed. Log: target/verify-start/load.log"
grep -qF "Loaded $listed products. Added stock for $listed that had none." "$out/load.log" \
  || fail "the first load did not add stock for all $listed products, so the shop was not empty after the start. Log: target/verify-start/load.log"
check_running
proof "'docker compose up -d --wait' built and started exactly the nine containers in $start_time seconds, and loaded nothing"
read_port order-service 8080; url="http://$address"
wait_for "order API health" UP health
proof "The order API answers UP on $address"
product=$(find_product "$product_name" "$price" "$currency" "$listed" 2>&1) || fail "$product"
wait_for "stock of '$product_name' after the load" "$stock" available "$product"
proof "'docker compose run --rm load-products' loaded data/catalog.csv. The API lists $listed products, as many as the file"
proof "'$product_name' has the price ($price $currency) and the stock ($stock) from the file"

own_name="Hand made test bowl"; own_price=7.35; own_currency=EUR; own_stock=17
printf '%s\n' code,name,price,currency,stock "OWN-TEST-1,$own_name,$own_price,$own_currency,$own_stock" > data/my-products.csv
chmod 600 data/my-products.csv
load_products own data/my-products.csv \
  || fail "'docker compose run --rm load-products data/my-products.csv' failed. Log: target/verify-start/own.log"
own_product=$(find_product "$own_name" "$own_price" "$own_currency" "$((listed + 1))" 2>&1) || fail "$own_product"
wait_for "stock of '$own_name' after the load" "$own_stock" available "$own_product"
proof "'docker compose run --rm load-products data/my-products.csv' loaded a file that only its owner can read. '$own_name' has its price ($own_price $own_currency) and stock ($own_stock)"

printf '%s\n' code,name,price,currency,stock 'BAD-TEST-1,Good row,1.00,USD,5' 'BAD-TEST-2,Bad row,-1.00,USD,5' > data/bad-products.csv
refuse_file bad data/bad-products.csv "row 3: .*negative"
proof "A file with a negative price was refused with its row and reason. Products and stock did not change"
refuse_file missing data/no-such-file.csv "No such file"
proof "A missing file was refused with the reason. Products and stock did not change"
after_loads=$(snapshot) || fail "the containers could not be listed after the loads"
if [ "$after_loads" != "$before_loads" ]; then
  diff <(echo "$before_loads") <(echo "$after_loads") >&2 || true
  fail "loading products started, replaced or left behind a container"
fi
proof "Loading left the nine containers alone: same IDs, same start times, and no loader container stayed behind"

order=$(place_order "$quantity") || fail "the order API did not accept the normal order"
wait_for "the normal order" CONFIRMED/COMPLETED state "$order"
wait_for "the total of the normal order" "$expected_total $currency" total "$order"
wait_for "stock after the normal order" "$left" available "$product"
proof "An order for $quantity of '$product_name' was confirmed and paid. Its total is $expected_total $currency, $quantity times the price from the file. Stock went from $stock to $left"
order=$(place_order $((left + 1))) || fail "the order API did not accept the order for too many"
wait_for "the order for more than the stock" CANCELLED/NOT_STARTED state "$order"
wait_for "stock after the cancelled order" "$left" available "$product"
proof "An order for $((left + 1)) of '$product_name', one more than we have, was cancelled. Stock stayed at $left"
check_running
proof "All nine containers were still running at the end, with no restarts"
echo "All start checks passed. Proof: target/verify-start/report.md"
