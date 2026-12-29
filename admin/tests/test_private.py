import json
import os
import re
import subprocess
import tomllib

import pytest
from conftest import API, PAGES, every_address
from stack import ROOT, docker

REQUIREMENTS = ROOT / "admin" / "requirements.txt"
PINNED = re.compile(
    r"([A-Za-z0-9][A-Za-z0-9._-]*)(\[[^\]]+\])?==[^\s;,*]+(\s*;[^\\]*?)?(\s+--hash=\S+)*"
)


@pytest.mark.parametrize(
    "headers",
    [
        {"Host": "evil.example"},
        {"Host": "evil.example:3001"},
        {"Host": "localhost.evil.example"},
        {"Host": "127.0.0.1.evil.example:3001"},
        {"Host": "admin:8000"},
        {"Host": "192.168.1.20:3001"},
        {"Host": "evil.example", "X-Forwarded-Host": "localhost"},
    ],
    ids=lambda headers: "+".join(headers.values()),
)
def test_foreign_host_is_refused_on_every_address(filled_shop, admin, headers):
    addresses = [*every_address(admin, filled_shop), "/no-such-page"]
    answers = {path: admin.request(path, headers=headers).status for path in addresses}
    assert answers == dict.fromkeys(addresses, 400)


@pytest.mark.parametrize("host", ["localhost", "localhost:3001", "127.0.0.1", "127.0.0.1:9999"])
def test_local_host_names_work_with_any_port(filled_shop, admin, host):
    addresses = every_address(admin, filled_shop)
    answers = {path: admin.request(path, headers={"Host": host}).status for path in addresses}
    assert answers == dict.fromkeys(addresses, 200)


@pytest.mark.parametrize(("chosen", "expected"), [(None, "3001"), ("4567", "4567")])
def test_published_port_is_local_and_follows_admin_port(chosen, expected):
    environment = {k: v for k, v in os.environ.items() if k not in ("ADMIN_PORT", "COMPOSE_FILE")}
    if chosen:
        environment["ADMIN_PORT"] = chosen
    config = subprocess.run(
        ["docker", "compose", "--env-file", os.devnull, "config", "--format", "json"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert config.returncode == 0, config.stderr
    services = json.loads(config.stdout)["services"]
    assert "admin" in services, "the Compose configuration has no service admin"
    ports = [
        (port.get("host_ip"), port["published"], port["target"])
        for port in services["admin"]["ports"]
    ]
    assert ports == [("127.0.0.1", expected, 8000)]


def test_other_ports_show_no_admin_data(stack, filled_shop, admin):
    addresses = [*PAGES, *API][1:]
    assert all(admin.request(path).status == 200 for path in addresses)
    addresses += ["/admin", "/admin/", "/api/admin", "/api/admin/orders", "/api/admin/stock"]
    listed = docker(
        "ps",
        "--filter",
        f"label=com.docker.compose.project={stack.project}",
        "--format",
        '{{.Label "com.docker.compose.service"}}',
    ).stdout.split()
    sites = [
        stack.site(service, int(port.removesuffix("/tcp")))
        for service in ("order-service", "storefront")
        if service in listed
        for port in stack.addresses(service)
    ]
    assert sites, "order-service publishes no port"
    for site in sites:
        for path in addresses:
            answer = site.request(path)
            assert 400 <= answer.status < 500, f"{site.url}{path} answered {answer.status}"
            assert filled_shop.tag not in answer.text
        assert "Dead letters" not in site.request("/").text


def test_readme_says_it_is_private_and_what_a_real_shop_must_add():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "localhost:3001" in readme, "the README does not name the admin page"
    parts = re.split(r"(?m)^#{1,6} ", readme)
    about = "\n".join(part for part in parts if "3001" in part)
    assert "127.0.0.1" in about
    assert re.search(r"\b(log ?in|sign[- ]in|password|authentication)\b", about, re.IGNORECASE)


def test_every_requirement_is_pinned():
    assert REQUIREMENTS.is_file(), "admin/requirements.txt does not exist"
    text = REQUIREMENTS.read_text(encoding="utf-8").replace("\\\n", " ")
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line and not line.startswith("#")]
    assert [line for line in lines if not PINNED.fullmatch(line)] == []
    names = {re.match(r"[A-Za-z0-9._-]+", line)[0].lower() for line in lines}
    assert {"flask", "gunicorn"} <= names


def test_web_packages_stay_out_of_the_shared_project():
    assert REQUIREMENTS.is_file(), "admin/requirements.txt does not exist"
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    assert {"flask", "gunicorn"}.isdisjoint(package["name"] for package in lock["package"])
    project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert not re.search(r"\b(flask|gunicorn)\b", project, re.IGNORECASE)
