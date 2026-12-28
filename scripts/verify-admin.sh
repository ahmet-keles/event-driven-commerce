#!/usr/bin/env bash
# Checks the admin page over HTTP and in a real browser on a fresh copy of the project, without
# .env: the empty shop, the filled shop, each source going down and coming back, and that the page
# is private and changes nothing. Everything runs under its own name, on ports of its own on
# 127.0.0.1. Needs Docker, uv and Google Chrome. Writes the proof to target/verify-admin/report.md.
set -euo pipefail
cd "$(dirname "$0")/.."
docker_app=/Applications/Docker.app/Contents/Resources/bin
if [ -d "$docker_app" ]; then export PATH="$docker_app:$PATH"; fi
unset KAFKA_BOOTSTRAP_SERVERS ORDER_SERVICE_PORT STOREFRONT_PORT ADMIN_PORT UV_PROJECT UV_PROJECT_ENVIRONMENT
for variable in $(compgen -e | grep -E '^(((INVENTORY_|PAYMENT_)?POSTGRES|COMPOSE)_|PG)' || true); do unset "$variable"; done
id=$(pwd | cksum | cut -d' ' -f1)
name="admin-$id"
start_limit=1200; load_limit=300; test_limit=1800
out="$PWD/target/verify-admin"; mkdir -p "$out"; report="$out/report.md"
copy=$(mktemp -d); started=""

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
dc() { limit "$1" docker compose -p "$name" -f compose.yaml -f compose.override.yaml -f "$out/names.yaml" "${@:2}"; }
containers() { limit 20 docker ps -aq --filter "label=com.docker.compose.project=$name" "$@"; }
clean() {
  local left paused
  paused=$(containers --filter status=paused) || return 1
  if [ -n "$paused" ]; then limit 60 docker unpause $paused > /dev/null || return 1; fi
  dc 180 --profile '*' down -v --rmi local --remove-orphans --timeout 5 > "$out/cleanup.log" 2>&1 || return 1
  left=$(containers) || return 1
  if [ -n "$left" ]; then echo "Still there: $left" >> "$out/cleanup.log"; return 1; fi
}
finish() {
  local code=$?
  if [ -n "$started" ]; then
    dc 60 logs --no-color > "$out/apps.log" 2>&1 || true
    if ! clean; then echo "Cleanup of $name failed, see target/verify-admin/cleanup.log" >&2; code=1; fi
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
# WHY: Kafka tells its clients which address to use, so its port must be known before the start.
# Docker picks every other port.
free_port() {
  python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'
}
check_config() {
  python3 - "$out/plain.json" "$out/names.yaml" "$name" "$1" <<'P'
import json, sys
path, names, project, kafka_port = sys.argv[1:]
services = json.load(open(path))["services"]
wanted = ["postgres", "inventory-postgres", "payment-postgres", "kafka", "order-service",
          "inventory-service", "payment-service", "load-products", "admin"]
missing = [service for service in wanted if service not in services]
if missing:
    sys.exit(f"the Compose configuration has no service {' and no service '.join(missing)}")
for service, settings in services.items():
    for port in settings.get("ports") or []:
        if port.get("host_ip") != "127.0.0.1":
            sys.exit(f"{service} port {port.get('published')} is not limited to 127.0.0.1")
ports = [(port.get("published"), port["target"]) for port in services["admin"].get("ports") or []]
if ports != [("3001", 8000)]:
    sys.exit(f"admin publishes {ports}, expected only port 3001 for its port 8000")
advertised = f"PLAINTEXT://kafka:9092,EXTERNAL://127.0.0.1:{kafka_port}"
with open(names, "w") as file:
    print("services:", file=file)
    for service, settings in services.items():
        changes = []
        if "container_name" in settings:
            changes.append("container_name: !reset null")
        if service == "kafka":
            changes.append(f"ports: !override ['127.0.0.1:{kafka_port}:29092']")
            changes.append(f"environment: {{ KAFKA_ADVERTISED_LISTENERS: '{advertised}' }}")
        elif settings.get("ports"):
            targets = ", ".join(f"'127.0.0.1::{port['target']}'" for port in settings["ports"])
            changes.append(f"ports: !override [{targets}]")
        if changes:
            print(f"  {service}: {{ {', '.join(changes)} }}", file=file)
    print(f"networks: {{ commerce: {{ name: {project} }} }}", file=file)
P
}
check_names() {
  python3 - "$out/started.json" "$name" "$1" <<'P'
import json, sys
path, name, kafka_port = sys.argv[1:]
config = json.load(open(path))
for service, settings in config["services"].items():
    if "container_name" in settings:
        sys.exit(f"{service} has the fixed name {settings['container_name']}")
    if "build" in settings and "image" in settings:
        sys.exit(f"{service} builds the fixed image {settings['image']}")
    for port in settings.get("ports") or []:
        allowed = [kafka_port] if service == "kafka" else [None, "", "0"]
        if port.get("published") not in allowed:
            sys.exit(f"{service} publishes the fixed port {port.get('published')}")
        if port.get("host_ip") != "127.0.0.1":
            sys.exit(f"{service} port {port['target']} is not limited to 127.0.0.1")
for kind in "networks", "volumes":
    for item in config.get(kind, {}).values():
        if not item["name"].startswith(name):
            sys.exit(f"{kind} has the shared name {item['name']}")
P
}
check_running() {
  local service state format='{{.State.Status}}, {{.RestartCount}} restarts'
  for service in $everything; do
    state=$(limit 20 docker inspect -f "$format" "$name-$service-1" 2>/dev/null) || state=missing
    [ "$state" = "running, 0 restarts" ] \
      || fail "$service is $state, expected running, 0 restarts. Logs: target/verify-admin/apps.log"
  done
}
run_tests() {
  local log=$1 what=$2 code=0 result; shift 2
  ADMIN_PROJECT="$name" limit "$test_limit" uv run --no-env-file --no-sync \
    pytest admin/tests -p no:cacheprovider -rfE "$@" > "$out/$log.log" 2>&1 || code=$?
  if [ "$code" = 124 ]; then fail "$what: the tests did not finish in $test_limit seconds. Log: target/verify-admin/$log.log"; fi
  if [ "$code" != 0 ]; then
    tail -40 "$out/$log.log" >&2
    fail "$what: the tests ended with exit code $code. Log: target/verify-admin/$log.log"
  fi
  result=$(tail -1 "$out/$log.log")
  if grep -qE 'skipped|xfailed|xpassed' <<< "$result"; then fail "$what: not every test ran: $result"; fi
  result=$(grep -oE '[0-9]+ passed' <<< "$result") || fail "$what: no test passed"
  proof "$what: $result"
}

echo "# Proof that the admin page works, $(date '+%Y-%m-%d %H:%M'), commit $(git rev-parse --short HEAD)" > "$report"
command -v docker > /dev/null || fail "Docker is not installed. Install it, then try again"
limit 30 docker info > /dev/null 2>&1 || fail "Docker is not running. Start it, then try again"
command -v uv > /dev/null || fail "uv is not installed, and the tests need it"
find_chrome || fail "Google Chrome is not installed, and the browser tests need it"
git ls-files -coz --exclude-standard | tar --null -T - -cf - | tar -xf - -C "$copy"
cd "$copy"
[ ! -e .env ] || fail "the copy has a .env file, so it is not like a fresh clone"

echo "Checking the Compose configuration ..."
code=0
limit 60 docker compose --profile '*' config --format json > "$out/plain.json" 2> "$out/config.log" || code=$?
[ "$code" = 0 ] || fail "'docker compose config' does not work without .env, see target/verify-admin/config.log"
everything=$(limit 60 docker compose config --services) || fail "the services could not be listed"
kafka_port=$(free_port) || fail "no free port was found for Kafka"
problem=$(check_config "$kafka_port" 2>&1) || fail "$problem"
dc 60 --profile '*' config --format json > "$out/started.json" || fail "the configuration with test names does not work"
problem=$(check_names "$kafka_port" 2>&1) || fail "not started, it could touch another stack: $problem"
proof "Every published port is limited to 127.0.0.1, and the admin page is on port 3001 without .env"
limit "$load_limit" uv sync --frozen --group browser > "$out/uv.log" 2>&1 \
  || fail "the browser test packages could not be installed, see target/verify-admin/uv.log"

echo "Building and starting everything ..."
started=yes
clean || fail "leftovers of an earlier run could not be removed, see target/verify-admin/cleanup.log"
begin=$SECONDS; code=0
dc "$start_limit" up -d --wait > "$out/start.log" 2>&1 || code=$?
if [ "$code" != 0 ]; then
  tail -20 "$out/start.log" >&2
  if [ "$code" = 124 ]; then fail "'docker compose up -d --wait' did not finish in $start_limit seconds"; fi
  fail "'docker compose up -d --wait' ended with exit code $code. Logs: target/verify-admin/start.log and apps.log"
fi
check_running
proof "On a fresh copy, 'docker compose up -d --wait' ended with exit code 0 in $((SECONDS - begin)) seconds"

echo "Running the tests ..."
run_tests empty "Empty shop" -m empty_shop
dc "$load_limit" run --rm load-products > "$out/load.log" 2>&1 < /dev/null \
  || fail "'docker compose run --rm load-products' failed. Log: target/verify-admin/load.log"
proof "'docker compose run --rm load-products', the command from the empty stock page, ended with 0"
run_tests filled "Filled shop, private and read-only" -m "not empty_shop" --ignore admin/tests/test_unavailable_sources.py
run_tests sources "Each source down and back" -k test_unavailable_sources
check_running
proof "At the end every service was running, with no restarts by Docker"
echo "All admin checks passed. Proof: target/verify-admin/report.md"
