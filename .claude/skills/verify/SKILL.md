---
name: verify
description: Prove a change works by running the real app and using it like a user would. Use after any change to behavior, before saying it is done, or for /verify.
---
# Verify in the running app

Tests can pass while the app is broken, so use the app itself.

1. Read the file for the feature you changed in `docs/features/`, if there is one. It says how to reach the feature and how to check it.
2. If `scripts/verify.sh` exists, run it and read the report it prints.
3. If the change is not covered by it, add a step that uses the new behavior from the outside: an API call, a click, a command. Prefer a step that would fail without the change.
4. If there is no `scripts/verify.sh`, write one: start everything with one command, fake outside services, use the main features, stop everything at the end, and save the proof to a file. Use a separate port and database for each project copy.
5. For a web page, open it in a browser and save a screenshot.
6. If the feature has no file in `docs/features/`, or the change altered how it is reached or used, write or update the file from what you just did. Follow `docs/features/README.md`.
7. Show Ahmet the proof: what you did, what happened, and what you did not check.

If it fails, find the cause in the code. Do not loosen the step.
