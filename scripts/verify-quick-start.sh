#!/usr/bin/env bash
# Proves docs/QUICK_START.md on a clean machine: an empty Docker engine inside one container.
# It clones the project there, runs the commands of the guide unchanged, asks the API, the page,
# the databases, Kafka and Docker itself if the result is right, and measures every step.
# Usage: bash scripts/verify-quick-start.sh [--now]     --now: do not wait for other containers
#        bash scripts/verify-quick-start.sh --check-guide [FILE]         only check the guide
#        bash scripts/verify-quick-start.sh --print-step NAME [FILE]     show one step
# It first waits until no other container or Maven runs. To not wait for some containers, set
# QUICK_START_IGNORE to a pattern (grep -E) for "container name/Compose project".
# The proof and all logs go to target/verify-quick-start.
set -euo pipefail
steps="clone start load-products place-order check-order dead-letters stop change-ports wipe-data wipe-everything"
paid_steps="clone start load-products place-order check-order"
clone_url=https://github.com/ahmet-keles/event-driven-commerce.git
step_limit=1200; cold_limit=600; answer_limit=60; engine_limit=120; wait_limit=3600; wait_pause=30
ignore=${QUICK_START_IGNORE:-}
mug="Stoneware coffee mug"

fail() { reason=$1; echo "FAILED: $1" >&2; exit 1; }

read_guide() {
  python3 - "$steps" "$@" <<'P'
import pathlib, re, subprocess, sys

known, mode, path = sys.argv[1].split(), sys.argv[2], sys.argv[3]
refuse = lambda text: sys.exit(f"FAILED: {path}{text}")

def commands(block):
    part = ""
    for line in block.splitlines(True):
        part += line
        check = subprocess.run(["bash", "-n"], input=part, capture_output=True, text=True)
        if not (check.returncode or check.stderr or line.endswith("\\\n")):
            yield part
            part = ""
    if part:
        yield part

try:
    lines = pathlib.Path(path).read_text(encoding="utf-8").splitlines(True)
except (OSError, ValueError) as error:
    refuse(f" cannot be read: {getattr(error, 'strerror', None) or error}")

found, marker, fence = {}, None, None
for number, line in enumerate(lines, 1):
    if fence:
        if re.fullmatch(rf"\s*{fence[0]}{{{len(fence)},}}\s*", line):
            if name and not any(re.match(r"\s*[^\s#]", text) for text in block):
                refuse(f" line {opened}: the block of step '{name}' is empty")
            if name:
                found[name] = "".join(block)
            fence = None
        else:
            block.append(line)
        continue
    opening = re.match(r"(\s*)(`{3,}|~{3,})\s*(\w*)", line)
    bash = opening and opening[3].lower() == "bash"
    if marker and line.strip() and not bash:
        refuse(f" line {marker[0]}: no bash block follows the marker of step '{marker[1]}'")
    if opening:
        indent, fence, _ = opening.groups()
        name, block, opened = None, [], number
        if bash:
            if not marker:
                refuse(f" line {number}: this bash block has no step marker. Put <!-- step: NAME --> above it")
            if indent:
                refuse(f" line {number}: move the block of step '{marker[1]}' to the start of the line")
            name, marker = marker[1], None
    elif match := re.fullmatch(r"\s*<!--\s*step:\s*(.*?)\s*-->\s*", line):
        marker = number, match[1]
        if match[1] not in known:
            refuse(f" line {number}: unknown step '{match[1]}'. Known steps: {', '.join(known)}")
        if match[1] in found:
            refuse(f" line {number}: step '{match[1]}' is there twice")
if fence:
    refuse(f" line {opened}: this block is never closed")
if marker:
    refuse(f" line {marker[0]}: no bash block follows the marker of step '{marker[1]}'")
missing = [step for step in known if step not in found]
if missing:
    refuse(f": step '{missing[0]}' is missing")
for actual, expected in zip(found, known):
    if actual != expected:
        refuse(f": wrong order, step '{actual}' comes where '{expected}' belongs")

if mode == "print":
    if sys.argv[4] not in found:
        refuse(f": unknown step '{sys.argv[4]}'")
    sys.stdout.write(found[sys.argv[4]])
if mode == "split":
    for step, block in found.items():
        folder = pathlib.Path(sys.argv[4], step)
        folder.mkdir(parents=True)
        for number, part in enumerate(commands(block), 1):
            (folder / f"{number:03}").write_text(part, encoding="utf-8")
P
}

root=$(cd "$(dirname "$0")/.." && pwd)
default_guide=docs/QUICK_START.md
now=""
case "${1:-}" in
  --check-guide)
    [ $# -ge 2 ] || cd "$root"
    read_guide check "${2:-$default_guide}"
    echo "The guide has all steps in the right order."
    exit ;;
  --print-step)
    [ $# -ge 2 ] || fail "--print-step needs the name of a step"
    [ $# -ge 3 ] || cd "$root"
    read_guide print "${3:-$default_guide}" "$2"
    exit ;;
  --now) now=yes ;;
  "") ;;
  *) fail "unknown option '$1'. Use --now, --check-guide [FILE] or --print-step NAME [FILE]" ;;
esac
cd "$root"
read_guide check "$default_guide"
if git ls-files --error-unmatch .env > /dev/null 2>&1; then fail "Git holds a .env file, so a clone does not start with the defaults"; fi

PATH="$PATH:/Applications/Docker.app/Contents/Resources/bin"
out="$root/target/verify-quick-start"; mkdir -p "$out"; rm -f "$out"/*
times="$out/times.txt"; : > "$times"
machine="quick-start-$(date +%s)-$$"; work=$(mktemp -d)
reason=""; started=""; volumes=""; project=""; log=""
run=cold; current=""; recorded=yes; begin=0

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
box() { limit "$1" docker exec -w "${project:-/root}" "$machine" "${@:2}"; }

record() {
  local seconds=$((SECONDS - begin))
  echo "$run $current $seconds $1" >> "$times"
  echo "  $current ($run): $seconds s, $1"
  recorded=yes
}
write_report() {
  local host; host=$(limit 20 docker info --format '{{.NCPU}} {{.MemTotal}} {{.Architecture}} {{.ServerVersion}}' 2>/dev/null) || host="? 0 ? ?"
  python3 - "$times" "$out/cold-start-times.log" "$1" "$cold_limit" "$paid_steps" "$host" \
    "$(date '+%Y-%m-%d %H:%M')" "$(git rev-parse --short HEAD)" "$(git status --porcelain | wc -l | tr -d ' ')" > "$out/report.md" <<'P'
import pathlib, re, sys

times, log, result, limit, paid, host, date, commit, changed = sys.argv[1:]
cpus, memory, architecture, docker = host.split()
rows = [line.split() for line in pathlib.Path(times).read_text().splitlines()]
paid = paid.split()

def cell(run, step):
    found = [f"{seconds} {state}" for r, s, seconds, state in rows if (r, s) == (run, step)]
    return found[0].replace(" done", "") if found else "-"

def total(run):
    timed = [(step, int(seconds), state) for r, step, seconds, state in rows if r == run and step in paid]
    done = {step for step, _, state in timed if state == "done"}
    wanted = {step for step in paid if run == "cold" or step != "clone"}
    return f"{sum(seconds for _, seconds, _ in timed)}{'' if done == wanted else ' so far'}" if timed else "-"

print(f"# Quick start on a clean machine, {date}\n")
print(f"Result: {result}\n")
print(f"Commit {commit}" + (f" with {changed} changed files" if changed != "0" else ""), end=". ")
print(f"Machine: {cpus} CPUs, {int(memory) / 2**30:.1f} GB memory for Docker, {architecture}, Docker {docker}.\n")
print("Seconds per step. Cold: nothing downloaded or built yet. Warm: data wiped, images kept.\n")
print("| step | cold | warm |\n|---|---|---|")
for step in paid:
    print(f"| {step} | {cell('cold', step)} | {cell('warm', step)} |")
print(f"| **total, clone to paid order** (cold limit {limit}) | {total('cold')} | {total('warm')} |")
for run, step, seconds, state in rows:
    if step not in paid or run not in ("cold", "warm"):
        label = step if run == "cold" else f"{step}, {run}"
        print(f"| {label} (not in the total) | {seconds}{'' if state == 'done' else ' ' + state} | - |")

names, slow, pulling, unfinished = {}, {}, {}, {}
lines = pathlib.Path(log).read_text(errors="replace").splitlines() if pathlib.Path(log).exists() else []
for line in lines:
    second, _, text = line.partition(" ")
    if match := re.match(r"#(\d+) \[(.+)", text):
        names[match[1]] = unfinished[match[1]] = "[" + match[2]
        continue
    if match := re.match(r"#(\d+) (DONE|CACHED|ERROR)", text):
        unfinished.pop(match[1], None)
    if match := re.match(r"#(\d+) DONE ([\d.]+)s", text):
        label = names.get(match[1], "#" + match[1])
        kind = "download" if "] FROM " in label or "docker-image://" in label else "build"
        slow[kind, label] = max(slow.get((kind, label), 0), float(match[2]))
    elif match := re.fullmatch(r"\s*(.+?) Pull(ing|ed)\s*", text):
        if match[2] == "ing":
            pulling.setdefault(match[1], int(second))
            unfinished[match[1]] = match[1]
        elif match[1] in pulling:
            unfinished.pop(match[1], None)
            slow["download", match[1]] = int(second) - pulling[match[1]]
print("\nSlowest parts of the cold start. They overlap, and a build includes its own downloads and waiting for other builds:\n")
for (kind, label), seconds in sorted(slow.items(), key=lambda item: -item[1])[:8]:
    print(f"- {seconds:.0f} s, {kind}: `{' '.join(label.split())[:110]}`")
for label in unfinished.values():
    print(f"- not finished: `{' '.join(label.split())[:110]}`")
if not slow and not unfinished:
    print("- none in the log")
P
}
remove_machine() {
  local left volume
  limit 180 docker rm -fv "$machine" > "$out/cleanup.log" 2>&1 || true
  left=$(limit 20 docker ps -aq --filter "name=^$machine\$") || return 1
  [ -z "$left" ] || return 1
  left=$(limit 20 docker volume ls -q) || return 1
  for volume in $volumes; do if grep -qxF "$volume" <<< "$left"; then return 1; fi; done
}
finish() {
  local code=$? result=passed
  trap '' INT TERM HUP
  set +e
  if [ -n "$started" ]; then
    if [ "$code" != 0 ]; then
      result="FAILED${current:+ at step $current ($run)}: ${reason:-stopped with exit code $code}"
      if [ -z "$recorded" ]; then record failed; fi
      if [ -n "$log" ]; then
        box 30 cat "/quick/${log##*/}" > "$log" 2>/dev/null
        echo "Last lines of target/verify-quick-start/${log##*/}:" >&2
        tail -30 "$log" >&2
        echo >&2
      fi
      if [ -n "$project" ]; then box 60 docker compose logs --no-color > "$out/apps.log" 2>&1; fi
    fi
    box 30 cat /quick/cold-start-times.log > "$out/cold-start-times.log" 2>/dev/null
    if ! remove_machine; then
      echo "The container $machine or its volume could not be removed. Remove it with: docker rm -fv $machine" >&2
      result="$result. The clean machine could not be removed"; code=1
    fi
    write_report "$result"
    echo; cat "$out/report.md"
    if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then cat "$out/report.md" >> "$GITHUB_STEP_SUMMARY"; fi
  fi
  rm -rf "$work"
  exit "$code"
}
trap finish EXIT
trap 'reason="stopped by hand"; exit 130' INT TERM HUP

wait_for_others() {
  local running others="" maven busy before="" code=0
  grep -qE "$ignore" <<< "" 2> /dev/null || code=$?
  [ "$code" -lt 2 ] || fail "QUICK_START_IGNORE is not a pattern that grep -E understands: $ignore"
  while true; do
    running=$(limit 20 docker ps --format '{{.Names}}/{{.Label "com.docker.compose.project"}}') || fail "Docker does not answer. Start Docker, then try again"
    if [ -n "$ignore" ]; then
      others=$(grep -E "$ignore" <<< "$running" | cut -d/ -f1 | tr '\n' ' ') || true
      running=$(grep -vE "$ignore" <<< "$running") || true
    fi
    maven=$(ps -Ao pid=,command= | awk '$2 ~ /(^|\/)java$/ && /plexus\.classworlds|MavenWrapperMain|surefirebooter/ { print "Maven, process " $1 }')
    busy=$({ cut -d/ -f1 <<< "$running"; echo "$maven"; } | sed '/^$/d' | sort)
    if [ -z "$busy" ]; then
      if [ -n "$others" ]; then echo "Also running, but ignored because of QUICK_START_IGNORE: $others"; fi
      return
    fi
    if [ "$SECONDS" -ge "$wait_limit" ]; then fail "other containers or Maven still run after $((wait_limit / 60)) minutes: $(tr '\n' ' ' <<< "$busy")"; fi
    if [ "$busy" != "$before" ]; then
      echo "Waiting until these have ended, because this test uses a lot of CPU. To start anyway, use --now. To ignore some containers, set QUICK_START_IGNORE."
      sed 's/^/  /' <<< "$busy"
      before=$busy
    fi
    sleep "$wait_pause"
  done
}

block() {
  local name=$1 code=0 answer
  log="$out/$run-$name.log"
  answer=$(limit "$step_limit" docker exec "$machine" sh -c ': > "/quick/$1-$2.log"; echo "$1-$2 $2" > /quick/in; cat /quick/out' sh "$run" "$name") || code=$?
  if [ "$code" = 124 ]; then fail "'$name' did not finish in $step_limit seconds"; fi
  [ "$code" = 0 ] || fail "'$name' stopped, the clean machine gave no answer (exit code $code)"
  box 60 cat "/quick/$run-$name.log" > "$log" || fail "the log of '$name' could not be read"
  [ "$answer" != closed ] || fail "'$name' closed the shell of the reader"
  [ "$answer" = 0 ] || fail "'$name' stopped with exit code $answer at: $(box 20 cat /quick/failed)"
}
step() {
  local name=$1 text missing; shift
  current=$name; begin=$SECONDS; recorded=""
  echo "Running '$name' ($run) ..."
  while true; do
    block "$name"
    missing=""
    for text in "$@"; do if ! grep -qF -- "$text" "$log"; then missing=$text; fi; done
    if [ -z "$missing" ]; then break; fi
    if [ $((SECONDS - begin)) -ge "$answer_limit" ]; then fail "'$name' did not print '$missing' in $answer_limit seconds"; fi
    sleep 1
  done
  record "done"
}

same() { if [ "$3" != "$2" ]; then fail "$1: '$3', expected '$2'"; fi; }
nothing() {
  local what=$1 left; shift
  left=$(box 60 "$@") || fail "$what could not be listed"
  same "$what" "" "$left"
}
has_image() { [ -n "$(box 20 docker image ls -q --filter "reference=$1")" ]; }
sql() { box 30 docker compose exec -T "$1" sh -c 'psql -qtA -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "$1"' sh "$2"; }
get() { box 30 curl -fsS --max-time 20 "http://127.0.0.1:$1"; }
health() { get "$1/actuator/health" | python3 -c 'import json, sys; print(json.load(sys.stdin)["status"])' 2>/dev/null; }
product_count() { get "$1/api/products" | python3 -c 'import json, sys; print(len(json.load(sys.stdin)))' 2>/dev/null; }
check_page() {
  get "$1/" > "$out/page.html" || fail "the shop page does not answer on port $1"
  box 20 cat storefront/public/index.html | cmp -s - "$out/page.html" || fail "port $1 does not serve storefront/public/index.html"
  same "the number of products through the shop page on port $1" "$2" "$(product_count "$1")"
}
mug_stock() {
  local id
  id=$(sql postgres "select id from products where name = '$mug'") || return 1
  sql inventory-postgres "select available_quantity from inventory_items where product_id = '$id'"
}
rows() {
  local found
  found=$(sql "$1" "select * from $2 order by $3") && [ -n "$found" ] && echo "$found"
}
dead_letter_offsets() {
  local found
  found=$(box 60 docker compose exec -T kafka /opt/kafka/bin/kafka-get-offsets.sh --bootstrap-server localhost:9092 --topic '.*[.]DLT' | sort) \
    && [ -n "$found" ] && echo "$found"
}
shop_contents() {
  rows postgres products id && rows postgres orders id && rows postgres order_items id \
    && rows inventory-postgres inventory_items product_id && rows payment-postgres payments id \
    && dead_letter_offsets
}
check_running() {
  local services
  services=$(box 60 docker compose config --services) || fail "the services could not be listed"
  same "the containers and their restarts" "$(sed 's/$/ running 0/' <<< "$services" | sort)" "$(box 60 sh -c \
    'docker inspect -f "{{index .Config.Labels \"com.docker.compose.service\"}} {{.State.Status}} {{.RestartCount}}" $(docker ps -aq)' | sort)"
  same "the health of the order API on port $1" UP "$(health "$1")"
}
buy() {
  local order
  step start
  check_running 8080
  same "the number of products before loading" 0 "$(product_count 8080)"
  check_page 3000 0
  step load-products
  same "the number of products after loading" "$listed" "$(product_count 8080)"
  check_page 3000 "$listed"
  same "the stock of '$mug' before the order" 120 "$(mug_stock)"
  step place-order
  step check-order CONFIRMED COMPLETED
  same "the orders in the database" "CONFIRMED/COMPLETED 25.00 USD" \
    "$(sql postgres "select status || '/' || payment_status || ' ' || total_amount || ' ' || currency from orders")"
  same "the items in the database" "$mug 2" \
    "$(sql postgres "select p.name || ' ' || i.quantity from order_items i left join products p on p.id = i.product_id")"
  order=$(sql postgres "select id from orders") || fail "the order ID could not be read"
  grep -qF "$order" "$log" || fail "'check-order' does not show the order $order from the database"
  same "the stock of '$mug' after the order" 118 "$(mug_stock)"
}

kafka_address() {
  box 60 env "$@" docker compose -f compose.yaml config --format json | python3 -c '
import json, sys
kafka = json.load(sys.stdin)["services"]["kafka"]
addresses = kafka["environment"]["KAFKA_ADVERTISED_LISTENERS"].split(",")
print(*[port["published"] for port in kafka["ports"]], *[a for a in addresses if a.startswith("EXTERNAL:")])'
}
images() {
  box 60 docker compose --profile '*' config --format json | python3 -c '
import json, sys
config = json.load(sys.stdin)
for name, service in config["services"].items():
    if ("build" in service) == (sys.argv[1] == "built"):
        print(service.get("image", config["name"] + "-" + name))' "$1"
}
changed_ports() {
  python3 - "$out/default.json" "$out/changed.json" <<'P'
import json, sys

def published(path):
    services = json.load(open(path))["services"]
    return services, {
        (name, port["target"]): port
        for name, service in services.items() for port in service.get("ports") or []
    }

(_, before), (services, after) = published(sys.argv[1]), published(sys.argv[2])
if set(before) != set(after):
    sys.exit(f"changing the ports added or removed one: {sorted(set(before) ^ set(after))}")
old_ports = {port["published"] for port in before.values()}
for (name, target), port in after.items():
    new, old = port.get("published"), before[name, target]["published"]
    if new in (None, "", "0") or new in old_ports:
        sys.exit(f"the step change-ports of the guide does not change port {old} of {name}, it is now {new}")
    if port.get("host_ip") != "127.0.0.1":
        sys.exit(f"port {new} of {name} is not limited to 127.0.0.1")
for (name, target), port in after.items():
    env = services[name].get("environment") or {}
    login = [env.get(key) or "-" for key in ("POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB")]
    print(name, before[name, target]["published"], port["published"], services[name].get("image", "-"), *login)
P
}
check_port() {
  local service=$1 new=$2 image=$3 user=$4 password=$5 database=$6 answer
  local outside=(docker run --rm --network host)
  case "$service" in
    order-service) same "the health of the order API on port $new" UP "$(health "$new")" ;;
    storefront) check_page "$new" "$listed" ;;
    postgres | *-postgres)
      answer=$(box 60 "${outside[@]}" -e "PGPASSWORD=$password" "$image" \
        psql -h 127.0.0.1 -p "$new" -U "$user" -d "$database" -tAc 'select current_database()' 2>> "$out/ports.log") || answer="no answer"
      same "the database $service on port $new" "$database" "$answer" ;;
    kafka)
      answer=$(box 90 "${outside[@]}" "$image" /opt/kafka/bin/kafka-topics.sh --bootstrap-server "127.0.0.1:$new" --list 2>> "$out/ports.log") \
        || fail "Kafka does not list its topics on port $new. Log: target/verify-quick-start/ports.log"
      grep -qx order.events <<< "$answer" || fail "Kafka on port $new does not have the topic order.events"
      answer=$(box 90 "${outside[@]}" "$image" /opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server "127.0.0.1:$new" \
        --topic order.events --from-beginning --max-messages 1 --timeout-ms 60000 2>> "$out/ports.log") || answer=""
      [ -n "$answer" ] || fail "Kafka on port $new gives no message, so it may still send clients to the old port. Log: target/verify-quick-start/ports.log" ;;
    *) get "$new/" > /dev/null || fail "$service does not answer on port $new" ;;
  esac
}
check_ports() {
  local ports service old new image user password database code
  box 60 docker compose config --format json > "$out/changed.json" || fail "the configuration with changed ports does not work"
  ports=$(changed_ports 2>&1) || fail "$ports"
  check_running "$(awk '$1 == "order-service" { print $3 }' <<< "$ports")"
  while read -r service old new image user password database; do
    check_port "$service" "$new" "$image" "$user" "$password" "$database" < /dev/null
    code=0
    box 30 curl -s -o /dev/null --max-time 10 "http://127.0.0.1:$old" < /dev/null || code=$?
    [ "$code" = 7 ] || fail "$service still answers on the old port $old"
    echo "  $service answers on port $new, and no longer on $old"
  done <<< "$ports"
}
check_wiped() {
  nothing "the containers left by '$current'" docker ps -a --format '{{.Names}}'
  nothing "the volumes left by '$current'" docker volume ls -q --filter label=com.docker.compose.project
  nothing "the networks left by '$current'" docker network ls --format '{{.Name}}' --filter label=com.docker.compose.project
}

if [ "${GITHUB_ACTIONS:-}" != true ] && [ -z "$now" ]; then wait_for_others; fi
limit 20 docker version > "$out/docker.log" 2>&1 || fail "Docker does not answer. Start Docker, then try again"
listed=$(python3 -c 'import csv; print(sum(1 for row in csv.DictReader(open("data/catalog.csv", encoding="utf-8-sig")) if any(row.values())))')

read_guide split "$default_guide" "$work/steps"
mkdir "$work/repo"
git ls-files -coz --exclude-standard | while IFS= read -r -d '' file; do
  if [ "${file##*/}" != .env ] && { [ -e "$file" ] || [ -L "$file" ]; }; then printf '%s\0' "$file"; fi
done | tar --null -T - -cf - | tar -xf - -C "$work/repo"
cat > "$work/session" <<'S'
cd
set -o pipefail
trap 'echo closed > /quick/out' EXIT
trap 'quick_start_code=${quick_start_code:-$?}' ERR
while read -r quick_start_log quick_start_step < /quick/in; do
  quick_start_code=""
  for quick_start_part in "/quick/steps/$quick_start_step"/*; do
    . "$quick_start_part" < /dev/null >> "/quick/$quick_start_log.log" 2>&1
    if [ -z "$quick_start_code" ]; then continue; fi
    cp "$quick_start_part" /quick/failed
    break
  done
  pwd > /quick/folder
  echo "${quick_start_code:-0}" > /quick/out
done
S

echo "Preparing the clean machine $machine ..."
for try in 1 2 3; do
  if limit 20 docker image inspect docker:dind > /dev/null 2>&1; then break; fi
  if limit 600 docker pull docker:dind > "$out/pull.log" 2>&1; then break; fi
  [ "$try" != 3 ] || fail "the image docker:dind could not be downloaded. Log: target/verify-quick-start/pull.log"
  sleep 10
done
started=yes
limit 120 docker run -d --privileged --name "$machine" -e DOCKER_TLS_CERTDIR= docker:dind \
  dockerd --host=unix:///var/run/docker.sock > "$out/machine.log" 2>&1 || fail "the clean machine did not start: $(tail -3 "$out/machine.log")"
volumes=$(limit 20 docker inspect -f '{{range .Mounts}}{{.Name}} {{end}}' "$machine") || fail "the volume of the clean machine could not be read"
engine_end=$((SECONDS + engine_limit))
until box 20 docker version > /dev/null 2>&1; do
  if [ "$SECONDS" -ge "$engine_end" ]; then
    limit 20 docker logs "$machine" > "$out/machine.log" 2>&1 || true
    fail "Docker does not start inside the clean machine: $(tail -3 "$out/machine.log")"
  fi
  sleep 1
done
same "the clean machine at the start" "Images 0,Containers 0,Local Volumes 0,Build Cache 0," \
  "$(box 60 docker system df --format '{{.Type}} {{.TotalCount}}' | tr '\n' ',')"
limit 60 docker cp "$work/." "$machine:/quick" > "$out/copy.log" 2>&1 || fail "the project could not be copied: $(tail -3 "$out/copy.log")"
for try in 1 2 3; do
  if box 120 apk add --no-cache bash curl > "$out/install.log" 2>&1; then break; fi
  [ "$try" != 3 ] || fail "curl and bash could not be installed. Log: target/verify-quick-start/install.log"
  sleep 10
done
box 60 sh -c '
  set -e
  chown -R root:root /quick
  mkfifo /quick/in /quick/out
  touch /quick/cold-start.log
  git config --system url./quick/repo.insteadOf "$1"
  cd /quick/repo
  git init -q -b main
  git add -Af
  git -c user.name=test -c user.email=test@localhost commit -qm "Project under test"' sh "$clone_url" \
  > "$out/repository.log" 2>&1 || fail "the repository to clone could not be made: $(tail -3 "$out/repository.log")"
limit 20 docker exec -d "$machine" bash -c \
  'tail -f /quick/cold-start.log | while IFS= read -r line; do printf "%s %s\n" "$SECONDS" "$line"; done > /quick/cold-start-times.log'
limit 20 docker exec -d -w /root "$machine" bash --noprofile --norc /quick/session

step clone
project=$(box 20 cat /quick/folder)
[ "$(box 20 git rev-parse --show-toplevel 2>/dev/null)" = "$project" ] || fail "'clone' does not end in the folder of the project, but in $project"
same "the address the guide clones" "$clone_url" "$(box 20 git config remote.origin.url)"
same "the cloned commit" "$(box 20 git -C /quick/repo rev-parse HEAD)" "$(box 20 git rev-parse HEAD)"
nothing "the .env file in the clone" find . -maxdepth 1 -name .env
box 60 docker compose config --format json > "$out/default.json" || fail "the configuration without .env does not work"
same "Kafka's port and address without .env" "29092 EXTERNAL://localhost:29092" "$(kafka_address)"
same "Kafka's port and address with KAFKA_PORT=39092" "39092 EXTERNAL://localhost:39092" "$(kafka_address KAFKA_PORT=39092)"
built=$(images built) && downloaded=$(images downloaded) || fail "the images of the project could not be listed"

buy

step dead-letters "No messages are waiting."
box 60 docker compose exec -T kafka sh -c \
  'echo "this is not an event" | /opt/kafka/bin/kafka-console-producer.sh --bootstrap-server localhost:9092 --topic inventory.events' \
  > "$out/broken-message.log" 2>&1 || fail "the broken message could not be sent. Log: target/verify-quick-start/broken-message.log"
run=after-broken-message
step dead-letters inventory.events.DLT/
same "the number of dead letters listed" 1 "$(grep -cE '\.DLT/[0-9]+/[0-9]+' "$log")"
grep -qE 'service: +order-service' "$log" || fail "the dead letter is listed without 'service: order-service'"
grep -qE 'reason: .*Malformed' "$log" || fail "the dead letter is listed without its reason, expected 'Malformed'"

run=cold
before=$(shop_contents) || fail "the products, stock, orders, payments or dead letters could not be read before the stop"
step stop
nothing "the containers left by 'stop'" docker ps -a --format '{{.Names}}'
run=after-stop
step start
check_running 8080
after=$(shop_contents) || fail "the products, stock, orders, payments or dead letters could not be read after stop and start"
same "the products, stock, orders, payments and dead letters after stop and start" "$before" "$after"

run=cold
step change-ports
check_ports

step wipe-data
check_wiped
for image in $built; do has_image "$image" || fail "'wipe-data' removed the image $image, or it was never built"; done

box 20 rm -f .env
run=warm
buy

run=cold
step wipe-everything
check_wiped
for image in $built; do nothing "the image $image left by 'wipe-everything'" docker image ls -q --filter "reference=$image"; done
for image in $downloaded; do has_image "$image" || fail "'wipe-everything' also removed the downloaded image $image"; done

cold=$(awk -v steps=" $paid_steps " '$1 == "cold" && index(steps, " " $2 " ") { sum += $3 } END { print sum + 0 }' "$times")
current=""; log=""
if [ "$cold" -gt "$cold_limit" ]; then fail "clone to paid order took $cold seconds cold, the limit is $cold_limit"; fi
echo "The guide works on a clean machine."
