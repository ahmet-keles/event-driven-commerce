---
name: cleanup
description: Remove one old bad pattern before agents copy it again. Use for /cleanup, or about once a week.
---
# Clean up one pattern

Agents copy what they see, so old bad code spreads.

1. Look for one pattern to remove: entries in `src/test/archunit-frozen`, comments that no longer match the code, duplicated logic, dead code. List up to five with a count, and let Ahmet choose one.
2. Change nothing about behavior. If the code has no test, write one first that passes on the old code.
3. Remove that one pattern in one small pull request.
4. Then make it stay gone with `/make-rule`, or let the frozen list shrink.
