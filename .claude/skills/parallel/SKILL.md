---
name: parallel
description: Split work across a few agents, each in its own copy of the project. Use for /parallel or "do these at the same time".
---
# Work in parallel

1. Split the work into tasks that touch different files. If two tasks need the same file, do them one after the other.
2. For each task write: the goal, the files it may change, and the check that proves it is done. Show Ahmet the split and wait for his yes.
3. Run `scripts/task.sh start <name>` for each one. It allows 3 at a time. That limit is what one person can review, so only Ahmet raises it.
4. Give each task to a separate agent working only in its own copy. Each one must pass `scripts/check.sh`, and `scripts/verify.sh` if there is one.
5. Each task becomes its own pull request. Ahmet reviews and merges them one at a time, and the others update from main after each merge.
6. When a branch is merged, run `scripts/task.sh finish <name>`.
