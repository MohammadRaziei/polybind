from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest

from connective.build import installed


def run(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "connective", *args], cwd=cwd, capture_output=True, text=True)


def cpp(root: Path, result: str = "true", install: bool = True) -> None:
    lists = ('cmake_minimum_required(VERSION 3.20)\nproject(demo VERSION 1.2.0 LANGUAGES NONE)\nenable_testing()\n'
             f'add_test(NAME unit COMMAND "${{CMAKE_COMMAND}}" -E {result})\n')
    if install:
        lists += 'install(FILES CMakeLists.txt DESTINATION share)\n'
    (root / "CMakeLists.txt").write_text(lists)


needs_cmake = pytest.mark.skipif(shutil.which("cmake") is None, reason="needs cmake")


@needs_cmake
def test_test_reports_the_result_and_filters(tmp_path: Path) -> None:
    cpp(tmp_path, "false")
    assert run(tmp_path, "test", "cpp").returncode == 1
    cpp(tmp_path)
    assert run(tmp_path, "test", "cpp", "-k", "unit", "--", "-V").returncode == 0
    assert run(tmp_path, "test", "cpp", "-k", "nothing").returncode == 1


@needs_cmake
@pytest.mark.parametrize("fmt", ["zip", "tar.gz"])
def test_dist_packs_what_was_installed(tmp_path: Path, fmt: str) -> None:
    cpp(tmp_path)
    out = run(tmp_path, "dist", "cpp", "--dist-format", fmt)
    assert out.returncode == 0, out.stdout + out.stderr
    [archive] = (tmp_path / "dist").iterdir()
    assert archive.name.startswith("demo-1.2.0-") and archive.name.endswith(fmt)
    if fmt == "zip":
        names = zipfile.ZipFile(archive).namelist()
    else:
        with tarfile.open(archive) as handle:
            names = handle.getnames()
    assert "demo-1.2.0/share/CMakeLists.txt" in names


@needs_cmake
@pytest.mark.parametrize("result,install", [("false", True), ("true", False)])
def test_a_failed_dist_leaves_nothing(tmp_path: Path, result: str, install: bool) -> None:
    cpp(tmp_path, result, install)
    assert run(tmp_path, "dist", "cpp").returncode != 0
    assert not (tmp_path / "dist").exists()


def test_dist_needs_only_known_steps(tmp_path: Path) -> None:
    (tmp_path / "connective.toml").write_text('[dist]\nneeds = ["publish"]\n')
    out = run(tmp_path, "dist")
    assert out.returncode == 2 and "may list only" in out.stderr


@pytest.mark.skipif(not all(map(installed, ("build", "hatchling"))), reason="needs build, hatchling")
def test_dist_tests_the_wheel_it_ships(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "demo"\nversion = "1.0.0"\n')
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "__init__.py").write_text("VALUE = 1\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_demo.py").write_text(
        "import demo\n\ndef test_installed():\n    assert demo.VALUE == 1 and 'site-packages' in demo.__file__\n")
    out = run(tmp_path, "dist", "python", "--no-isolation", "--no-repair")
    assert out.returncode == 0, out.stdout + out.stderr
    assert list((tmp_path / "dist").glob("demo-1.0.0-*.whl"))


@needs_cmake
def test_hooks_settings_and_arguments_apply(tmp_path: Path) -> None:
    cpp(tmp_path)
    (tmp_path / "connective.toml").write_text(
        '[build]\nenvironment = { DEMO = "1" }\n'
        '[build.cpp]\nbefore-build = "echo built > built.txt"\nbuild-dir = "out"\n'
        '[test.cpp]\nbefore-test = "echo tested > tested.txt"\ntest-args = ["-V"]\n')
    out = run(tmp_path, "test", "cpp")
    assert out.returncode == 0, out.stdout + out.stderr
    assert (tmp_path / "built.txt").is_file() and (tmp_path / "tested.txt").is_file()
    assert (tmp_path / "out" / "CMakeCache.txt").is_file() and "-V" in out.stdout
    assert run(tmp_path, "dist", "cpp").returncode == 0


@needs_cmake
def test_a_test_command_replaces_ctest(tmp_path: Path) -> None:
    cpp(tmp_path, "false")
    (tmp_path / "connective.toml").write_text('[test.cpp]\ntest-command = "echo mine"\n')
    out = run(tmp_path, "test", "cpp")
    assert out.returncode == 0 and "mine" in out.stdout
    assert run(tmp_path, "test", "cpp", "-k", "x").returncode == 1


@needs_cmake
def test_a_cmake_file_without_tests_is_skipped_unless_asked_for(tmp_path: Path) -> None:
    (tmp_path / "CMakeLists.txt").write_text("this is not even valid CMake(\n")
    out = run(tmp_path, "test")
    assert out.returncode == 0 and "cpp: skipped" in out.stdout
    assert run(tmp_path, "test", "cpp").returncode == 1


@pytest.mark.parametrize("text", ['[test.cpp]\ntest-command = "a"\ntest-args = []\n', '[test]\ntargets = ["rust"]\n',
                                  '[build.cpp]\nbefore-biuld = "x"\n'])
def test_wrong_settings_are_refused(tmp_path: Path, text: str) -> None:
    (tmp_path / "connective.toml").write_text(text)
    assert run(tmp_path, "test").returncode == 2


def test_jobs_reach_the_build_and_ctest(tmp_path: Path) -> None:
    cpp(tmp_path)
    out = run(tmp_path, "test", "cpp", "-j", "3", "--dry-run")
    assert "--parallel 3" in out.stdout and "-j 3" in out.stdout
    assert run(tmp_path, "build", "cpp", "-j", "x", "--dry-run").returncode == 2
    assert f"--parallel {os.cpu_count()}" in run(tmp_path, "build", "cpp", "-j", "0", "--dry-run").stdout
    assert "--parallel" not in run(tmp_path, "build", "cpp", "--dry-run").stdout


def test_dry_run_claims_no_result(tmp_path: Path) -> None:
    cpp(tmp_path)
    (tmp_path / "connective.toml").write_text('[test.cpp]\ntest-command = "echo mine"\n')
    assert "passed" not in run(tmp_path, "test", "cpp", "--dry-run").stdout
