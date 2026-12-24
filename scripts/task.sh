#!/usr/bin/env bash
# Gives each agent its own copy of the project, on its own branch.
#   scripts/task.sh start fix-login     make a copy and print how to open it
#   scripts/task.sh list                show the running tasks
#   scripts/task.sh finish fix-login    remove the copy (the branch stays)
# Raise the limit when you can still review everything: MAX_TASKS=5 scripts/task.sh start ...
set -euo pipefail
max=${MAX_TASKS:-3}
main=$(git worktree list --porcelain | sed -n '1s/^worktree //p')
home="$main-tasks"
name=${2:-}
count() { git worktree list --porcelain | grep -c "^worktree $home/" || true; }

need_name() {
  if ! [[ "$name" =~ ^[a-z0-9][a-z0-9-]*$ ]]; then
    echo "Give the task a short name, like fix-login" >&2; exit 1
  fi
}

case "${1:-}" in
  start)
    need_name
    if [ "$(count)" -ge "$max" ]; then
      echo "Already $max tasks running. Finish one first, or raise MAX_TASKS." >&2; exit 1
    fi
    git worktree add -q -b "task/$name" "$home/$name" HEAD
    echo "Ready. Open a new terminal and run:"
    echo "  cd '$home/$name' && claude"
    ;;
  list)
    git worktree list | grep "$home/" || echo "No tasks running."
    ;;
  finish)
    need_name
    git worktree remove "$home/$name"
    echo "Removed the copy. Branch task/$name is still here."
    ;;
  *)
    sed -n '2,6s/^# \{0,1\}//p' "$0"; exit 1
    ;;
esac
