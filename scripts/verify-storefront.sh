#!/usr/bin/env bash
# Checks the storefront in a real browser on a fresh copy of the project, without .env: the empty
# shop, loading the products, ordering, a second start and a replaced order-service. Everything runs
# under its own name, and Docker picks the port on 127.0.0.1. Needs Docker, uv and Google Chrome.
# Writes the proof to target/verify-storefront/report.md.
set -euo pipefail
cd "$(dirname "$0")/.."
docker_app=/Applications/Docker.app/Contents/Resources/bin
if [ -d "$docker_app" ]; then export PATH="$docker_app:$PATH"; fi
unset KAFKA_BOOTSTRAP_SERVERS ORDER_SERVICE_PORT STOREFRONT_PORT STOREFRONT_URL UV_PROJECT UV_PROJECT_ENVIRONMENT
for variable in $(compgen -e | grep -E '^(((INVENTORY_|PAYMENT_)?POSTGRES|COMPOSE)_|PG)' || true); do unset "$variable"; done
id=$(pwd | cksum | cut -d' ' -f1)
name="storefront-$id"
start_limit=1200; load_limit=300; test_limit=600; wait_limit=120
out="$PWD/target/verify-storefront"; mkdir -p "$out"; report="$out/report.md"
everything="postgres inventory-postgres payment-postgres kafka order-service inventory-service payment-service storefront"
copy=$(mktemp -d); started=""; faked=""

fail() { echo "FAILED: $1" | tee -a "$report" >&2; exit 1; }
proof() { echo "- $1" | tee -a "$report"; }
limit() {
  python3 -c '
import os, signal, subprocess, sys
def stop(*_):
    raise KeyboardInterrupt
signal.signal(signal.SIGTERM, stop)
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
clean() {
  dc 180 --profile '*' down -v --rmi local --remove-orphans --timeout 5 > "$out/cleanup.log" 2>&1
}
finish() {
  local code=$?
  if [ -n "$faked" ]; then
    pkill -TERM -P "$faked" 2>/dev/null || true
    wait "$faked" 2>/dev/null || true
  fi
  if [ -n "$started" ]; then
    dc 60 logs --no-color > "$out/apps.log" 2>&1 || true
    if ! clean; then echo "Cleanup of $name failed, see target/verify-storefront/cleanup.log" >&2; code=1; fi
  fi
  rm -rf "$copy"
  exit "$code"
}
trap finish EXIT

find_chrome() {
  if [ "$(uname)" = Darwin ]; then
    [ -x "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" ]
  else
    [ -x /opt/google/chrome/chrome ]
  fi
}
check_config() {
  python3 - "$out/plain.json" "$out/names.yaml" "$name" "$everything" <<'P'
import json, sys
path, names, project, everything = sys.argv[1:]
services = json.load(open(path))["services"]
missing = [service for service in ["storefront", "load-products", *everything.split()[:-1]] if service not in services]
if missing:
    sys.exit(f"the Compose configuration has no service {' and no service '.join(missing)}")
for service, settings in services.items():
    for port in settings.get("ports") or []:
        if port.get("host_ip") != "127.0.0.1":
            sys.exit(f"{service} port {port.get('published')} is not limited to 127.0.0.1")
ports = services["storefront"].get("ports") or []
published = [port.get("published") for port in ports]
if published != ["3000"]:
    sys.exit(f"storefront publishes {published}, expected only port 3000")
with open(names, "w") as file:
    print("services:", file=file)
    for service, settings in services.items():
        changes = []
        if "container_name" in settings:
            changes.append("container_name: !reset null")
        if service == "storefront":
            changes.append(f"ports: !override ['127.0.0.1::{ports[0]['target']}']")
        elif settings.get("ports"):
            changes.append("ports: !reset []")
        if changes:
            print(f"  {service}: {{ {', '.join(changes)} }}", file=file)
    print(f"networks: {{ commerce: {{ name: {project} }} }}", file=file)
print(ports[0]["target"])
P
}
check_names() {
  python3 - "$out/started.json" "$name" <<'P'
import json, sys
config, name = json.load(open(sys.argv[1])), sys.argv[2]
for service, settings in config["services"].items():
    if "container_name" in settings:
        sys.exit(f"{service} has the fixed name {settings['container_name']}")
    if "build" in settings and "image" in settings:
        sys.exit(f"{service} builds the fixed image {settings['image']}")
    for port in settings.get("ports") or []:
        if service != "storefront" or port.get("published") not in (None, "", "0"):
            sys.exit(f"{service} publishes the fixed port {port.get('published')}")
        if port.get("host_ip") != "127.0.0.1":
            sys.exit(f"{service} port {port['target']} is not limited to 127.0.0.1")
for kind in "networks", "volumes":
    for item in config.get(kind, {}).values():
        if not item["name"].startswith(name):
            sys.exit(f"{kind} has the shared name {item['name']}")
P
}
start() {
  local log=$1 code=0; shift
  dc "$start_limit" up -d --wait "$@" > "$out/$log.log" 2>&1 || code=$?
  if [ "$code" != 0 ]; then
    tail -20 "$out/$log.log" >&2
    if [ "$code" = 124 ]; then fail "'docker compose up -d --wait${*:+ $*}' did not finish in $start_limit seconds"; fi
    fail "'docker compose up -d --wait${*:+ $*}' ended with exit code $code. Logs: target/verify-storefront/$log.log and apps.log"
  fi
}
read_url() {
  local address
  address=$(dc 20 port storefront "$target") || address="no port"
  case "$address" in
    127.0.0.1:[1-9]*) url="http://$address" ;;
    *) fail "storefront listens on $address, expected 127.0.0.1 and a port picked by Docker" ;;
  esac
}
browser_tests() {
  STOREFRONT_URL="$url" limit "$test_limit" uv run --no-env-file --no-sync \
    pytest storefront/tests -p no:cacheprovider -m "$2" > "$out/$1.log" 2>&1
}
expect_tests() {
  local log=$1 what=$2 code=$3 passed
  if [ "$code" != 0 ]; then
    tail -40 "$out/$log.log" >&2
    fail "$what: the tests ended with exit code $code. Log: target/verify-storefront/$log.log"
  fi
  passed=$(tail -1 "$out/$log.log" | grep -oE '[0-9]+ passed') || fail "$what: no test passed"
  proof "$what: $passed"
}
sql() { dc 20 exec -T "$1" sh -c 'psql -v ON_ERROR_STOP=1 -qtA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' sh "$2"; }
shop_contents() {
  sql postgres "select * from products order by id" \
    && sql inventory-postgres "select product_id, available_quantity, reserved_quantity from inventory_items order by product_id"
}
missing_stock() {
  local sold left
  sold=$(sql postgres "select coalesce(sum(quantity), 0) from order_items join orders on orders.id = order_id where payment_status = 'COMPLETED'") \
    && left=$(sql inventory-postgres "select sum(available_quantity) from inventory_items") \
    && echo $((catalog_stock - left - sold))
}
page_price() {
  curl -fsS --max-time 10 "$url/api/products" | python3 -c '
import json, sys
from decimal import Decimal
print(*[item["price"] for item in json.load(sys.stdin, parse_float=Decimal) if item["name"] == sys.argv[1]])' "$1"
}
wait_for() {
  local what=$1 expected=$2 end=$((SECONDS + wait_limit)) actual; shift 2
  while true; do
    actual=$("$@" 2>/dev/null) || actual="not available"
    if [ "$actual" = "$expected" ]; then return 0; fi
    if [ "$SECONDS" -ge "$end" ]; then break; fi
    sleep 1
  done
  fail "$what is '$actual' after $wait_limit seconds, expected '$expected'. Logs: target/verify-storefront/apps.log"
}
check_running() {
  local service state
  for service in $everything; do
    state=$(limit 20 docker inspect -f '{{.State.Status}}, {{.RestartCount}} restarts' "$name-$service-1" 2>/dev/null) || state=missing
    [ "$state" = "running, 0 restarts" ] || fail "$service is $state, expected running, 0 restarts"
  done
}
order_service_ip() {
  limit 20 docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$name-order-service-1"
}

echo "# Proof that the storefront works, $(date '+%Y-%m-%d %H:%M'), commit $(git rev-parse --short HEAD)" > "$report"
command -v docker > /dev/null || fail "Docker is not installed. Install it, then try again"
limit 30 docker info > /dev/null 2>&1 || fail "Docker is not running. Start it, then try again"
command -v uv > /dev/null || fail "uv is not installed, and the browser tests need it"
find_chrome || fail "Google Chrome is not installed, and the browser tests need it"
git ls-files -coz --exclude-standard | tar --null -T - -cf - | tar -xf - -C "$copy"
cd "$copy"
[ ! -e .env ] || fail "the copy has a .env file, so it is not like a fresh clone"

echo "Checking the Compose configuration ..."
limit 60 docker compose --profile '*' config --format json > "$out/plain.json" 2> "$out/config.log" \
  || fail "'docker compose config' does not work without .env, see target/verify-storefront/config.log"
target=$(check_config 2>&1) || fail "$target"
dc 60 --profile '*' config --format json > "$out/started.json" || fail "the configuration with test names does not work"
problem=$(check_names 2>&1) || fail "not started, it could touch another stack: $problem"
proof "Every published port is limited to 127.0.0.1, and the page is on port 3000 without .env"
limit "$load_limit" uv sync --frozen --group browser > "$out/uv.log" 2>&1 \
  || fail "the browser test packages could not be installed, see target/verify-storefront/uv.log"

echo "Building and starting everything ..."
started=yes
clean || fail "leftovers of an earlier run could not be removed, see target/verify-storefront/cleanup.log"
begin=$SECONDS
start start
check_running
proof "On a fresh copy, 'docker compose up -d --wait' ended with exit code 0 in $((SECONDS - begin)) seconds"
read_url

echo "Running the browser tests on $url ..."
browser_tests faked "not running_shop and not empty_shop" & faked=$!
code=0; browser_tests empty empty_shop || code=$?
expect_tests empty "Real shop without products, the page shows the load command" "$code"
code=0
dc "$load_limit" run --rm load-products > "$out/load.log" 2>&1 < /dev/null || code=$?
if [ "$code" != 0 ]; then
  tail -20 "$out/load.log" >&2
  fail "'docker compose run --rm load-products' ended with exit code $code. Log: target/verify-storefront/load.log"
fi
proof "'docker compose run --rm load-products' ended with exit code 0"
code=0; browser_tests shop running_shop || code=$?
expect_tests shop "Real shop with the whole catalog, a paid order, a declined payment and a sold-out product" "$code"
code=0; wait "$faked" || code=$?
faked=""
expect_tests faked "Page with a faked API" "$code"

catalog_stock=$(python3 -c 'import csv; print(sum(int(row["stock"]) for row in csv.DictReader(open("data/catalog.csv", encoding="utf-8-sig"))))')
wait_for "stock that is neither sold nor available after the orders" 0 missing_stock
sql postgres "update products set price = 13.37 where name = 'Stoneware coffee mug'"
cushion=$(sql postgres "select id from products where name = 'Linen cushion cover'")
puzzle=$(sql postgres "select id from products where name = 'Puzzle with 1000 pieces'")
sql inventory-postgres "update inventory_items set available_quantity = 77 where product_id = '$cushion'"
sql inventory-postgres "delete from inventory_items where product_id = '$puzzle'"
sql postgres "delete from products where id = '$puzzle'"
before=$(shop_contents) || fail "the products and stock could not be read before the second start"
grep -q "|13.37|" <<< "$before" || fail "the price of the mug could not be changed"
grep -q "^$cushion|77|" <<< "$before" || fail "the stock of the cushion cover could not be changed"
if grep -q "$puzzle" <<< "$before"; then fail "the puzzle could not be removed"; fi
start second
check_running
after=$(shop_contents) || fail "the products and stock could not be read after the second start"
if [ "$after" != "$before" ]; then
  diff <(echo "$before") <(echo "$after") >&2 || true
  fail "the second start changed the products or the stock"
fi
read_url
wait_for "the price of the mug after the second start" 13.37 page_price "Stoneware coffee mug"
proof "A second 'docker compose up -d --wait' ended with 0 and loaded nothing. A changed price and stock stayed, and a removed product did not come back"

old_ip=$(order_service_ip) || fail "the address of order-service could not be read"
dc 60 stop order-service > "$out/replace.log" 2>&1 || fail "order-service could not be stopped"
dc 60 run -d --no-deps --entrypoint sleep load-products 900 >> "$out/replace.log" 2>&1 \
  || fail "no container could take the old address of order-service"
start recreate --force-recreate order-service
new_ip=$(order_service_ip) || fail "the new address of order-service could not be read"
[ "$new_ip" != "$old_ip" ] || fail "order-service got its old address $old_ip again, so this check proves nothing"
read_url
wait_for "the price of the mug after replacing order-service" 13.37 page_price "Stoneware coffee mug"
check_running
proof "After order-service was replaced and moved from $old_ip to $new_ip, /api/products still answers through the storefront"
echo "All storefront checks passed. Proof: target/verify-storefront/report.md"
