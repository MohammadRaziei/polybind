"""``connective deps add`` and ``deps remove`` (spec 17)."""

from __future__ import annotations

import pytest

from connective.cli import main
from connective.config import load_config

BASE = """[project]
name = "demo"   # keep

[tool.connective]
schema = 1

# about the first one
[tool.connective.deps.first]
targets = [
    "first::first",
]
python.package = "first"

# about pytest
[tool.pytest.ini_options]
addopts = "-q"
"""


@pytest.fixture
def project(tmp_path):
    (tmp_path / "pyproject.toml").write_bytes(BASE.encode())
    return tmp_path


def run(project, *args):
    return main(["deps", args[0], *args[1:], "--root", str(project)])


def text(project):
    return (project / "pyproject.toml").read_bytes().decode()


def test_add_then_remove_gives_the_file_back(project):
    assert run(project, "add", "httpp", "--target", "httpp::core", "--version", "~=0.12.0",
               "--git", "https://example.com/h.git", "--runtime") == 0
    dep = load_config(project).data["deps"]["httpp"]
    assert dep["targets"] == ["httpp::core"] and dep["runtime"] is True and dep["fetch"]["url"].endswith("h.git")
    assert text(project).index("deps.httpp") < text(project).index("# about pytest")
    assert run(project, "remove", "httpp") == 0
    assert text(project) == BASE


def test_line_endings_stay(project):
    (project / "pyproject.toml").write_bytes(BASE.replace("\n", "\r\n").encode())
    run(project, "add", "x", "--target", "x::x")
    assert "\n" not in text(project).replace("\r\n", "")


@pytest.mark.parametrize("args", [
    ("add", "first", "--target", "a::b"),       # already there
    ("add", "x"),                                # no target
    ("add", "x", "--target", "x::x", "--no-python"),  # no provider
    ("add", "x", "--target", "x::x", "--version", "nonsense"),
    ("remove", "absent"),
])
def test_a_refused_command_writes_nothing(project, args):
    assert run(project, *args) == 2
    assert text(project) == BASE


def test_dry_run_writes_nothing(project):
    assert run(project, "add", "x", "--target", "x::x", "--dry-run") == 0
    assert run(project, "remove", "first", "--dry-run") == 0
    assert text(project) == BASE


def test_groups_and_connective_toml(tmp_path):
    (tmp_path / "connective.toml").write_text("schema = 1\n")
    assert run(tmp_path, "add", "x", "--target", "x::x", "--group", "gpu") == 0
    assert "x" in load_config(tmp_path).data["optional-deps"]["gpu"]
    assert run(tmp_path, "remove", "x", "--group", "gpu") == 0
    assert (tmp_path / "connective.toml").read_text() == "schema = 1\n"
