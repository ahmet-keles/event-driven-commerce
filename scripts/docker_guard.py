#!/usr/bin/env python3
"""Claude Code PreToolUse hook that keeps Bash commands away from the commerce Docker stack.

It reads the hook JSON from stdin and judges the command text alone; it never runs
docker itself. An allowed command exits 0 with empty stdout. A blocked command exits 0
and prints hookSpecificOutput JSON with permissionDecision "deny" and a reason.
Docker invocations the guard cannot confidently classify are denied (fail closed);
commands that do not invoke docker are always allowed.

Known gaps, left open on purpose: a variable used as the command itself
(d=docker; $d stop ...) is expanded by bash, not by this guard; eval applied to a
quoted string (eval "docker stop ...") hides the command inside one token the same
way, and so does env -S "docker stop ..."; wrapper flags that change the working
directory (env --chdir <dir>, sudo -D <dir>) are stripped without being read, so a
compose command is judged against the hook's cwd even when such a flag points it at a
protected directory; other interpreters can still build docker calls at runtime
(python -c, perl -e, awk's system()); a script invoked by path can run docker from
inside; and aliases or shell functions defined in the user's interactive shell are
invisible here. The guard covers the direct forms a Bash tool call actually contains;
the docker socket itself stays unguarded.
"""

import json
import os
import re
import shlex
import sys

PROTECTED_CONTAINERS = {
    "commerce-postgres",
    "commerce-inventory-postgres",
    "commerce-payment-postgres",
    "commerce-kafka",
    "commerce-payment-service",
}
PROTECTED_VOLUME_PREFIX = "event-driven-commerce"
PROTECTED_COMPOSE_PROJECT = "event-driven-commerce"
PROTECTED_DIRS = ("/Users/ahmet/event-driven-commerce", "/Users/ahmet/commerce-setup")

READONLY_COMMANDS = {
    "ps", "logs", "inspect", "stats", "version", "info", "images",
    "top", "port", "diff", "events", "history", "search",
}
HARMLESS_COMMANDS = {"pull", "push", "build", "tag", "login", "logout"}
CONTAINER_MUTATIONS = {
    "start", "stop", "restart", "rm", "kill", "rename", "update", "run",
    "create", "pause", "unpause", "exec", "cp", "attach", "commit", "wait",
}
CONTAINER_READONLY = {"ls", "ps", "inspect", "logs", "stats", "top", "port", "diff"}
COMPOSE_READONLY = {"ps", "logs", "config", "ls", "version", "images", "top", "port", "events"}
COMPOSE_MUTATIONS = {
    "up", "down", "start", "stop", "restart", "rm", "kill", "create", "run", "exec",
    "pause", "unpause", "scale", "build", "pull", "push", "cp", "watch", "attach",
}
COMPOSE_VALUE_FLAGS = {
    "-p", "--project-name", "-f", "--file", "--project-directory",
    "--env-file", "--profile", "--progress", "--ansi", "--parallel",
}
COMPOSE_BOOL_FLAGS = {"--compatibility", "--dry-run", "--all-resources"}
SHELL_OPERATORS = set("();<>|&")
SHELL_KEYWORDS = {"if", "then", "elif", "else", "fi", "for", "while", "until", "do", "done"}
SHELL_INTERPRETERS = {"bash", "sh", "zsh", "dash", "ksh"}
WRAPPERS = {
    "sudo": ({"-u", "-g", "-p", "-h", "-C", "-D", "-R", "-T", "-U"}, 0),
    "env": ({"-u", "-C", "-S", "--unset", "--chdir", "--split-string"}, 0),
    "timeout": ({"-s", "-k", "--signal", "--kill-after"}, 1),
    "nice": ({"-n", "--adjustment"}, 0),
    "ionice": ({"-c", "-n", "-p", "--class", "--classdata", "--pid"}, 0),
    "stdbuf": ({"-i", "-o", "-e", "--input", "--output", "--error"}, 0),
    "caffeinate": ({"-t", "-w"}, 0),
    "setsid": (set(), 0),
    "nohup": (set(), 0),
    "command": (set(), 0),
    "exec": (set(), 0),
    "time": (set(), 0),
    "eval": (set(), 0),
}
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
DOCKER_WORD = re.compile(r"\bdocker\b", re.IGNORECASE)


def tokenize(line):
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    return list(lexer)


def split_segments(tokens):
    segments, current = [], []
    for token in tokens:
        if token and all(ch in SHELL_OPERATORS for ch in token):
            if current:
                segments.append(current)
            current = []
        else:
            current.append(token)
    if current:
        segments.append(current)
    return segments


def strip_wrapper_arguments(wrapper, rest):
    value_flags, operands = WRAPPERS[wrapper]
    while rest:
        first = rest[0]
        if first == "--":
            rest.pop(0)
            return rest
        if not first.startswith("-"):
            break
        rest.pop(0)
        if first in value_flags and rest:
            rest.pop(0)
    while operands > 0 and rest and not rest[0].startswith("-"):
        rest.pop(0)
        operands -= 1
    return rest


def strip_prefixes(tokens):
    env, rest = {}, list(tokens)
    while rest:
        first = rest[0]
        if ASSIGNMENT.match(first):
            name, _, value = first.partition("=")
            env[name] = value
            rest.pop(0)
            continue
        if first.lower() in SHELL_KEYWORDS:
            rest.pop(0)
            continue
        wrapper = os.path.basename(first).lower()
        if wrapper in WRAPPERS:
            rest.pop(0)
            rest = strip_wrapper_arguments(wrapper, rest)
            continue
        break
    return env, rest


def fail_closed(segment, detail):
    return (
        f"Blocked (fail closed): {shlex.join(segment)!r} — {detail}. "
        "This guard denies any docker command it cannot confidently classify, "
        "to protect the commerce containers and their data."
    )


def has_substitution(token):
    return "$" in token or "`" in token


def protected_container_in(token):
    for piece in re.split(r"[=:,]", token):
        if piece in PROTECTED_CONTAINERS:
            return piece
    return None


def judge_container_mutation(verb, args, segment):
    for token in args:
        if has_substitution(token):
            return fail_closed(
                segment,
                f"'docker {verb}' takes its targets from a shell substitution or variable, "
                "so the guard cannot tell whether a protected container would be hit",
            )
        name = protected_container_in(token)
        if name:
            return (
                f"Blocked: {shlex.join(segment)!r} — 'docker {verb}' targets the protected "
                f"container '{name}'. The commerce stack must stay untouched."
            )
        if PROTECTED_VOLUME_PREFIX in token:
            return (
                f"Blocked: {shlex.join(segment)!r} — 'docker {verb}' references "
                f"'{token}', which belongs to the protected "
                f"'{PROTECTED_VOLUME_PREFIX}' project data."
            )
    return None


def judge_volume(args, segment):
    if not args:
        return fail_closed(segment, "'docker volume' has no subcommand to classify")
    verb, rest = args[0], args[1:]
    if verb in {"ls", "list", "inspect"}:
        return None
    if verb == "prune":
        return (
            f"Blocked: {shlex.join(segment)!r} — 'docker volume prune' sweeps away unused "
            f"volumes, which can include '{PROTECTED_VOLUME_PREFIX}' data."
        )
    if verb in {"rm", "remove"}:
        for token in rest:
            if has_substitution(token):
                return fail_closed(
                    segment, "'docker volume rm' takes its targets from a shell substitution"
                )
            if token.startswith(PROTECTED_VOLUME_PREFIX):
                return (
                    f"Blocked: {shlex.join(segment)!r} — volume '{token}' holds protected "
                    f"'{PROTECTED_VOLUME_PREFIX}' data."
                )
        return None
    if verb == "create":
        for token in rest:
            if PROTECTED_VOLUME_PREFIX in token:
                return (
                    f"Blocked: {shlex.join(segment)!r} — creating a volume named like the "
                    f"protected '{PROTECTED_VOLUME_PREFIX}' volumes could shadow real data."
                )
        return None
    return fail_closed(segment, f"'docker volume {verb}' is not a subcommand this guard recognizes")


def judge_network(args, segment):
    if not args:
        return fail_closed(segment, "'docker network' has no subcommand to classify")
    if args[0] in {"ls", "list", "inspect"}:
        return None
    if args[0] == "prune":
        return (
            f"Blocked: {shlex.join(segment)!r} — 'docker network prune' sweeps away networks, "
            "including the one the commerce stack runs on."
        )
    return fail_closed(
        segment, f"'docker network {args[0]}' is not a subcommand this guard recognizes"
    )


def judge_system(args, segment):
    if not args:
        return fail_closed(segment, "'docker system' has no subcommand to classify")
    if args[0] in {"df", "events", "info"}:
        return None
    if args[0] == "prune":
        return (
            f"Blocked: {shlex.join(segment)!r} — 'docker system prune' sweeps away stopped "
            "containers, networks and volumes, which can include the commerce stack."
        )
    return fail_closed(
        segment, f"'docker system {args[0]}' is not a subcommand this guard recognizes"
    )


def judge_image(args, segment):
    if not args:
        return fail_closed(segment, "'docker image' has no subcommand to classify")
    if args[0] in {"ls", "list", "inspect", "history"}:
        return None
    if args[0] == "prune":
        return (
            f"Blocked: {shlex.join(segment)!r} — 'docker image prune' is a sweeping cleanup; "
            "the commerce stack's images must stay available."
        )
    return fail_closed(
        segment, f"'docker image {args[0]}' is not a subcommand this guard recognizes"
    )


def judge_container_group(args, segment):
    if not args:
        return fail_closed(segment, "'docker container' has no subcommand to classify")
    verb, rest = args[0], args[1:]
    if verb in CONTAINER_READONLY:
        return None
    if verb == "prune":
        return (
            f"Blocked: {shlex.join(segment)!r} — 'docker container prune' sweeps away stopped "
            "containers, which can include the commerce stack."
        )
    if verb in CONTAINER_MUTATIONS:
        return judge_container_mutation(verb, rest, segment)
    return fail_closed(
        segment, f"'docker container {verb}' is not a subcommand this guard recognizes"
    )


def absolute_path(path, cwd):
    expanded = os.path.expanduser(path)
    if os.path.isabs(expanded):
        return os.path.normpath(expanded)
    if not cwd:
        return None
    return os.path.normpath(os.path.join(cwd, expanded))


def compose_root(project_dir, first_file, cwd):
    if project_dir:
        return absolute_path(project_dir, cwd)
    if first_file:
        file_path = absolute_path(first_file, cwd)
        return None if file_path is None else os.path.dirname(file_path)
    return absolute_path(".", cwd) if cwd else None


def is_protected_dir(path):
    return any(path == base or path.startswith(base + "/") for base in PROTECTED_DIRS)


def judge_compose(args, env, cwd, segment):
    project_name = env.get("COMPOSE_PROJECT_NAME")
    project_dir = None
    first_file = None
    verb = None
    i = 0
    while i < len(args):
        arg = args[i]
        if not arg.startswith("-"):
            verb = arg
            break
        flag, sep, value = arg.partition("=")
        if flag in COMPOSE_BOOL_FLAGS:
            i += 1
            continue
        if flag not in COMPOSE_VALUE_FLAGS:
            return fail_closed(segment, f"compose flag '{flag}' is not one this guard can parse")
        if not sep:
            i += 1
            if i >= len(args):
                return fail_closed(segment, f"compose flag '{flag}' is missing its value")
            value = args[i]
        if flag in {"-p", "--project-name"}:
            project_name = value
        elif flag == "--project-directory":
            project_dir = value
        elif flag in {"-f", "--file"} and first_file is None:
            first_file = value
        i += 1
    if verb is None:
        return fail_closed(segment, "compose was invoked without a subcommand to classify")
    if verb in COMPOSE_READONLY:
        return None
    if verb not in COMPOSE_MUTATIONS:
        return fail_closed(
            segment, f"compose subcommand '{verb}' is not one this guard recognizes"
        )
    if project_name is not None:
        if project_name == PROTECTED_COMPOSE_PROJECT:
            return (
                f"Blocked: {shlex.join(segment)!r} — compose '{verb}' on the protected project "
                f"'{PROTECTED_COMPOSE_PROJECT}' would change the commerce stack."
            )
        return None
    if first_file is None and env.get("COMPOSE_FILE"):
        first_file = env["COMPOSE_FILE"].split(":")[0]
    root = compose_root(project_dir, first_file, cwd)
    if root is None:
        return fail_closed(segment, "the compose project directory cannot be resolved")
    if is_protected_dir(root):
        return (
            f"Blocked: {shlex.join(segment)!r} — compose '{verb}' resolves to the protected "
            f"project directory '{root}', so it would change the commerce stack."
        )
    return None


def judge_docker(args, env, cwd, segment, piped=False):
    if not args:
        return None
    sub, rest = args[0], args[1:]
    if sub.startswith("-"):
        return fail_closed(segment, f"docker global flag '{sub}' is not one this guard can parse")
    if sub in READONLY_COMMANDS or sub in HARMLESS_COMMANDS:
        return None
    if piped:
        return fail_closed(
            segment,
            f"'docker {sub}' gets its targets from stdin via xargs, "
            "so the guard cannot see which resources it would hit",
        )
    if sub == "compose":
        return judge_compose(rest, env, cwd, segment)
    if sub in CONTAINER_MUTATIONS:
        return judge_container_mutation(sub, rest, segment)
    if sub == "volume":
        return judge_volume(rest, segment)
    if sub == "network":
        return judge_network(rest, segment)
    if sub == "system":
        return judge_system(rest, segment)
    if sub == "image":
        return judge_image(rest, segment)
    if sub == "container":
        return judge_container_group(rest, segment)
    return fail_closed(segment, f"'docker {sub}' is not a subcommand this guard recognizes")


def judge_xargs(args, env, cwd, segment):
    for i, token in enumerate(args):
        name = os.path.basename(token).lower()
        if name in {"docker", "docker-compose"}:
            return judge_program(name, args[i:], env, cwd, segment, piped=True)
    return None


def judge_shell_string(args, cwd):
    i = 0
    while i < len(args):
        arg = args[i]
        if arg.startswith("-") and not arg.startswith("--") and "c" in arg[1:]:
            if i + 1 < len(args):
                return judge_command(args[i + 1], cwd)
            return None
        if not arg.startswith("-"):
            return None
        i += 1
    return None


def judge_program(head, rest, env, cwd, segment, piped=False):
    if head == "docker":
        return judge_docker(rest[1:], env, cwd, segment, piped)
    if head == "docker-compose":
        if piped:
            return fail_closed(
                segment, "docker-compose fed by xargs takes its targets from stdin"
            )
        return judge_compose(rest[1:], env, cwd, segment)
    if head == "xargs":
        return judge_xargs(rest[1:], env, cwd, segment)
    if head in SHELL_INTERPRETERS:
        return judge_shell_string(rest[1:], cwd)
    return None


def change_dir(args, cwd):
    targets = [arg for arg in args if not arg.startswith("-")]
    if not targets or has_substitution(targets[0]):
        return None
    return absolute_path(targets[0], cwd)


def judge_command(command, cwd):
    env = {}
    effective_cwd = cwd
    for line in command.splitlines():
        try:
            tokens = tokenize(line)
        except ValueError:
            if DOCKER_WORD.search(line):
                return (
                    f"Blocked (fail closed): {line.strip()!r} could not be parsed "
                    "(unbalanced quoting) and mentions docker, so the guard cannot rule out "
                    "damage to the protected commerce stack."
                )
            continue
        for segment in split_segments(tokens):
            segment_env, rest = strip_prefixes(segment)
            merged_env = {**env, **segment_env}
            if not rest:
                env.update(segment_env)
                continue
            head = os.path.basename(rest[0]).lower()
            if head == "export":
                env.update(segment_env)
                for token in rest[1:]:
                    if ASSIGNMENT.match(token):
                        name, _, value = token.partition("=")
                        env[name] = value
                continue
            if head == "cd":
                effective_cwd = change_dir(rest[1:], effective_cwd)
                continue
            reason = judge_program(head, rest, merged_env, effective_cwd, segment)
            if reason:
                return reason
    return None


def main():
    try:
        payload = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return 0
    if not isinstance(payload, dict) or payload.get("tool_name") != "Bash":
        return 0
    tool_input = payload.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str) or not command.strip():
        return 0
    reason = judge_command(command, payload.get("cwd") or "")
    if reason:
        print(json.dumps({
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }))
    return 0


if __name__ == "__main__":
    sys.exit(main())
