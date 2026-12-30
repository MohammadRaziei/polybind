"""``connective init``: adopting connective in an existing project."""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from connective.cli import main
from connective.config import read_toml
from connective.errors import ConnectiveError
from connective.repair import runtime_libraries

HEADER = "#define DEMO_VERSION_MAJOR 1\n#define DEMO_VERSION_MINOR 2\n#define DEMO_VERSION_PATCH 3\n"
BUILD = '[build-system]\nrequires = ["scikit-build-core"]\nbuild-backend = "scikit_build_core.build"\n\n'
PROJECT = '[project]\nname = "demo"\n'


def _project(root: Path, pyproject: str = BUILD + PROJECT, header: bool = True) -> Path:
    (root / "pyproject.toml").write_bytes(pyproject.encode())
    if header:
        (root / "include").mkdir()
        (root / "include" / "version.hpp").write_text(HEADER)
    return root


def _init(root: Path, *options: str) -> int:
    return main(["init", "--root", str(root), *options])


def test_adds_everything_and_the_second_run_adds_nothing(tmp_path: Path) -> None:
    assert _init(_project(tmp_path)) == 0
    first = (tmp_path / "pyproject.toml").read_bytes()
    data = read_toml(tmp_path / "pyproject.toml")
    assert data["build-system"]["requires"][1].startswith("connective>=")
    assert data["project"]["dynamic"] == ["version"]
    assert data["tool"]["dynamic-metadata"] == [{"provider": "connective.metadata"}]
    assert data["tool"]["connective"] == {"schema": 1, "vendor": {"path": "cmake/vendor", "modules": ["deps", "dispatch", "nanobind"]}}
    assert data["tool"]["cibuildwheel"]["repair-wheel-command"] == "connective repair -w {dest_dir} {wheel}"
    assert "connective[repair]>=" in data["tool"]["cibuildwheel"]["before-build"]
    assert b"# [tool.connective.deps.mylib]" in first
    assert (tmp_path / "cmake/vendor/connective/ConnectiveDeps.cmake").is_file()
    assert _init(tmp_path, "--add-missing") == 0
    assert (tmp_path / "pyproject.toml").read_bytes() == first
    assert main(["sync", "--check", "--root", str(tmp_path)]) == 0


def test_existing_commands_are_kept_and_the_suggestion_is_a_comment(tmp_path: Path) -> None:
    own = ('\n[tool.cibuildwheel]\nbefore-build = "make deps"\ntest-command = "pytest"\n'
           '\n[tool.cibuildwheel.windows]\nrepair-wheel-command = "mine {wheel}"\n')
    assert _init(_project(tmp_path, BUILD + PROJECT + own)) == 0
    text = (tmp_path / "pyproject.toml").read_text()
    table = read_toml(tmp_path / "pyproject.toml")["tool"]["cibuildwheel"]
    assert table["before-build"] == "make deps"
    assert table["test-command"] == "pytest"
    assert table["windows"] == {"repair-wheel-command": "mine {wheel}"}
    assert table["repair-wheel-command"].startswith("connective repair")  # the other platforms
    assert "# before-build = 'make deps && pip install \"connective[repair]>=" in text
    windows = text.split("[tool.cibuildwheel.windows]")[1]
    assert '# repair-wheel-command = "connective repair' in windows.split("\nrepair-wheel-command")[0]
    assert _init(tmp_path, "--add-missing") == 0
    assert (tmp_path / "pyproject.toml").read_text() == text


@pytest.mark.parametrize("requires", [
    '[\n    "scikit-build-core",  # the ] backend\n    "nanobind"  # last\n]',
    '["scikit-build-core", "pkg[extra]",]',
    "[]",
])
def test_the_requirement_is_added_to_any_array_layout(tmp_path: Path, requires: str) -> None:
    pyproject = f'[build-system]\nrequires = {requires}\nbuild-backend = "scikit_build_core.build"\n\n{PROJECT}'
    old = read_toml(_project(tmp_path, pyproject) / "pyproject.toml")["build-system"]["requires"]
    assert _init(tmp_path) == 0
    new = read_toml(tmp_path / "pyproject.toml")["build-system"]["requires"]
    assert new[:-1] == old
    assert new[-1].startswith("connective>=")


def test_crlf_stays_and_dry_run_writes_nothing(tmp_path: Path) -> None:
    _project(tmp_path, (BUILD + PROJECT).replace("\n", "\r\n"))
    before = (tmp_path / "pyproject.toml").read_bytes()
    assert _init(tmp_path, "--dry-run") == 0
    assert (tmp_path / "pyproject.toml").read_bytes() == before
    assert not (tmp_path / "cmake").exists()
    assert not (tmp_path / "connective.lock").exists()
    assert _init(tmp_path) == 0
    after = (tmp_path / "pyproject.toml").read_bytes()
    assert after.count(b"\n") == after.count(b"\r\n")


def test_two_different_versions_change_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _project(tmp_path, BUILD + PROJECT + 'version = "9.0.0"\n')
    before = (tmp_path / "pyproject.toml").read_bytes()
    assert _init(tmp_path) == 2
    assert "make them agree" in capsys.readouterr().err
    assert (tmp_path / "pyproject.toml").read_bytes() == before


def test_the_same_version_twice_is_only_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _init(_project(tmp_path, BUILD + PROJECT + 'version = "1.2.3"\n')) == 0
    project = read_toml(tmp_path / "pyproject.toml")["project"]
    assert project == {"name": "demo", "version": "1.2.3"}
    assert "to keep only the header" in capsys.readouterr().out


def test_without_a_header_the_version_is_not_touched(tmp_path: Path) -> None:
    assert _init(_project(tmp_path, BUILD + PROJECT + 'version = "4.0.0"\n', header=False)) == 0
    data = read_toml(tmp_path / "pyproject.toml")
    assert data["project"] == {"name": "demo", "version": "4.0.0"}
    assert "dynamic-metadata" not in data["tool"]


def test_no_deps_and_connective_toml(tmp_path: Path) -> None:
    (tmp_path / "connective.toml").write_text("schema = 1\n")
    assert _init(_project(tmp_path), "--no-deps") == 0
    assert read_toml(tmp_path / "connective.toml") == {"schema": 1, "vendor": {"path": "cmake/vendor", "modules": ["dispatch", "nanobind"]}}
    assert "connective" not in read_toml(tmp_path / "pyproject.toml")["tool"]
    assert "deps.mylib" not in (tmp_path / "connective.toml").read_text()
    assert not (tmp_path / "cmake/vendor/connective/ConnectiveDeps.cmake").exists()


@pytest.mark.parametrize("static", [True, False])
def test_without_deps_and_dispatch_only_the_settings_table_is_added(tmp_path: Path, static: bool) -> None:
    pyproject = BUILD + PROJECT + ('version = "4.0.0"\n' if static else "")
    assert _init(_project(tmp_path, pyproject, header=not static), "--no-deps", "--no-dispatch") == 0
    data = read_toml(tmp_path / "pyproject.toml")
    assert data["tool"]["connective"] == {"schema": 1}
    assert "cibuildwheel" not in data["tool"]
    # a version read from the header needs connective at build time; a static one does not
    assert any(r.startswith("connective>=") for r in data["build-system"]["requires"]) is not static
    assert "# [tool.connective" not in (tmp_path / "pyproject.toml").read_text()
    assert not (tmp_path / "cmake").exists()
    assert not (tmp_path / "connective.lock").exists()


def test_without_deps_there_is_no_repair_step(tmp_path: Path) -> None:
    assert _init(_project(tmp_path), "--no-deps") == 0
    assert "cibuildwheel" not in read_toml(tmp_path / "pyproject.toml")["tool"]


def test_no_pyproject_is_an_error(tmp_path: Path) -> None:
    assert _init(tmp_path) == 2


def _bare_wheel(tmp_path: Path) -> Path:
    wheel = tmp_path / "demo-1.0-cp311-cp311-manylinux_2_28_x86_64.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("demo/__init__.py", "")
    return wheel


DEP = '[{table}.lib]\ntargets = ["lib::lib"]\nruntime = {runtime}\npython.package = "lib"\n'


@pytest.mark.parametrize("settings", ["schema = 1\n", DEP.format(table="deps", runtime="false")])
def test_a_wheel_without_a_report_is_fine_without_runtime_dependencies(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], settings: str
) -> None:
    (tmp_path / "connective.toml").write_text(settings)
    assert runtime_libraries(_bare_wheel(tmp_path), tmp_path) == []
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("table", ["deps", "optional-deps.extra"])
def test_a_wheel_without_a_report_is_refused_with_a_runtime_dependency(tmp_path: Path, table: str) -> None:
    (tmp_path / "connective.toml").write_text(DEP.format(table=table, runtime="true"))
    with pytest.raises(ConnectiveError, match="lib is a run-time dependency"):
        runtime_libraries(_bare_wheel(tmp_path), tmp_path)


def test_a_wheel_without_a_report_and_without_settings_warns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)  # the default is the current directory
    assert runtime_libraries(_bare_wheel(tmp_path)) == []
    assert "warning" in capsys.readouterr().err


def test_repair_reads_the_settings_of_the_current_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "connective.toml").write_text(DEP.format(table="deps", runtime="true"))
    monkeypatch.chdir(tmp_path)
    with pytest.raises(ConnectiveError, match="run-time dependency"):
        runtime_libraries(_bare_wheel(tmp_path))


def _without_template(root: Path) -> str:
    text = (root / "pyproject.toml").read_text().split("\n# connective init: a native")[0] + "\n"
    (root / "pyproject.toml").write_text(text)
    return text


def test_an_initialised_project_is_left_alone(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _init(_project(tmp_path)) == 0
    text = _without_template(tmp_path)
    assert _init(tmp_path) == 2
    assert "--add-missing" in capsys.readouterr().err
    assert (tmp_path / "pyproject.toml").read_text() == text
    assert _init(tmp_path, "--add-missing") == 0
    assert "deps.mylib" in (tmp_path / "pyproject.toml").read_text()


def test_add_missing_follows_the_deps_setting(tmp_path: Path) -> None:
    assert _init(_project(tmp_path), "--no-deps") == 0
    assert _init(tmp_path, "--add-missing") == 0
    assert "deps.mylib" not in (tmp_path / "pyproject.toml").read_text()


def test_an_edited_vendored_file_stops_before_anything_is_written(tmp_path: Path) -> None:
    assert _init(_project(tmp_path)) == 0
    text = _without_template(tmp_path)
    header = tmp_path / "cmake/vendor/connective/dispatch.hpp"
    header.write_text(header.read_text() + "// mine\n")
    assert _init(tmp_path, "--add-missing") == 2
    assert (tmp_path / "pyproject.toml").read_text() == text


def test_an_older_requirement_points_to_upgrade(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    build = BUILD.replace('"scikit-build-core"', '"scikit-build-core", "connective>=0.1"')
    assert _init(_project(tmp_path, build + PROJECT)) == 0
    assert "see connective upgrade" in capsys.readouterr().out
    assert read_toml(tmp_path / "pyproject.toml")["build-system"]["requires"][1] == "connective>=0.1"


@pytest.mark.parametrize(("backend", "printed"), [('"pybind11>=2.12"', False), ('"pybind11", "nanobind"', True), ('"nanobind"', True)])
def test_the_dispatch_lines_are_only_for_nanobind(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], backend: str, printed: bool
) -> None:
    build = BUILD.replace('"scikit-build-core"', f'"scikit-build-core", {backend}')
    assert _init(_project(tmp_path, build + PROJECT)) == 0
    out = capsys.readouterr().out
    assert ("connective::connective" in out) is printed
    assert ("nanobind only" in out) is not printed


@pytest.mark.parametrize("runtime", [True, False])
def test_deps_add_says_what_a_runtime_dependency_needs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], runtime: bool
) -> None:
    (tmp_path / "connective.toml").write_text("schema = 1\n")
    options = ["--runtime"] if runtime else []
    assert main(["deps", "add", "lib", "--target", "lib::lib", "--root", str(tmp_path), *options]) == 0
    assert ("connective_package(<package-dir>" in capsys.readouterr().out) is runtime


def _native_tools_missing() -> str | None:
    if not shutil.which("cmake"):
        return "cmake is not installed"
    if not any(shutil.which(c) for c in ("c++", "g++", "clang++", "cl")):
        return "no C++ compiler"
    return None if importlib.util.find_spec("nanobind") else "nanobind is not installed"


@pytest.mark.native
@pytest.mark.parametrize("options", [(), ("--no-deps",)])
def test_the_printed_cmake_lines_build(tmp_path: Path, capsys: pytest.CaptureFixture[str], options: tuple[str, ...]) -> None:
    """Paste what `init` prints into a CMakeLists.txt, as a new user does, and build it."""
    reason = _native_tools_missing()
    if reason:
        pytest.skip(reason)
    assert _init(_project(tmp_path), *options) == 0
    printed = capsys.readouterr().out.split("(it is not edited for you):\n")[1].strip().splitlines()
    lines = [line.strip().replace("<module>", "demo") for line in printed]
    links = [line for line in lines if line.startswith("target_link_libraries")]
    assert links
    (tmp_path / "CMakeLists.txt").write_text("\n".join([
        "cmake_minimum_required(VERSION 3.20)",
        "project(demo LANGUAGES CXX)",
        "find_package(Python 3 COMPONENTS Interpreter Development.Module REQUIRED)",
        'execute_process(COMMAND "${Python_EXECUTABLE}" -m nanobind --cmake_dir OUTPUT_VARIABLE NB OUTPUT_STRIP_TRAILING_WHITESPACE)',
        'find_package(nanobind CONFIG REQUIRED PATHS "${NB}" NO_DEFAULT_PATH)',
        *[line for line in lines if line not in links],
        "nanobind_add_module(demo NB_STATIC demo.cpp)",
        "set_target_properties(demo PROPERTIES CXX_STANDARD 17)",
        *links,
    ]) + "\n", encoding="utf-8")
    (tmp_path / "demo.cpp").write_text(
        "#include <connective/nanobind.hpp>\nNB_MODULE(demo, m) { m.attr(\"one\") = 1; }\n", encoding="utf-8")
    generator = ["-G", "Ninja"] if shutil.which("ninja") and sys.platform != "win32" else []
    for command in (["-S", str(tmp_path), "-B", str(tmp_path / "out"), f"-DPython_EXECUTABLE={sys.executable}", *generator],
                    ["--build", str(tmp_path / "out"), "--config", "Release"]):
        done = subprocess.run(["cmake", *command], capture_output=True, text=True)
        assert done.returncode == 0, done.stdout + done.stderr
