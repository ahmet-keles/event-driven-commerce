---
name: build
description: Build a change from start to finish with a task file, tests Ahmet approves, a builder agent and a separate checker agent. Use for /build <what>, or /build continue to pick up an open task.
---
# Build

You plan, hand out work and report. You never write the code or the tests yourself. Use short, plain words with Ahmet.

## Continue
For `/build continue`, read the task files in `.tasks/` whose status is `open`.
- None: say so and stop. More than one: ask which.
- Before the next step, check what is true now: branch, `git status`, and whether the last step really happened. The file can be out of date.
- Say in three lines where the task stands, then go on.

## 1. Decide
1. Read the code first, so you only ask what you can't find out.
2. Ask every question in one message. For each, give the choices, what each one costs, and your pick.
3. If the current branch is `main` or already merged, make a new branch from `origin/main`.
4. Write `.tasks/<short-name>.md` as shown below and show Ahmet Goal, Must not change and Done when. Wait for his yes.

## 2. Tests
1. A builder agent writes only the tests. They must fail for the right reason.
2. Show Ahmet a short table: the case, and what should happen. Include what must be refused and what must still work.
3. Wait for his yes. After it, nobody changes these tests without asking him.

## 3. Build
Give the builder the task file and the files it may change, not this chat. For parts that share no files, use one builder each, at most 3. Otherwise use one.

## 4. Check
A different agent, which did not build anything, gets the task file and the change. It edits nothing. It must:
- judge every line of Done when: pass, fail or not checked, with the command and its output
- try to break the change
- drop any finding it can't show by running something
- write down which version it checked: `git rev-parse --short HEAD` and `git diff | shasum`. If the code changes later, check again.

Changes to app behavior also need the `verify` skill.

If something fails, send back only the failing part, with the evidence. Leave the parts that passed alone.

## 5. Stop
End with exactly one of these words:
- **DONE**: every line of Done when passed.
- **BLOCKED**: it needs a decision or something only Ahmet can do. Say what.
- **OUT OF TRIES**: 3 rounds of fixing did not solve it. Say what was tried and what you would question next. Do not start a fourth.

Then give one line for each Done when, what was not checked, what changed, why this way, and one alternative you rejected. Set the status in the task file. Do not commit, push or merge unless Ahmet asks.

## Always
- Update the task file after every step, before you start the next one.
- If the plan turns out wrong, change the plan. If Goal, Must not change or Done when would have to change, stop and ask.
- If a command that changes something outside the code ends without a clear answer, look whether it worked before trying again.
- If a hook or a permission blocks you, do not look for a way around it. Say so.
- Use Docker only through a separate project with its own names, ports and network, as `scripts/verify.sh` does.

## Task file
```
# <name>
Status: open
Branch: <branch>

## Goal
<one sentence>
## Must not change
## Done when
- [ ] <something a command can prove>

## Decided
<Ahmet's answers>
## Tried and ruled out
<idea, and the evidence against it>
## Now
Step: <1-5>, round <0-3>
Next: <one line>
Not checked yet:
```
