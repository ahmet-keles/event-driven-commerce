#!/usr/bin/env python3
"""Fail when a change adds a comment that does not give a reason.

Only new comments are checked. Allowed: `WHY: ...`, a link, API docs (Javadoc, /** */),
and tool directives. Test folders are skipped.
"""
import io
import re
import subprocess
import sys
import tokenize

ALLOW = re.compile(
    r"\b(WHY|SAFETY):|https?://\S+|noqa: *[A-Z]|type: ignore\[|"
    r"eslint-disable-next-line .* -- |ts-expect-error .{10}|SPDX|Copyright"
)
CLIKE = re.compile(
    r'"""(?:\\.|[^\\])*?"""|"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|`(?:\\.|[^`\\])*`|'
    r"(?P<c>//[^\n]*|/\*(?!\*).*?\*/)",
    re.S,
)
TYPES = ("*.java", "*.js", "*.jsx", "*.ts", "*.tsx", "*.py")


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout


def comments(path, text):
    if path.endswith(".py"):
        for t in tokenize.generate_tokens(io.StringIO(text).readline):
            if t.type == tokenize.COMMENT and not (t.start[0] == 1 and t.string.startswith("#!")):
                yield t.start[0], t.string
    else:
        for m in CLIKE.finditer(text):
            if m["c"]:
                yield text.count("\n", 0, m.start()) + 1, m["c"]


def added_lines(base):
    added, path = {}, None
    for line in git("diff", "-U0", "--no-color", "--diff-filter=AMR", base, "--", *TYPES).splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
        elif m := re.match(r"@@ -\S+ \+(\d+)(?:,(\d+))? @@", line):
            start, count = int(m[1]), int(m[2] or 1)
            added.setdefault(path, set()).update(range(start, start + count))
    for path in git("ls-files", "-o", "--exclude-standard", "--", *TYPES).splitlines():
        added[path] = None
    return added


def main():
    base = git("merge-base", "HEAD", sys.argv[1]).strip()
    bad = 0
    for path, lines in added_lines(base).items():
        if re.search(r"(^|/)(test|tests|__tests__)/|\.test\.[jt]sx?$", path):
            continue
        text, reason_ends = open(path, encoding="utf-8").read(), -1
        source = text.splitlines()
        for number, comment in comments(path, text):
            own_line = source[number - 1].lstrip().startswith(("//", "/*", "#"))
            if ALLOW.search(comment) or (own_line and reason_ends == number - 1):
                reason_ends = number + comment.count("\n")
            elif lines is None or number in lines:
                bad += 1
                print(f"{path}:{number}: this comment gives no reason. Delete it or make the code "
                      "clearer. If something outside your control forces this code, start with 'WHY:'.")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
