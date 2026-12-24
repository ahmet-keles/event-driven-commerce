#!/usr/bin/env bash
# Runs when Claude tries to finish. Exit 2 sends Claude back to work.
# Skips when no code changed since the last pass; gives up after 3 failures.
input=$(cat)
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 1
state=$(git rev-parse --git-path claude-check) || exit 1
mkdir -p "$state"
state=$(cd "$state" && pwd)

fingerprint() {
  git ls-files -co --exclude-standard -z -- . ':!*.md' | xargs -0 shasum 2>/dev/null | shasum
}

case "$input" in
  *'"stop_hook_active":true'* | *'"stop_hook_active": true'*) ;;
  *) echo 0 > "$state/failures" ;;
esac

now=$(fingerprint)
if [ "$now" = "$(cat "$state/passed" 2>/dev/null)" ]; then exit 0; fi

if CHECK_STATE="$state" bash scripts/check.sh > "$state/log" 2>&1; then
  echo "$now" > "$state/passed"
  exit 0
fi

failures=$(( $(cat "$state/failures" 2>/dev/null || echo 0) + 1 ))
echo "$failures" > "$state/failures"
if [ "$failures" -ge 3 ]; then
  echo '{"systemMessage":"CHECKS STILL FAIL after 3 tries. This work is NOT done. Run scripts/check.sh to see why."}'
  exit 0
fi

{
  echo "scripts/check.sh failed (try $failures of 3). Find the cause and fix the code, not the test."
  tail -n 60 "$state/log"
} >&2
exit 2
