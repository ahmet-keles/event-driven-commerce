---
name: make-rule
description: Turn a mistake that happened twice into an automatic check. Use for /make-rule or "stop doing this".
---
# Make a rule

1. State the mistake in one sentence and show both places it happened. If it happened once, a normal regression test is enough, so stop there.
2. Pick the strongest option that fits: make the mistake impossible in the code's design, then types or a database constraint, then a test, then a lint rule. A line in CLAUDE.md is the last choice because it can be missed.
3. The failure message must say what to do instead.
4. Prove it: show the check failing on the old mistake, then passing on the fix.

`scripts/check.sh` and the hooks are locked for Claude. If the rule needs a change there, show Ahmet the exact lines to add.
