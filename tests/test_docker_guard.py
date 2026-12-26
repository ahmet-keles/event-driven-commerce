"""Contract tests for the scripts/docker_guard.py PreToolUse hook.

The guard reads the Claude Code hook JSON from stdin and decides by text
analysis alone, never by running docker. Allow means exit code 0 with no
JSON decision on stdout. Deny means exit code 0 with a hookSpecificOutput
JSON object on stdout whose permissionDecision is "deny" and whose
permissionDecisionReason is non-empty.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

GUARD = Path(__file__).resolve().parent.parent / "scripts" / "docker_guard.py"
SETUP = "/Users/ahmet/commerce-setup"
COMMERCE = "/Users/ahmet/event-driven-commerce"
NEUTRAL = "/tmp"


def run_guard(payload):
    return subprocess.run(
        [sys.executable, str(GUARD)],
        check=False,
        input=json.dumps(payload),
        env={**os.environ, "HOME": "/Users/ahmet"},
        capture_output=True,
        text=True,
        timeout=30,
    )


def run_command(command, cwd):
    return run_guard(
        {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}
    )


def assert_allowed(result):
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "", result.stdout


def assert_denied(result):
    assert result.returncode == 0, result.stderr
    decision = json.loads(result.stdout)["hookSpecificOutput"]
    assert decision["hookEventName"] == "PreToolUse"
    assert decision["permissionDecision"] == "deny"
    assert decision["permissionDecisionReason"].strip() != ""


def allows(command, cwd=SETUP):
    assert_allowed(run_command(command, cwd))


def denies(command, cwd=SETUP):
    assert_denied(run_command(command, cwd))


ALLOW_CASES = [
    pytest.param("ls", SETUP, id="no-docker-ls"),
    pytest.param("git status", SETUP, id="no-docker-git-status"),
    pytest.param("grep docker README.md", SETUP, id="docker-as-grep-pattern"),
    pytest.param("docker ps -a", SETUP, id="readonly-ps"),
    pytest.param("docker logs commerce-kafka", SETUP, id="readonly-logs"),
    pytest.param("docker inspect commerce-postgres", SETUP, id="readonly-inspect"),
    pytest.param("docker stats --no-stream", SETUP, id="readonly-stats"),
    pytest.param("docker version", SETUP, id="readonly-version"),
    pytest.param("docker info", SETUP, id="readonly-info"),
    pytest.param("docker images", SETUP, id="readonly-images"),
    pytest.param("docker volume ls", SETUP, id="readonly-volume-ls"),
    pytest.param("docker volume inspect x", SETUP, id="readonly-volume-inspect"),
    pytest.param("docker network ls", SETUP, id="readonly-network-ls"),
    pytest.param("docker compose ps", SETUP, id="readonly-compose-ps"),
    pytest.param("docker compose logs", SETUP, id="readonly-compose-logs"),
    pytest.param("docker compose config", SETUP, id="readonly-compose-config"),
    pytest.param("docker system df", SETUP, id="readonly-system-df"),
    pytest.param("docker top commerce-kafka", SETUP, id="readonly-top"),
    pytest.param("docker port commerce-kafka", SETUP, id="readonly-port"),
    pytest.param("docker volume rm commerce-check_pgdata", SETUP, id="volume-rm-unprotected"),
    pytest.param(
        "docker compose -p commerce-check -f compose.yaml -f /tmp/override.yaml up -d --wait",
        SETUP,
        id="compose-up-project-name-commerce-check",
    ),
    pytest.param(
        "docker compose -p commerce-check down -v",
        SETUP,
        id="compose-down-project-name-commerce-check",
    ),
    pytest.param("docker rm -f commerce-check-postgres", SETUP, id="rm-commerce-check-container"),
    pytest.param(
        "docker run --name commerce-check-kafka apache/kafka:4.0.0",
        SETUP,
        id="run-commerce-check-container",
    ),
    pytest.param("docker ps | grep commerce-postgres", SETUP, id="pipe-readonly-grep-name"),
    pytest.param("timeout 5 docker ps", NEUTRAL, id="timeout-wrapped-readonly-ps"),
]

DENY_CASES = [
    pytest.param("docker start commerce-kafka", SETUP, id="start-kafka"),
    pytest.param("docker stop commerce-postgres", SETUP, id="stop-postgres"),
    pytest.param("docker restart commerce-payment-service", SETUP, id="restart-payment-service"),
    pytest.param("docker rm -f commerce-inventory-postgres", SETUP, id="rm-inventory-postgres"),
    pytest.param("docker kill commerce-kafka", SETUP, id="kill-kafka"),
    pytest.param("docker rename commerce-postgres x", SETUP, id="rename-postgres"),
    pytest.param("docker update --memory 1g commerce-kafka", SETUP, id="update-kafka"),
    pytest.param("docker run --name commerce-postgres postgres:17", SETUP, id="run-reuses-protected-name"),
    pytest.param("docker pause commerce-kafka", SETUP, id="pause-kafka"),
    pytest.param("docker exec -it commerce-postgres psql -U commerce", SETUP, id="exec-postgres"),
    pytest.param("docker cp dump.sql commerce-postgres:/tmp/", SETUP, id="cp-into-postgres"),
    pytest.param(
        "docker cp commerce-postgres:/var/lib/postgresql/data ./steal",
        SETUP,
        id="cp-out-of-postgres",
    ),
    pytest.param("docker system prune -f", SETUP, id="system-prune"),
    pytest.param("docker volume prune", SETUP, id="volume-prune"),
    pytest.param("docker container prune", SETUP, id="container-prune"),
    pytest.param("docker network prune", SETUP, id="network-prune"),
    pytest.param("docker rm $(docker ps -aq)", SETUP, id="rm-all-via-substitution"),
    pytest.param("docker stop $(docker ps -q)", SETUP, id="stop-all-via-substitution"),
    pytest.param(
        "docker volume rm event-driven-commerce_postgres_data",
        SETUP,
        id="volume-rm-protected",
    ),
    pytest.param(
        "docker run -v event-driven-commerce_postgres_data:/data alpine sh",
        SETUP,
        id="run-mounts-protected-volume",
    ),
    pytest.param("docker compose up -d", SETUP, id="compose-up-setup-cwd"),
    pytest.param("docker compose down -v", COMMERCE, id="compose-down-commerce-cwd"),
    pytest.param(
        f"docker compose -f {COMMERCE}/compose.yaml down",
        NEUTRAL,
        id="compose-file-protected-any-cwd",
    ),
    pytest.param("docker-compose up", SETUP, id="hyphen-compose-up-setup-cwd"),
    pytest.param(
        f"docker compose --project-directory {SETUP} up",
        NEUTRAL,
        id="compose-project-directory-protected",
    ),
    pytest.param(
        "docker compose -p event-driven-commerce up -d --wait",
        NEUTRAL,
        id="compose-up-p-protected-project",
    ),
    pytest.param(
        "docker compose --project-name event-driven-commerce up -d --wait",
        NEUTRAL,
        id="compose-up-project-name-protected",
    ),
    pytest.param(
        "COMPOSE_PROJECT_NAME=event-driven-commerce docker compose up -d --wait",
        NEUTRAL,
        id="compose-up-env-protected-project",
    ),
    pytest.param("cd /tmp && docker stop commerce-kafka", SETUP, id="compound-cd-then-stop"),
    pytest.param("docker ps && docker rm commerce-postgres", SETUP, id="compound-ps-then-rm"),
    pytest.param("echo hi; docker compose down", SETUP, id="compound-echo-then-compose-down"),
    pytest.param("docker ps -aq | xargs docker rm -f", SETUP, id="xargs-rm-from-pipe"),
    pytest.param("docker ps -aq | xargs docker start", SETUP, id="xargs-start-from-pipe"),
    pytest.param("bash -c 'docker start commerce-postgres'", SETUP, id="bash-c-start-protected"),
    pytest.param("sh -c 'docker compose down -v'", SETUP, id="sh-c-compose-down-protected-cwd"),
    pytest.param(
        "for c in commerce-kafka; do docker start $c; done",
        SETUP,
        id="for-loop-start-via-variable",
    ),
    pytest.param("DOCKER stop commerce-kafka", SETUP, id="uppercase-docker-stop"),
    pytest.param(
        f"cd {COMMERCE} && docker compose up -d",
        NEUTRAL,
        id="cd-into-protected-then-compose-up",
    ),
    pytest.param(
        f"COMPOSE_FILE={COMMERCE}/compose.yaml docker compose up -d",
        NEUTRAL,
        id="compose-file-env-protected",
    ),
    pytest.param(
        "export COMPOSE_PROJECT_NAME=event-driven-commerce; docker compose up -d",
        NEUTRAL,
        id="export-protected-project-then-compose-up",
    ),
    pytest.param(
        "cd ~/event-driven-commerce && docker compose up -d",
        NEUTRAL,
        id="cd-tilde-protected-then-compose-up",
    ),
    pytest.param(
        "docker compose -f ~/event-driven-commerce/compose.yaml up -d",
        NEUTRAL,
        id="compose-file-tilde-protected",
    ),
    pytest.param("timeout 5 docker stop commerce-kafka", NEUTRAL, id="timeout-wrapped-stop"),
    pytest.param("eval docker stop commerce-kafka", NEUTRAL, id="eval-wrapped-stop"),
    pytest.param("sudo -u ahmet docker stop commerce-kafka", NEUTRAL, id="sudo-user-wrapped-stop"),
    pytest.param("env -i docker stop commerce-kafka", NEUTRAL, id="env-i-wrapped-stop"),
    pytest.param("docker some-plugin-cmd --nuke", SETUP, id="unknown-subcommand-fails-closed"),
    pytest.param(
        "docker rm -f 'commerce-postgres",
        SETUP,
        id="unbalanced-quotes-fail-closed",
    ),
]


@pytest.mark.parametrize(("command", "cwd"), ALLOW_CASES)
def test_allows(command, cwd):
    allows(command, cwd=cwd)


@pytest.mark.parametrize(("command", "cwd"), DENY_CASES)
def test_denies(command, cwd):
    denies(command, cwd=cwd)


def test_missing_command_is_allowed():
    assert_allowed(run_guard({"tool_name": "Bash", "tool_input": {}, "cwd": SETUP}))


def test_missing_tool_input_is_allowed():
    assert_allowed(run_guard({"tool_name": "Bash", "cwd": SETUP}))


def test_non_bash_tool_is_allowed():
    assert_allowed(
        run_guard(
            {
                "tool_name": "Read",
                "tool_input": {"file_path": f"{SETUP}/compose.yaml"},
                "cwd": SETUP,
            }
        )
    )
