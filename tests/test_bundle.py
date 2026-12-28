"""tests/test_bundle.py: shipping a dependency inside the wheel: connective_package() and connective_install_dep() of cmake/ConnectiveDeps.cmake.

Real CMake installs into a prefix; the module that connective writes into the wheel is run with a fake Windows.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from types import ModuleType

import pytest
from test_resolver import CMAKE, GIT, Project, fetch_toml, make_repo, make_wheel, run_cmake

from connective.cli import main as cli_main

pytestmark = [
    pytest.mark.skipif(CMAKE is None or GIT is None, reason="needs cmake and git"),
    pytest.mark.skipif(sys.platform == "win32", reason="the fake shared library is an ELF/Mach-O name"),
]

LIBRARY = "libfakelib.dylib" if sys.platform == "darwin" else "libfakelib.so"
SETTINGS = '[deps.fakelib]\nversion-spec = ">=2,<3"\n'


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project(tmp_path)


def fake_package(root: Path) -> Path:
    """A CMake package (what a `system` provider finds) with an imported shared library, a header and a license."""
    package = root / "fakelib-cmake"
    (package / "include").mkdir(parents=True)
    (package / "include" / "fakelib.h").write_text("#pragma once\n")
    (package / LIBRARY).write_bytes(b"not really a library")
    (package / "LICENSE.txt").write_text("MIT, fakelib\n")
    (package / "fakelibConfig.cmake").write_text(
        "set(fakelib_VERSION 2.2.0)\n"
        "add_library(fakelib::fakelib SHARED IMPORTED)\n"
        f'set_target_properties(fakelib::fakelib PROPERTIES IMPORTED_LOCATION "{package.as_posix()}/{LIBRARY}"\n'
        f'    INTERFACE_INCLUDE_DIRECTORIES "{package.as_posix()}/include")\n'
    )
    return package


def build_and_install(project: Project, package: Path, body: str) -> Path:
    project.write(SETTINGS, body)
    project.configure("-DCONNECTIVE_DEPS_PROVIDER=system", f"-Dfakelib_DIR={package}")
    prefix = project.root / "prefix"
    run_cmake("--install", str(project.build), "--prefix", str(prefix))
    return prefix


def load_runtime(path: Path, monkeypatch: pytest.MonkeyPatch, *, windows: bool = False) -> tuple[ModuleType, list[str]]:
    """Import the module connective wrote; with `windows`, as if it ran there (os.add_dll_directory records its argument)."""
    added: list[str] = []
    if windows:
        monkeypatch.setattr(sys, "platform", "win32")
        monkeypatch.setattr(os, "add_dll_directory", lambda directory: added.append(directory) or object(), raising=False)
    spec = importlib.util.spec_from_file_location("connective_runtime_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, added


def test_bundle_installs_library_and_license_below_the_package(project: Project, tmp_path: Path) -> None:
    prefix = build_and_install(
        project, fake_package(tmp_path), "connective_package(mypkg)\nconnective_resolve_dep(fakelib)\nconnective_install_dep(fakelib)"
    )
    runtime = prefix / "mypkg" / "connective_runtime"
    assert (runtime / "fakelib" / "lib" / LIBRARY).read_bytes() == b"not really a library"
    assert (runtime / "fakelib" / "licenses" / "LICENSE.txt").read_text() == "MIT, fakelib\n"
    assert not (runtime / "fakelib" / "include").exists()  # HEADERS was not asked for: no keyword means RUNTIME and LICENSE
    assert (runtime / "__init__.py").is_file()


def test_keywords_choose_what_is_installed_and_destinations_are_the_projects(project: Project, tmp_path: Path) -> None:
    body = (
        "connective_package(mypkg)\nconnective_resolve_dep(fakelib)\n"
        "connective_install_dep(fakelib HEADERS DESTINATION mypkg/sdk/include RUNTIME DESTINATION mypkg/sdk/lib)"
    )
    prefix = build_and_install(project, fake_package(tmp_path), body)
    assert (prefix / "mypkg" / "sdk" / "include" / "fakelib.h").is_file()
    assert (prefix / "mypkg" / "sdk" / "lib" / LIBRARY).is_file()
    assert not (prefix / "mypkg" / "connective_runtime" / "fakelib").exists()  # LICENSE was not asked for


def test_nothing_is_installed_unless_the_project_asks(project: Project, tmp_path: Path) -> None:
    prefix = build_and_install(project, fake_package(tmp_path), "connective_package(mypkg)\nconnective_resolve_dep(fakelib)")
    assert not (prefix / "mypkg" / "connective_runtime" / "fakelib").exists()
    module, _ = load_runtime(prefix / "mypkg" / "connective_runtime" / "__init__.py", pytest.MonkeyPatch())
    assert module.DEPS == {"fakelib": "2.2.0"}
    assert module.DLL_DIRS == ()


def test_the_module_registers_the_dll_directory_on_windows_only(
    project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = "connective_package(mypkg)\nconnective_resolve_dep(fakelib)\nconnective_install_dep(fakelib)"
    prefix = build_and_install(project, fake_package(tmp_path), body)
    init = prefix / "mypkg" / "connective_runtime" / "__init__.py"

    module, added = load_runtime(init, monkeypatch)
    assert added == [] and module.DLL_DIRS == ("fakelib/lib",)
    assert module.DEPS == {"fakelib": "2.2.0"}

    _, added = load_runtime(init, monkeypatch, windows=True)
    assert [Path(d) for d in added] == [init.parent / "fakelib" / "lib"]


def test_a_directory_that_is_not_there_is_not_registered(
    project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    body = "connective_package(mypkg)\nconnective_resolve_dep(fakelib)\nconnective_install_dep(fakelib)"
    prefix = build_and_install(project, fake_package(tmp_path), body)
    init = prefix / "mypkg" / "connective_runtime" / "__init__.py"
    (init.parent / "fakelib" / "lib" / LIBRARY).unlink()
    (init.parent / "fakelib" / "lib").rmdir()
    _, added = load_runtime(init, monkeypatch, windows=True)
    assert added == []


def test_module_target_gets_an_rpath_to_the_bundled_library(project: Project, tmp_path: Path) -> None:
    package = fake_package(tmp_path)
    project.write(SETTINGS)
    (project.src / "mod.c").write_text("int mod(void) { return 0; }\n")
    (project.src / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.21)\nproject(t LANGUAGES C)\n"
        f'include("{Path(__file__).resolve().parent.parent.as_posix()}/connective/cmake/ConnectiveDeps.cmake")\n'
        "connective_deps_load()\n"
        "add_library(mod MODULE mod.c)\n"
        "connective_package(mypkg TARGET mod)\n"
        "connective_resolve_dep(fakelib)\nconnective_install_dep(fakelib RUNTIME DESTINATION mypkg/sdk/lib)\n"
        'function(show_rpath)\n'
        '    get_target_property(rpath mod INSTALL_RPATH)\n'
        '    message(STATUS "RPATH=${rpath}")\n'
        'endfunction()\n'
        'cmake_language(DEFER DIRECTORY "${CMAKE_SOURCE_DIR}" CALL show_rpath)\n'
    )
    out = project.configure("-DCONNECTIVE_DEPS_PROVIDER=system", f"-Dfakelib_DIR={package}")
    origin = "@loader_path" if sys.platform == "darwin" else "$ORIGIN"
    assert f"RPATH={origin}/sdk/lib" in out.stdout


def test_install_dep_needs_a_destination_without_connective_package(project: Project, tmp_path: Path) -> None:
    project.write(SETTINGS, "connective_resolve_dep(fakelib)\nconnective_install_dep(fakelib)")
    out = project.configure("-DCONNECTIVE_DEPS_PROVIDER=system", f"-Dfakelib_DIR={fake_package(tmp_path)}", check=False)
    assert out.returncode != 0
    assert "give `RUNTIME DESTINATION <dir>` or call connective_package() first" in out.stdout


def test_bundling_a_runtime_dependency_warns(project: Project, tmp_path: Path) -> None:
    make_wheel(project.wheels, "fakelib", "2.2.0")
    project.write('[deps.fakelib]\nversion-spec = ">=2,<3"\nruntime = true\npython = {}\n',
                  "connective_package(mypkg)\nconnective_resolve_dep(fakelib)\nconnective_install_dep(fakelib RUNTIME)")
    out = project.configure(check=False)
    assert "bundled and runtime = true" in out.stdout or "none of its targets" in out.stdout


def test_bundle_key_of_the_settings_is_an_error(project: Project, tmp_path: Path) -> None:
    project.write(SETTINGS + "bundle = true\n", "connective_resolve_dep(fakelib)")
    out = project.configure(check=False)
    assert out.returncode != 0 and "bundle was removed" in out.stdout


def test_report_says_what_was_resolved_and_what_was_installed(project: Project, tmp_path: Path) -> None:
    body = "connective_package(mypkg)\nconnective_resolve_dep(fakelib)\nconnective_install_dep(fakelib HEADERS RUNTIME LICENSE)"
    prefix = build_and_install(project, fake_package(tmp_path), body)
    report = json.loads((prefix / "mypkg" / "connective_runtime" / "bundle.json").read_text())
    assert report["schema"] == 1 and report["package"] == "mypkg"
    assert report["connective"]  # the version of the connective that configured the build
    assert report["dependencies"] == {
        "fakelib": {
            "version": "2.2.0",
            "provider": "system",
            "runtime": False,
            "installed": {
                "runtime": {
                    "destination": "mypkg/connective_runtime/fakelib/lib",
                    "targets": ["fakelib::fakelib"],
                    "files": [LIBRARY],
                },
                "headers": {"destination": "mypkg/connective_runtime/fakelib/include"},
                "license": {"destination": "mypkg/connective_runtime/fakelib/licenses", "files": ["LICENSE.txt"]},
            },
        }
    }


def test_report_lists_a_dependency_that_is_not_bundled(project: Project, tmp_path: Path) -> None:
    prefix = build_and_install(project, fake_package(tmp_path), "connective_package(mypkg)\nconnective_resolve_dep(fakelib)")
    report = json.loads((prefix / "mypkg" / "connective_runtime" / "bundle.json").read_text())
    assert report["dependencies"]["fakelib"]["installed"] == {}


def test_connective_bundle_reads_the_installed_package_and_a_wheel(
    project: Project, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    body = "connective_package(mypkg)\nconnective_resolve_dep(fakelib)\nconnective_install_dep(fakelib)"
    prefix = build_and_install(project, fake_package(tmp_path), body)

    assert cli_main(["bundle", str(prefix)]) == 0
    text = capsys.readouterr().out
    assert "fakelib 2.2.0 (system)" in text
    assert f"[{LIBRARY}]" in text and "mypkg/connective_runtime/fakelib/lib" in text and "[LICENSE.txt]" in text

    wheel = tmp_path / "mypkg-1.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        for path in sorted(p for p in prefix.rglob("*") if p.is_file()):
            archive.write(path, path.relative_to(prefix).as_posix())
    assert cli_main(["bundle", str(wheel), "--json"]) == 0
    (entry,) = json.loads(capsys.readouterr().out)
    assert entry["location"] == "mypkg-1.0-py3-none-any.whl:mypkg/connective_runtime/bundle.json"
    assert entry["dependencies"]["fakelib"]["installed"]["license"]["files"] == ["LICENSE.txt"]


def install_runtime_dependency_module(project: Project, *, library: str | None = LIBRARY) -> Path:
    make_wheel(project.wheels, "fakelib", "2.2.0", library=library)
    project.write(
        '[deps.fakelib]\nversion-spec = ">=2,<3"\nruntime = true\npython = {}\n',
        "connective_package(mypkg)\nconnective_resolve_dep(fakelib)",
    )
    project.configure()
    run_cmake("--install", str(project.build), "--prefix", str(project.root / "prefix"))
    return project.root / "prefix" / "mypkg" / "connective_runtime" / "__init__.py"


def installed_fakelib(site: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A `fakelib` package on sys.path, with the directory of its shared library; returns that directory."""
    lib = site / "fakelib" / "sdk" / "lib"
    lib.mkdir(parents=True)
    (site / "fakelib" / "__init__.py").write_text("raise RuntimeError('the module registers the directory, it does not import the package')\n")
    monkeypatch.delitem(sys.modules, "fakelib", raising=False)
    monkeypatch.syspath_prepend(str(site))
    return lib


def test_the_module_knows_where_the_shared_library_of_a_runtime_dependency_is(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    init = install_runtime_dependency_module(project)
    module, _ = load_runtime(init, monkeypatch)
    assert module.RUNTIME_DLL_DIRS == {"fakelib": "sdk/lib"}
    assert "import fakelib" not in init.read_text()


def test_a_runtime_dependency_without_a_shared_library_has_no_directory(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    init = install_runtime_dependency_module(project, library=None)
    module, _ = load_runtime(init, monkeypatch)
    assert module.RUNTIME_DLL_DIRS == {}


def test_the_dll_directory_of_a_runtime_dependency_is_registered_without_importing_it(
    project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    init = install_runtime_dependency_module(project)
    lib = installed_fakelib(tmp_path / "site", monkeypatch)
    _, added = load_runtime(init, monkeypatch, windows=True)  # importing the package would raise
    assert [Path(d) for d in added] == [lib]
    assert "fakelib" not in sys.modules


def test_a_blocked_runtime_dependency_still_has_its_directory_registered(
    project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    init = install_runtime_dependency_module(project)
    lib = installed_fakelib(tmp_path / "site", monkeypatch)
    monkeypatch.setitem(sys.modules, "fakelib", None)  # what a test does to prove the project works without the package
    _, added = load_runtime(init, monkeypatch, windows=True)
    assert [Path(d) for d in added] == [lib]


def test_a_runtime_dependency_that_is_not_installed_registers_nothing(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    init = install_runtime_dependency_module(project)
    monkeypatch.delitem(sys.modules, "fakelib", raising=False)
    _, added = load_runtime(init, monkeypatch, windows=True)  # a build tree: the runpath finds the library
    assert added == []


def test_runtime_dependencies_are_left_alone_where_the_rpath_does_the_work(
    project: Project, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    init = install_runtime_dependency_module(project)
    installed_fakelib(tmp_path / "site", monkeypatch)
    _, added = load_runtime(init, monkeypatch)
    assert added == [] and "fakelib" not in sys.modules


# --- SDK: what a C++ installation needs of a dependency from a Python package ---------------------------------------

NO_CLI_CMAKE_DIR = 'python.commands.cmake-dir = ["<PYTHON>", "-c", "print(__import__(\'fakelib\').get_cmake_dir())"]\n'
COMPILE_OPTIONS = "$<$<CXX_COMPILER_ID:MSVC>:/wd4251;/wd4275>"


def make_sdk_wheel(dest: Path, *, library: bytes | None = None, vendored: dict[str, str] | None = None) -> Path:
    """A wheel like the one of libstb: <package>/sdk/{lib/libfakelib.so, include/fakelib.h, lib/cmake/fakelib/fakelibConfig.cmake}.

    As in a real one, its CMake package is relative to the root of the wheel (site-packages), not to itself: the files are
    "<root>/fakelib/sdk/...", so the package works where it is and nowhere else. The package also has Python files."""
    files = {
        "fakelib/__init__.py": "from pathlib import Path\n\n\ndef get_cmake_dir():\n    return str(Path(__file__).parent / 'sdk' / 'lib' / 'cmake' / 'fakelib')\n",
        "fakelib/sdk/include/fakelib.h": "#pragma once\n",
        f"fakelib/sdk/lib/{LIBRARY}": "not really a library\n" if library is None else library,
        "fakelib/sdk/lib/cmake/fakelib/fakelibConfig.cmake": (
            "set(fakelib_VERSION 2.2.0)\n"
            'get_filename_component(_root "${CMAKE_CURRENT_LIST_DIR}/../../../../.." ABSOLUTE)\n'
            "if(NOT TARGET fakelib::fakelib)\n"
            "    add_library(fakelib::fakelib SHARED IMPORTED)\n"
            f'    set_target_properties(fakelib::fakelib PROPERTIES IMPORTED_LOCATION "${{_root}}/fakelib/sdk/lib/{LIBRARY}"\n'
            '        INTERFACE_INCLUDE_DIRECTORIES "${_root}/fakelib/sdk/include"\n'
            f'        INTERFACE_COMPILE_OPTIONS "{COMPILE_OPTIONS.replace("$", chr(92) + "$")}")\n'
            "endif()\n"
        ),
        "fakelib-2.2.0.dist-info/METADATA": "Metadata-Version: 2.1\nName: fakelib\nVersion: 2.2.0\n",
        "fakelib-2.2.0.dist-info/WHEEL": "Wheel-Version: 1.0\nGenerator: connective-tests\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
    }
    for name, text in (vendored or {}).items():  # what auditwheel puts beside the package: <package>.libs/
        files[f"fakelib.libs/{name}"] = text
    record = ""
    for path, text in files.items():
        data = text if isinstance(text, bytes) else text.encode()
        digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        record += f"{path},sha256={digest},{len(data)}\n"
    files["fakelib-2.2.0.dist-info/RECORD"] = record + "fakelib-2.2.0.dist-info/RECORD,,\n"
    dest.mkdir(parents=True, exist_ok=True)
    wheel = dest / "fakelib-2.2.0-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        for path, text in files.items():
            archive.writestr(zipfile.ZipInfo(path, date_time=(2020, 1, 1, 0, 0, 0)), text)
    return wheel


def sdk_project(project: Project, body: str, **wheel: object) -> Path:
    make_sdk_wheel(project.wheels, **wheel)
    project.write(SETTINGS + NO_CLI_CMAKE_DIR, body)
    project.configure("-DCONNECTIVE_DEPS_PROVIDER=python")
    prefix = project.root / "prefix"
    run_cmake("--install", str(project.build), "--prefix", str(prefix))
    return prefix


def consume(tmp_path: Path, prefix: Path, find: str = "find_package(fakelib 2.2 REQUIRED)") -> str:
    """Configure a project that finds fakelib from `prefix` and prints what the imported target says."""
    consumer = tmp_path / f"consumer-{abs(hash((str(prefix), find)))}"
    consumer.mkdir()
    (consumer / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.21)\nproject(c LANGUAGES NONE)\n"
        f"{find}\n"
        "if(fakelib_FOUND)\n"
        "    foreach(property IMPORTED_LOCATION INTERFACE_INCLUDE_DIRECTORIES INTERFACE_COMPILE_OPTIONS)\n"
        "        get_target_property(value fakelib::fakelib ${property})\n"
        '        message(STATUS "${property}=${value}")\n'
        "    endforeach()\n"
        "endif()\n"
        'message(STATUS "FOUND=${fakelib_FOUND}")\n'
    )
    out = run_cmake("-S", str(consumer), "-B", str(consumer / "b"), f"-DCMAKE_PREFIX_PATH={prefix}", "-DCMAKE_FIND_USE_PACKAGE_REGISTRY=OFF")
    return out.stdout


def test_sdk_installs_library_headers_and_a_cmake_package_in_the_usual_layout(project: Project) -> None:
    prefix = sdk_project(project, "connective_resolve_dep(fakelib)\nconnective_install_dep(fakelib SDK)")
    assert (prefix / "lib" / LIBRARY).read_bytes() == b"not really a library\n"
    assert (prefix / "include" / "fakelib.h").is_file()
    assert (prefix / "lib" / "cmake" / "fakelib" / "fakelibConfig.cmake").is_file()
    assert (prefix / "lib" / "cmake" / "fakelib" / "fakelibConfigVersion.cmake").is_file()
    assert not (prefix / "fakelib").exists() and not (prefix / "__init__.py").exists()  # nothing of the Python package


def test_the_installed_cmake_package_points_into_the_prefix_and_keeps_the_interface(project: Project, tmp_path: Path) -> None:
    prefix = sdk_project(project, "connective_resolve_dep(fakelib)\nconnective_install_dep(fakelib SDK)")
    out = consume(tmp_path, prefix)
    assert f"IMPORTED_LOCATION={(prefix / 'lib' / LIBRARY).as_posix()}" in out
    assert f"INTERFACE_INCLUDE_DIRECTORIES={(prefix / 'include').as_posix()}" in out
    assert f"INTERFACE_COMPILE_OPTIONS={COMPILE_OPTIONS}" in out  # generator expression and all
    assert "FOUND=1" in out


def test_the_installed_cmake_package_has_the_version_of_the_dependency(project: Project, tmp_path: Path) -> None:
    prefix = sdk_project(project, "connective_resolve_dep(fakelib)\nconnective_install_dep(fakelib SDK)")
    assert "FOUND=1" in consume(tmp_path, prefix, "find_package(fakelib 2.2.0 EXACT)")
    assert "FOUND=0" in consume(tmp_path, prefix, "find_package(fakelib 3 QUIET)")


def test_the_installation_can_be_moved(project: Project, tmp_path: Path) -> None:
    prefix = sdk_project(project, "connective_resolve_dep(fakelib)\nconnective_install_dep(fakelib SDK)")
    moved = tmp_path / "somewhere" / "else"
    moved.parent.mkdir()
    shutil.move(str(prefix), str(moved))
    out = consume(tmp_path, moved)
    assert f"IMPORTED_LOCATION={(moved / 'lib' / LIBRARY).as_posix()}" in out


def test_sdk_destination_is_below_the_project_prefix(project: Project, tmp_path: Path) -> None:
    prefix = sdk_project(project, "connective_resolve_dep(fakelib)\nconnective_install_dep(fakelib SDK DESTINATION deps/fakelib)")
    assert (prefix / "deps" / "fakelib" / "lib" / LIBRARY).is_file()
    assert not (prefix / "lib" / LIBRARY).exists()
    out = consume(tmp_path, prefix / "deps" / "fakelib")
    assert f"IMPORTED_LOCATION={(prefix / 'deps' / 'fakelib' / 'lib' / LIBRARY).as_posix()}" in out


def test_sdk_can_be_asked_for_together_with_the_other_kinds(project: Project) -> None:
    prefix = sdk_project(
        project,
        "connective_package(mypkg)\nconnective_resolve_dep(fakelib)\n"
        "connective_install_dep(fakelib SDK DESTINATION sdk LICENSE DESTINATION licenses)",
    )
    assert (prefix / "sdk" / "lib" / LIBRARY).is_file()
    assert not (prefix / "mypkg" / "connective_runtime" / "fakelib" / "lib").exists()  # RUNTIME was not asked for: SDK is not the default pair


def test_sdk_installs_nothing_for_a_system_dependency(project: Project, tmp_path: Path) -> None:
    project.write(SETTINGS, "connective_resolve_dep(fakelib)\nconnective_install_dep(fakelib SDK)")
    out = project.configure("-DCONNECTIVE_DEPS_PROVIDER=system", f"-Dfakelib_DIR={fake_package(tmp_path)}")
    prefix = project.root / "prefix"
    run_cmake("--install", str(project.build), "--prefix", str(prefix))
    assert "stays where it is installed: SDK installs nothing" in out.stdout
    assert not (prefix / "lib").exists() and not (prefix / "include").exists()


def test_sdk_installs_nothing_for_a_dependency_built_in_this_tree(project: Project, tmp_path: Path) -> None:
    repo = make_repo(tmp_path / "fetchlib-src", "fetchlib", ["v1.0.0"])
    project.write(fetch_toml(repo), "connective_resolve_dep(fetchlib)\nconnective_install_dep(fetchlib SDK)")
    out = project.configure("-DCONNECTIVE_DEPS_PROVIDER=fetch", "-DCONNECTIVE_DEPS_PIN=OFF")
    assert "its own install() rules install it: SDK installs nothing" in out.stdout


# --- SDK: the libraries that auditwheel vendors (<package>.libs/) go along with the copy ------------------------------

VENDORED = {"libstdc++-85f2cd6d.so.6.0.33": "vendored 1\n", "libgcc_s-2d945d6c.so.1": "vendored 2\n"}
LINUX = pytest.mark.skipif(sys.platform != "linux", reason="auditwheel is Linux only")


@LINUX
def test_sdk_installs_the_libraries_that_the_wheel_vendored_beside_the_library(project: Project) -> None:
    prefix = sdk_project(project, "connective_resolve_dep(fakelib)\nconnective_install_dep(fakelib SDK)", vendored=VENDORED)
    for name, text in VENDORED.items():
        assert (prefix / "lib" / name).read_text() == text
    assert not (prefix / "fakelib.libs").exists()


@LINUX
def test_sdk_has_nothing_to_add_for_a_wheel_without_vendored_libraries(project: Project) -> None:
    prefix = sdk_project(project, "connective_resolve_dep(fakelib)\nconnective_install_dep(fakelib SDK)")
    assert sorted(p.name for p in (prefix / "lib").iterdir()) == ["cmake", LIBRARY]


@LINUX
@pytest.mark.skipif(shutil.which("cc") is None or shutil.which("readelf") is None, reason="needs a C compiler and readelf")
def test_sdk_sets_the_rpath_of_the_copy_to_origin(project: Project, tmp_path: Path) -> None:
    """In the wheel the library looks for the vendored ones at $ORIGIN/../../../fakelib.libs; in the installation, beside itself."""
    source = tmp_path / "f.c"
    source.write_text("int fakelib_answer(void) { return 42; }\n")
    library = tmp_path / LIBRARY
    subprocess.run(["cc", "-shared", "-fPIC", "-Wl,--disable-new-dtags", "-Wl,-rpath,$ORIGIN/../../../fakelib.libs", "-o", str(library), str(source)], check=True)
    prefix = sdk_project(project, "connective_resolve_dep(fakelib)\nconnective_install_dep(fakelib SDK)", library=library.read_bytes(), vendored=VENDORED)
    dynamic = subprocess.run(["readelf", "-d", str(prefix / "lib" / LIBRARY)], capture_output=True, text=True, check=True).stdout
    assert "[$ORIGIN]" in dynamic and "fakelib.libs" not in dynamic
