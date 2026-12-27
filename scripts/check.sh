#!/usr/bin/env bash
# The one command that decides "does this project work?".
# You, Claude's stop hook and GitHub all run this same file. The hook sets
# CHECK_STATE, which skips services that have not changed since they last passed.
set -euo pipefail
cd "$(dirname "$0")/.."

ran=0

fingerprint() {
  git ls-files -co --exclude-standard -z -- "$1" ":!$1/*.md" | { xargs -0 shasum 2>/dev/null || true; } | shasum
}

check_maven() {
  local saved="${CHECK_STATE:-}/service-$(echo "$1" | tr '/.' '__')" now
  now=$(fingerprint "$1")
  if [ -n "${CHECK_STATE:-}" ] && [ "$now" = "$(cat "$saved" 2>/dev/null)" ]; then
    echo "== Unchanged since it passed: $1"
    ran=1
    return
  fi
  if grep -rqs testcontainers "$1/pom.xml" && ! docker info >/dev/null 2>&1; then
    echo "Docker is not running, and these tests need it. Open Docker Desktop, then try again." >&2
    exit 1
  fi
  if [ -x /usr/libexec/java_home ]; then
    local version home
    version=$(sed -n 's:.*<java.version>\(.*\)</java.version>.*:\1:p' "$1/pom.xml" | head -1)
    if [ -n "$version" ] && home=$(/usr/libexec/java_home -v "$version" 2>/dev/null); then
      export JAVA_HOME="$home"
    fi
  fi
  echo "== Java tests: $1"
  (cd "$1" && ./mvnw -B -q --no-transfer-progress test)
  if [ -n "${CHECK_STATE:-}" ]; then echo "$now" > "$saved"; fi
  ran=1
}

if [ -f scripts/comment_guard.py ]; then
  for base in origin/main main; do
    if git merge-base HEAD "$base" >/dev/null 2>&1; then
      echo "== New comments give a reason"
      python3 scripts/comment_guard.py "$base"
      break
    fi
  done
fi

for dir in . services/*; do
  if [ -f "$dir/mvnw" ]; then check_maven "$dir"; fi
done

if [ -f package.json ]; then
  for step in lint typecheck test; do
    if node -e "process.exit(require('./package.json').scripts?.['$step'] ? 0 : 1)"; then
      echo "== npm run $step"
      npm run --silent "$step"
      ran=1
    fi
  done
fi

if [ -f pyproject.toml ]; then
  echo "== Python lint and tests"
  uv run ruff check .
  uv run pytest -q
  ran=1
fi

if [ "$ran" = 0 ]; then
  echo "No checks found. Add at least one test before calling this done." >&2
  exit 1
fi
echo "All checks passed."
