"""connective_python_setup() and connective_python_requires(), in an environment without connective. No network."""

from __future__ import annotations

import os
import shutil
import subprocess
import venv
from pathlib import Path

import pytest

RESOLVER = Path(__file__).resolve().parents[1] / "connective" / "cmake" / "ConnectiveDeps.cmake"
NOWHERE = "connective-test-no-such-package"


@pytest.fixture(scope="module")
def python(tmp_path_factory):
    """An interpreter that has pip and nothing else, so no connective."""
    directory = tmp_path_factory.mktemp("venv")
    venv.create(directory, with_pip=True)
    return (directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")).as_posix()


def run_cmake(tmp_path, body, requires='"pip"', project="", tail=""):
    cmake = shutil.which("cmake")
    if cmake is None:
        pytest.skip("cmake is not installed")
    (tmp_path / "pyproject.toml").write_text(
        f'[build-system]\nrequires = [{requires}]\n[project]\nname = "p"\nversion = "1"\n{project}\n'
        f'[project.optional-dependencies]\ntest = ["{NOWHERE}"]\nall = ["p[test]"]\n'
        '[dependency-groups]\nbase = ["pip>=1"]\ndev = [{include-group = "base"}, "pip>=100000"]\n' + tail
    )
    script = tmp_path / "run.cmake"
    script.write_text(f'include("{RESOLVER.as_posix()}")\n{body}\n')
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env.update(PIP_NO_INDEX="1", UV_OFFLINE="1", UV_CACHE_DIR=str(tmp_path / "uv-cache"))  # nothing from a cache either
    done = subprocess.run([cmake, "-P", str(script)], cwd=tmp_path, env=env, capture_output=True, text=True, check=False)
    return done.returncode, " ".join((done.stdout + done.stderr).split())  # CMake wraps long messages


def setup(tmp_path, python, extra=""):
    return f'connective_python_setup(ROOT "{tmp_path.as_posix()}" PYTHON "{python}" {extra})'


def test_the_environment_has_no_connective(python):
    assert subprocess.run([python, "-I", "-c", "import connective"], capture_output=True, check=False).returncode != 0


def test_satisfied_requirements_install_nothing(tmp_path, python):
    code, output = run_cmake(tmp_path, setup(tmp_path, python, "POST_INSTALL no_such_module"))
    assert code == 0, output
    assert "installing" not in output


def test_connective_is_a_requirement_like_the_others(tmp_path, python):
    code, output = run_cmake(tmp_path, setup(tmp_path, python), requires='"connective>=0.14.0"')
    assert code != 0
    assert "could not install: connective>=0.14.0" in output
    assert "virtual environment" in output


@pytest.mark.parametrize("selection", ["EXTRAS test", "EXTRAS all"])
def test_an_extra_is_installed_also_through_the_project_itself(tmp_path, python, selection):
    code, output = run_cmake(tmp_path, setup(tmp_path, python, selection))
    assert code != 0
    assert NOWHERE in output


def test_groups_follow_include_group_and_versions_count(tmp_path, python):
    code, output = run_cmake(tmp_path, setup(tmp_path, python, "GROUPS dev"))
    assert code != 0
    assert "could not install: pip>=100000" in output


def test_offline_only_reports(tmp_path, python):
    code, output = run_cmake(tmp_path, "set(CONNECTIVE_DEPS_OFFLINE ON)\n" + setup(tmp_path, python, "EXTRAS test"))
    assert code == 0, output
    assert "offline, not installed: " + NOWHERE in output


def test_requires_takes_requirements(tmp_path, python):
    code, output = run_cmake(tmp_path, f'connective_python_requires(pip {NOWHERE} PYTHON "{python}")')
    assert code != 0
    assert "could not install: " + NOWHERE in output


def test_nothing_happens_under_pip_install(tmp_path, python):
    code, output = run_cmake(tmp_path, "set(SKBUILD ON)\n" + setup(tmp_path, python, "EXTRAS test"))
    assert code == 0, output


@pytest.mark.parametrize(
    ("toml", "selection"),
    [
        ('[tool.connective.deps.x]\nversion-spec = ">=2"\npython.package = "{name}"\n', ""),
        ('[tool.connective.deps.gui.x]\npython.package = "{name}"\n', "EXTRAS gui"),
    ],
)
def test_the_wheels_of_native_dependencies_are_installed(tmp_path, python, toml, selection):
    code, output = run_cmake(tmp_path, setup(tmp_path, python, selection), tail=toml.format(name=NOWHERE))
    assert code != 0
    assert "could not install: " + NOWHERE in output


def test_the_runtime_dependencies_are_installed(tmp_path, python):
    code, output = run_cmake(tmp_path, setup(tmp_path, python), project=f'dependencies = ["{NOWHERE}"]')
    assert code != 0
    assert "could not install: " + NOWHERE in output
