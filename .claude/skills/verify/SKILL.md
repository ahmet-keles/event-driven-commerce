---
name: verify
description: Prove a change works by running the real app and using it like a user would. Use after any change to behavior, before saying it is done, or for /verify.
---
# Verify in the running app

Tests can pass while the app is broken, so use the app itself.

1. If `scripts/verify.sh` exists, run it and read the report it prints.
2. If the change is not covered by it, add a step that uses the new behavior from the outside: an API call, a click, a command. Prefer a step that would fail without the change.
3. If there is no `scripts/verify.sh`, write one: start everything with one command, fake outside services, use the main features, stop everything at the end, and save the proof to a file. Use a separate port and database for each project copy.
4. For a web page, open it in a browser and save a screenshot.
5. Show Ahmet the proof: what you did, what happened, and what you did not check.

If it fails, find the cause in the code. Do not loosen the step.
