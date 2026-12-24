# How to work in this project

- `scripts/check.sh` runs every check. A stop hook runs it too, so work is finished only when it passes.
- For a new behavior or a bug fix, write the test first, show it to Ahmet, and wait for his yes. The test is where he decides what "done" means.
- Work on a branch and open a pull request. Ahmet merges, because he has to be able to explain every change.
- Avoid comments. If something outside our control forces surprising code, write one that starts with `WHY:`. A check rejects the rest, because comments go stale and get used to excuse shortcuts.
- After changing behavior, use the `verify` skill and show the proof from the running app.
- Finish each task with: what changed, why this way, and one alternative you rejected.
