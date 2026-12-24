#!/usr/bin/env bash
# Tries every order of events in specs/PaymentDelivery.tla: as built, then with one protection removed.
set -euo pipefail
cd "$(dirname "$0")/.."
jar="${XDG_CACHE_HOME:-$HOME/.cache}/tla2tools-1.7.4.jar"
sum=936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88
if [ ! -f "$jar" ]; then
  mkdir -p "$(dirname "$jar")"
  curl -fsSL -o "$jar" https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar
fi
echo "$sum  $jar" | shasum -a 256 -c - >/dev/null
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
cp specs/*.tla specs/*.cfg "$work"; cd "$work"
run() { java -cp "$jar" tlc2.TLC -config "$1.cfg" PaymentDelivery.tla > "$1.log" 2>&1; }
run AsBuilt || { cat AsBuilt.log; exit 1; }
echo "As built:          every confirmed order is charged exactly once."
if run WithoutOutbox || ! grep -q "Temporal properties were violated" WithoutOutbox.log; then cat WithoutOutbox.log; exit 1; fi
echo "Without the outbox: a crash can lose the event, so the order is never charged."
if run WithoutLedger || ! grep -q "NeverChargedTwice is violated" WithoutLedger.log; then cat WithoutLedger.log; exit 1; fi
echo "Without the ledger: a repeated event charges the customer twice."
