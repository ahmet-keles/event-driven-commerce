import os
import shutil
import subprocess
from pathlib import Path

import pytest

CHECK = Path(__file__).resolve().parent.parent / "scripts" / "check.sh"
SERVICES = ["one", "two"]
MVNW = """#!/bin/sh
service=$(basename "$PWD")
echo "$service" >> "$STUB_DIR/ran"
[ ! -e "$STUB_DIR/fail-$service" ]
"""


class Project:
    def __init__(self, root):
        self.repo = root / "repo"
        self.state = root / "state"
        self.stub = root / "stub"
        for folder in (self.repo / "scripts", self.state, self.stub):
            folder.mkdir(parents=True)
        shutil.copy(CHECK, self.repo / "scripts" / "check.sh")
        for name in SERVICES:
            service = self.service(name)
            (service / "src").mkdir(parents=True)
            (service / "docs").mkdir()
            (service / "pom.xml").write_text("<project/>\n")
            (service / "src" / "App.java").write_text("class App {}\n")
            (service / "src" / "Other.java").write_text("class Other {}\n")
            (service / "docs" / "notes.md").write_text("notes\n")
            (service / "mvnw").write_text(MVNW)
            (service / "mvnw").chmod(0o755)
        for command in (["git", "init", "-q"], ["git", "add", "."]):
            subprocess.run(command, cwd=self.repo, env=self.env(), check=True, timeout=30)

    def service(self, name):
        return self.repo / "services" / name

    def env(self):
        clean = {
            key: value
            for key, value in os.environ.items()
            if key != "CHECK_STATE" and not key.startswith("GIT_")
        }
        return {
            **clean,
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1",
            "STUB_DIR": str(self.stub),
        }

    def check(self, use_state=True):
        ran = self.stub / "ran"
        ran.write_text("")
        state = {"CHECK_STATE": str(self.state)} if use_state else {}
        result = subprocess.run(
            ["bash", "scripts/check.sh"],
            cwd=self.repo,
            env={**self.env(), **state},
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        print(result.stdout, result.stderr)
        return result.returncode, ran.read_text().split()


@pytest.fixture
def project(tmp_path):
    project = Project(tmp_path)
    assert project.check() == (0, SERVICES)
    return project


def edit_tracked(service):
    (service / "src" / "App.java").write_text("class App { int changed; }\n")


def add_untracked(service):
    (service / "src" / "New.java").write_text("class New {}\n")


def rename_tracked(service):
    (service / "src" / "App.java").rename(service / "src" / "Renamed.java")


def delete_tracked(service):
    (service / "src" / "App.java").unlink()


def test_no_change_skips_every_service(project):
    assert project.check() == (0, [])


@pytest.mark.parametrize("name", SERVICES)
@pytest.mark.parametrize("change", [edit_tracked, add_untracked, rename_tracked, delete_tracked])
def test_change_reruns_only_that_service(project, change, name):
    change(project.service(name))
    assert project.check() == (0, [name])


def test_nested_markdown_edit_skips_every_service(project):
    (project.service("one") / "docs" / "notes.md").write_text("changed\n")
    assert project.check() == (0, [])


def test_passing_rerun_is_skipped_next_time(project):
    edit_tracked(project.service("one"))
    assert project.check() == (0, ["one"])
    assert project.check() == (0, [])


def test_failed_service_runs_again_without_a_change(project):
    edit_tracked(project.service("two"))
    (project.stub / "fail-two").touch()
    for _ in range(2):
        code, ran = project.check()
        assert ran == ["two"]
        assert code != 0


def test_without_state_every_service_runs_every_time(project):
    for _ in range(2):
        assert project.check(use_state=False) == (0, SERVICES)
