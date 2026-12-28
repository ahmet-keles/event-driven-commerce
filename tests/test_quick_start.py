import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "verify-quick-start.sh"
STEPS = [
    "clone",
    "start",
    "load-products",
    "place-order",
    "check-order",
    "dead-letters",
    "stop",
    "change-ports",
    "wipe-data",
    "wipe-everything",
]
TRICKY = r"""ORDER_ID=$(curl -fsS "http://localhost:8080/api/orders" \
  | sed -E 's/.*"id":"([^"]+)".*/\1/')
echo "$ORDER_ID" 'single $quotes' "back\\slash" `date` && true || false
cat > .env <<'END'
KAFKA_PORT=39092 # ${NOT_A_VARIABLE} <!-- step: stop -->
	tab, é, * ? ! ~ %s %%

END
"""


def step(name, block=None):
    return f"<!-- step: {name} -->\n```bash\n{block or f'echo {name}\n'}```\n"


def guide_of(names=STEPS, **blocks):
    return "\n".join(step(name, blocks.get(name.replace("-", "_"))) for name in names)


@pytest.fixture
def run(tmp_path):
    def call(text, *options):
        guide = tmp_path / "guide.md"
        if text is not None:
            guide.write_text(text, encoding="utf-8")
        result = subprocess.run(
            ["bash", str(SCRIPT), *(options or ["--check-guide"]), str(guide)],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        print(result.stdout, result.stderr)
        return result

    return call


def assert_refused(result, *reasons):
    assert result.returncode != 0
    for reason in reasons:
        assert reason in result.stderr


def test_valid_guide_passes(run):
    assert run(guide_of()).returncode == 0


def test_prose_and_other_blocks_are_ignored(run):
    extra = (
        "# Title\n\nText with `code` and <!-- a comment -->.\n\n"
        "```text\n<!-- step: unknown -->\nCONFIRMED\n```\n\n"
        "```json\n{}\n```\n\n~~~\nno language\n~~~\n\n"
    )
    assert run(extra + guide_of() + extra).returncode == 0


def test_blank_line_between_marker_and_block_is_fine(run):
    assert run(guide_of().replace("-->\n", "-->\n\n")).returncode == 0


def test_missing_guide_is_refused(run):
    assert_refused(run(None), "guide.md", "No such file")


def test_block_without_marker_is_refused(run):
    assert_refused(run("```bash\necho hidden\n```\n" + guide_of()), "line 1:", "no step marker")


@pytest.mark.parametrize(
    "after", ["", "Some text.\n", "```text\necho stop\n```\n", "<!-- step: stop -->\n"]
)
def test_marker_without_bash_block_is_refused(run, after):
    text = guide_of(STEPS[:6]) + "<!-- step: stop -->\n" + after
    line = text.splitlines().index("<!-- step: stop -->") + 1
    assert_refused(run(text), f"line {line}:", "no bash block follows", "'stop'")


@pytest.mark.parametrize("name", STEPS)
def test_missing_step_is_refused(run, name):
    names = [other for other in STEPS if other != name]
    assert_refused(run(guide_of(names)), f"'{name}' is missing")


def test_duplicate_step_is_refused(run):
    text = guide_of() + step("start")
    line = len(text.splitlines()) - 3
    assert_refused(run(text), f"line {line}:", "'start' is there twice")


def test_unknown_step_is_refused(run):
    assert_refused(run(step("strat") + guide_of()), "line 1:", "unknown step 'strat'")


def test_wrong_order_is_refused(run):
    names = ["clone", "load-products", "start", *STEPS[3:]]
    assert_refused(run(guide_of(names)), "wrong order", "'load-products'", "'start'")


@pytest.mark.parametrize("block", ["\n", "  \n\n", "# only a comment\n"])
def test_empty_block_is_refused(run, block):
    assert_refused(run(guide_of(stop=block)), "'stop' is empty")


@pytest.mark.parametrize("language", ["bash", "text"])
def test_unclosed_block_is_refused(run, language):
    marker = "<!-- step: wipe-everything -->\n" if language == "bash" else ""
    names = STEPS[:-1] if language == "bash" else STEPS
    text = guide_of(names) + f"{marker}```{language}\necho open\n"
    line = len(text.splitlines()) - 1
    assert_refused(run(text), f"line {line}:", "never closed")


def test_commands_come_out_unchanged(run):
    result = run(guide_of(place_order=TRICKY), "--print-step", "place-order")
    assert result.returncode == 0
    assert result.stdout == TRICKY


def test_each_step_prints_its_own_commands(run):
    for name in STEPS:
        assert run(guide_of(), "--print-step", name).stdout == f"echo {name}\n"
