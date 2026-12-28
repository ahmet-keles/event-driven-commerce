import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FILES = ["compose.yaml", "compose.override.yaml"]


@pytest.fixture(params=[[], ["-f", "compose.yaml"]], ids=["both-files", "compose-yaml-alone"])
def kafka(request, tmp_path):
    for name in FILES:
        shutil.copy(ROOT / name, tmp_path / name)
    environment = {
        key: value
        for key, value in os.environ.items()
        if key != "KAFKA_PORT" and not key.startswith("COMPOSE_")
    }

    def read(env_file=None):
        if env_file is not None:
            (tmp_path / ".env").write_text(env_file, encoding="utf-8")
        result = subprocess.run(
            ["docker", "compose", *request.param, "config", "--format", "json"],
            cwd=tmp_path,
            env=environment,
            check=False,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)["services"]["kafka"]

    return read


def assert_port(kafka, port):
    [published] = kafka["ports"]
    assert published["host_ip"] == "127.0.0.1"
    assert published["published"] == port
    assert published["target"] == 29092
    environment = kafka["environment"]
    assert "EXTERNAL://:29092" in environment["KAFKA_LISTENERS"].split(",")
    assert environment["KAFKA_ADVERTISED_LISTENERS"].split(",") == [
        "PLAINTEXT://kafka:9092",
        f"EXTERNAL://localhost:{port}",
    ]


def test_default_port_without_env_file(kafka):
    assert_port(kafka(), "29092")


def test_port_from_env_file(kafka):
    assert_port(kafka("KAFKA_PORT=39092\n"), "39092")
