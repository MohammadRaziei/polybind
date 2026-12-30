"""
tests/test_dispatch_headers.py
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~
The C++ dispatch helpers (``connective/dispatch.hpp``, ``connective/nanobind.hpp``) and the CMake target ``connective::connective``.

* The target is checked by a CMake configure only (fast): from the installed package (``find_package``) and from a copy made by
  ``connective vendor`` (``include``), with ``CONNECTIVE_LINT`` on and off.
* The behaviour is checked on a toy module (``tests/data/dispatch_module.cpp``) that is compiled through CMake against the target
  and run by ``tests/data/dispatch_checks.py``: marked ``native``, it needs CMake, a C++ compiler, nanobind and numpy.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from connective import vendor
from connective.deps import CMAKE_DIR

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA = Path(__file__).resolve().parent / "data"

CMAKE = shutil.which("cmake")
needs_cmake = pytest.mark.skipif(CMAKE is None, reason="cmake is not installed")


def _cmake(*args: str | Path, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(CMAKE), *map(str, args)], capture_output=True, text=True, cwd=cwd)


# ---------------------------------------------------------------------------
# the CMake target (configure only)
# ---------------------------------------------------------------------------

PROBE = """\
cmake_minimum_required(VERSION 3.20)
project(probe LANGUAGES NONE)
{setup}
if(NOT TARGET connective::connective)
    message(FATAL_ERROR "no target")
endif()
get_target_property(_inc connective::connective INTERFACE_INCLUDE_DIRECTORIES)
get_target_property(_def connective::connective INTERFACE_COMPILE_DEFINITIONS)
message(STATUS "INCLUDE=${{_inc}}")
message(STATUS "DEFINITIONS=${{_def}}")
"""


def _probe(tmp_path: Path, setup: str, *flags: str) -> dict[str, str]:
    src = tmp_path / "probe"
    src.mkdir()
    (src / "CMakeLists.txt").write_text(PROBE.format(setup=setup), encoding="utf-8")
    out = _cmake("-S", src, "-B", tmp_path / "build", *flags)
    assert out.returncode == 0, out.stdout + out.stderr
    found = {}
    for line in out.stdout.splitlines():
        for key in ("INCLUDE", "DEFINITIONS"):
            if line.startswith(f"-- {key}="):
                found[key] = line.split("=", 1)[1]
    return found


def _find_package_setup() -> str:
    return f'find_package(connective CONFIG REQUIRED PATHS "{CMAKE_DIR.as_posix()}" NO_DEFAULT_PATH)'


@needs_cmake
def test_the_target_of_the_installed_package_adds_the_include_path(tmp_path: Path) -> None:
    found = _probe(tmp_path, _find_package_setup())
    assert Path(found["INCLUDE"]) == (REPO_ROOT / "connective" / "include").resolve()
    assert (Path(found["INCLUDE"]) / "connective" / "dispatch.hpp").is_file()
    assert found["DEFINITIONS"].endswith("NOTFOUND")  # lint is on: nothing is defined


@needs_cmake
def test_the_target_of_a_vendored_copy_adds_the_directory_that_holds_connective(tmp_path: Path) -> None:
    vendor.vendor(tmp_path / "third_party", ("dispatch", "nanobind"))
    config = (tmp_path / "third_party" / "connective" / "connective-config.cmake").as_posix()
    found = _probe(tmp_path, f'include("{config}")')
    assert Path(found["INCLUDE"]) == (tmp_path / "third_party").resolve()
    assert (Path(found["INCLUDE"]) / "connective" / "nanobind.hpp").is_file()


@needs_cmake
@pytest.mark.parametrize("mode", ["installed", "vendored"])
def test_connective_lint_off_defines_it_for_whatever_links_the_target(tmp_path: Path, mode: str) -> None:
    if mode == "installed":
        setup = _find_package_setup()
    else:
        vendor.vendor(tmp_path / "third_party", ("dispatch", "nanobind"))
        setup = f'include("{(tmp_path / "third_party" / "connective" / "connective-config.cmake").as_posix()}")'
    assert _probe(tmp_path, setup, "-DCONNECTIVE_LINT=OFF")["DEFINITIONS"] == "CONNECTIVE_LINT=0"


@needs_cmake
def test_the_target_finds_no_binding_library_and_links_none(tmp_path: Path) -> None:
    # connective::connective is only an include path: the project's own find_package(nanobind) is not needed to configure it
    found = _probe(tmp_path, _find_package_setup())
    assert "nanobind" not in found["INCLUDE"]
    text = (REPO_ROOT / "connective" / "cmake" / "connective-config.cmake").read_text(encoding="utf-8")
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))  # the usage in the comments is not code
    assert "find_package(nanobind" not in code and "target_link_libraries" not in code


@needs_cmake
def test_a_config_without_headers_is_not_found(tmp_path: Path) -> None:
    lonely = tmp_path / "lonely"
    lonely.mkdir()
    shutil.copy(REPO_ROOT / "connective" / "cmake" / "connective-config.cmake", lonely)
    src = tmp_path / "probe"
    src.mkdir()
    (src / "CMakeLists.txt").write_text(
        'cmake_minimum_required(VERSION 3.20)\nproject(p LANGUAGES NONE)\n'
        f'find_package(connective CONFIG QUIET PATHS "{lonely.as_posix()}" NO_DEFAULT_PATH)\n'
        'if(connective_FOUND)\n    message(FATAL_ERROR "found")\nendif()\n',
        encoding="utf-8",
    )
    out = _cmake("-S", src, "-B", tmp_path / "build")
    assert out.returncode == 0, out.stdout + out.stderr


# ---------------------------------------------------------------------------
# the behaviour (a compiled toy module)
# ---------------------------------------------------------------------------

LISTS = """\
cmake_minimum_required(VERSION 3.20)
project(dispatch_module LANGUAGES CXX)
find_package(Python 3 COMPONENTS Interpreter Development.Module REQUIRED)
execute_process(COMMAND "${{Python_EXECUTABLE}}" -m nanobind --cmake_dir OUTPUT_VARIABLE NB_DIR OUTPUT_STRIP_TRAILING_WHITESPACE)
find_package(nanobind CONFIG REQUIRED PATHS "${{NB_DIR}}" NO_DEFAULT_PATH)
{setup}
nanobind_add_module(dispatch_module NB_STATIC dispatch_module.cpp)
target_link_libraries(dispatch_module PRIVATE connective::connective)
set_target_properties(dispatch_module PROPERTIES CXX_STANDARD 17 CXX_STANDARD_REQUIRED ON)
"""


def _why_not_native() -> str | None:
    if CMAKE is None:
        return "cmake is not installed"
    if not any(shutil.which(c) for c in ("c++", "g++", "clang++", "cl")):
        return "no C++ compiler"
    for module in ("nanobind", "numpy"):
        if importlib.util.find_spec(module) is None:
            return f"{module} is not installed"
    return None


def _build(root: Path, setup: str, *flags: str) -> Path:
    src = root / "src"
    src.mkdir()
    (src / "CMakeLists.txt").write_text(LISTS.format(setup=setup), encoding="utf-8")
    shutil.copy(DATA / "dispatch_module.cpp", src)
    # not on Windows: Ninja takes the first compiler on PATH (MinGW), whose module CPython cannot load
    generator = ["-G", "Ninja"] if shutil.which("ninja") and sys.platform != "win32" else []
    out = _cmake("-S", src, "-B", root / "build", "-DCMAKE_BUILD_TYPE=Release", f"-DPython_EXECUTABLE={sys.executable}", *generator, *flags)
    assert out.returncode == 0, out.stdout + out.stderr
    out = _cmake("--build", root / "build", "--config", "Release", "--parallel", str(os.cpu_count() or 1))
    assert out.returncode == 0, out.stdout + out.stderr
    modules = [p for p in (root / "build").rglob("dispatch_module*") if p.suffix in {".so", ".pyd", ".dylib"}]
    assert modules, "the module was not built"
    return modules[0].parent


def _run_checks(module_dir: Path, script: str = "dispatch_checks.py") -> dict:
    env = {**os.environ, "PYTHONPATH": str(module_dir)}
    out = subprocess.run([sys.executable, str(DATA / script)], capture_output=True, text=True, env=env)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.fixture(scope="module")
def installed(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
    """The toy module built against the installed package (find_package), lint on."""
    reason = _why_not_native()
    if reason:
        pytest.skip(reason)
    root = tmp_path_factory.mktemp("installed")
    module_dir = _build(root, _find_package_setup())
    return module_dir, _run_checks(module_dir)


@pytest.fixture(scope="module")
def vendored(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
    """The toy module built against a copy made by `connective vendor` (include), lint off."""
    reason = _why_not_native()
    if reason:
        pytest.skip(reason)
    root = tmp_path_factory.mktemp("vendored")
    vendor.vendor(root / "third_party", ("dispatch", "nanobind"))
    config = (root / "third_party" / "connective" / "connective-config.cmake").as_posix()
    module_dir = _build(root, f'include("{config}")', "-DCONNECTIVE_LINT=OFF")
    return module_dir, _run_checks(module_dir)


@pytest.mark.native
@pytest.mark.parametrize("which", ["installed", "vendored"])
class TestBehaviour:
    @staticmethod
    def results(request: pytest.FixtureRequest, which: str) -> dict:
        return request.getfixturevalue(which)[1]

    def test_a_function_that_changes_its_argument_works_on_every_kind_and_gives_it_back(self, request, which) -> None:
        r = self.results(request, which)
        assert r["same_object"] == [True, True, True]
        assert r["values"] == [[2, 3, 4], 1, 2.0]  # the float array was changed twice (add_inplace, then add2_inplace)
        assert r["returning_lambda_same_object"] is True

    def test_an_enum_is_given_by_name_or_as_itself_and_a_bad_name_is_a_value_error(self, request, which) -> None:
        r = self.results(request, which)
        assert r["enum_name"] is True and r["enum_member"] is True
        assert r["enum_bad_name"] == 'ValueError: unknown mode "bad": use luma or each'
        assert r["enum_wrong_type"].startswith("TypeError")

    def test_nothing_is_converted_silently(self, request, which) -> None:
        refused = self.results(request, which)["refused"]
        assert set(refused) == {"float64", "int32", "read_only", "non_contiguous", "list"}
        for case, outcome in refused.items():
            assert outcome.startswith("TypeError"), (case, outcome)

    def test_a_second_value_of_the_same_kind(self, request, which) -> None:
        r = self.results(request, which)
        assert r["peer_ok"] == [True, 6.0]
        for case, outcome in r["peer_refused"].items():
            assert outcome.startswith("TypeError"), (case, outcome)

    def test_the_method_of_the_class_chains(self, request, which) -> None:
        assert self.results(request, which)["chain"] == [4, 5, 6]

    def test_a_lambda_that_returns_another_object_is_caught_when_it_runs(self, request, which) -> None:
        r = self.results(request, which)
        assert r["bad_inplace_pic"].startswith("RuntimeError")
        assert r["bad_inplace_array"] is True  # for the array kinds the same lambda does return its argument


    def test_a_function_that_makes_a_new_value_works_on_every_kind(self, request, which) -> None:
        new = self.results(request, which)["new"]
        assert new["u8"] == ["uint8", [2, 3], [1, 3, 5, 7, 9, 11], False, False]  # a new array of the same dtype
        assert new["f32"] == ["float32", [2, 3], [0.0, 2.0, 4.0, 6.0, 8.0, 10.0], False, False]
        assert new["input_unchanged"] == [[0, 1, 2, 3, 4, 5], [0.0, 1.0, 2.0, 3.0, 4.0, 5.0]]
        assert new["pic"] == [[2, 4, 6], False, [1, 2, 3], "Pic"]
        assert new["chain"] == [6, 12, 18]
        assert new["enum"][0] == [1, 1, 1, 1, 1, 1]  # n = 0, mode "EACH" (= 1)
        assert new["enum"][1] == 'ValueError: unknown mode "bad": use luma or each'

    def test_a_result_can_have_the_shape_of_the_argument(self, request, which) -> None:
        # wrap(R&&, const holder&) is used when the kind has it: (2, 3, 1) in, (2, 3, 1) out; (2, 3) in, (2, 3) out
        assert self.results(request, which)["new"]["shape_of_the_argument"] == [[2, 3, 1], [2, 3], [2, 3, 1], [2, 3, 1]]

    def test_the_input_of_such_a_function_may_be_read_only_but_is_never_converted(self, request, which) -> None:
        new = self.results(request, which)["new"]
        assert new["read_only_input"] == [0, 1, 2, 3, 4, 5]
        assert set(new["refused"]) == {"float64", "int32", "non_contiguous", "list"}
        for case, outcome in new["refused"].items():
            assert outcome.startswith("TypeError"), (case, outcome)

    def test_the_result_may_be_of_another_kind_than_the_argument(self, request, which) -> None:
        assert self.results(request, which)["new"]["other_kind"] == ["uint8", [0, 1, 2, 3, 4, 5], "uint8", [101, 102, 103]]

    def test_a_second_value_of_the_same_kind_for_a_function_that_makes_a_new_value(self, request, which) -> None:
        new = self.results(request, which)["new"]
        assert new["blended"] == [[0.0, 2.0, 4.0, 6.0, 8.0, 10.0], "uint8", [2, 4, 6]]
        assert all(o.startswith("TypeError") for o in new["blended_refused"]), new["blended_refused"]

    def test_a_number_is_a_result_too(self, request, which) -> None:
        assert self.results(request, which)["new"]["numbers"] == [15, "int", 15.0, "float", 6, "int"]

    def test_a_result_with_more_channels_than_the_argument_is_always_three_dimensional(self, request, which) -> None:
        assert self.results(request, which)["new"]["more_channels"] == [[2, 3, 3], [2, 3, 3], [5, 5, 5]]

    def test_the_memory_of_a_result_belongs_to_the_array(self, request, which) -> None:
        assert self.results(request, which)["new"]["owned_memory"] is True

    def test_the_garbage_collector_does_not_free_the_type_of_array(self, request, which) -> None:
        assert self.results(request, which)["array_type_under_gc"] == 0

    def test_connective_in_gives_each_class_the_method_of_its_own_kind(self, request, which) -> None:
        c = self.results(request, which)["classes"]
        assert c["methods"] == [True, True, True]  # grow_inplace, times, joined: a method of Box and of Crate
        assert c["chain"] == [[3, 4, 5], [15, 25]]
        assert c["module_functions"] == [True, True, [2, 3, 4], [11, 21]]
        assert c["new"] == ["Box", [2, 4, 6], "Crate", [30, 60], "Crate"]
        assert c["peers"][:2] == [[1, 2, 3, 1, 2, 3], [10, 20, 10, 20]]
        assert all(o.startswith("TypeError") for o in c["peers"][2:]), c["peers"]
        assert all(o.startswith("TypeError") for o in c["refused"]), c["refused"]

    def test_a_single_class_is_still_the_class_of_its_own_kind_only(self, request, which) -> None:
        assert self.results(request, which)["classes"]["single_class"] == [True, False, True, [3, 4, 5]]


@pytest.fixture(scope="module")
def without_numpy(installed: tuple[Path, dict]) -> dict:
    """The arrays of connective::own_array in an interpreter where NumPy is not installed (import numpy fails)."""
    return _run_checks(installed[0], "dispatch_nonumpy_checks.py")


@pytest.mark.native
class TestOwnArray:
    def test_an_array_needs_no_numpy_and_numpy_is_never_imported(self, without_numpy: dict) -> None:
        assert without_numpy["numpy_imported"] is False
        assert without_numpy["type"] == ["Array", "connective"]
        assert without_numpy["int32"] == [[2, 3], "i", "int32", [[0, 2, 4], [6, 8, 10]], [[0, 2, 4], [6, 8, 10]]]  # 0..5 times 2
        assert without_numpy["float64"] == [[2, 3], "d", "float64", [[2.0, 2.0, 2.0], [2.0, 2.0, 2.0]]]  # 0.5 * 2 + 1 ("each")
        assert without_numpy["input_unchanged"] == [[0, 1, 2], [3, 4, 5]]

    def test_the_properties_of_an_array(self, without_numpy: dict) -> None:
        # ndim, size, itemsize, nbytes, strides (bytes), len, repr, x[1, 2]
        assert without_numpy["sizes"] == [2, 6, 4, 24, [12, 4], 2, "Array(shape=(2, 3), dtype=int32)", 10]

    def test_an_array_a_memoryview_of_it_and_the_numpy_of_it_are_one_memory(self, without_numpy: dict) -> None:
        assert without_numpy["shared_memory"] == [[[7, 2, 4], [6, 9, 10]]] * 2

    def test_dlpack_makes_a_capsule_per_call_on_the_cpu(self, without_numpy: dict) -> None:
        assert without_numpy["dlpack"] == [["PyCapsule", "PyCapsule"], [1, 0]]

    def test_numpy_without_numpy_says_what_to_do(self, without_numpy: dict) -> None:
        assert without_numpy["numpy_method"].startswith("ImportError: NumPy is not installed")
        assert "memoryview(x)" in without_numpy["numpy_method"]

    def test_an_array_is_read_back_as_an_argument(self, without_numpy: dict) -> None:
        assert without_numpy["round_trip"] == [[7, 2, 4], [6, 9, 10]]

    def test_a_result_with_strides_is_a_view_of_the_memory_it_owns(self, without_numpy: dict) -> None:
        # stored by columns (strides 8 and 16 bytes for 2 rows of float64), read by rows: no copy, no transposition
        assert without_numpy["by_columns"] == [[2, 3], [[0.0, 1.0, 2.0], [10.0, 11.0, 12.0]], [8, 16], "d", [[0.0, 1.0, 2.0], [10.0, 11.0, 12.0]]]

    def test_with_numpy_an_array_turns_into_numpy_arrays_that_share_its_memory(self, installed: tuple[Path, dict]) -> None:
        a = installed[1]["array_with_numpy"]
        assert a["type"] == ["Array", "connective"]  # not a numpy array: it needs none
        assert a["numpy"][:3] == ["numpy", "int32", [2, 3]]
        written = [[100, 2, 4], [6, 8, 10]]  # one write, by numpy.asarray: the Array, x.numpy() and from_dlpack all see it
        assert a["after_write_through_numpy"] == [written] * 3
        assert a["dlpack_device"] == [1, 0]
        assert a["round_trip"] == written

    def test_with_numpy_a_result_with_strides_keeps_them(self, installed: tuple[Path, dict]) -> None:
        by_rows = [[0.0, 1.0, 2.0], [10.0, 11.0, 12.0]]
        assert installed[1]["by_columns_with_numpy"] == [by_rows, [8, 16], by_rows, by_rows, [8, 16]]

    def test_a_function_that_changes_its_argument_works_on_any_buffer(self, without_numpy: dict) -> None:
        assert without_numpy["inplace"] == [[[5, 5, 5], [5, 5, 5]], [[5, 5, 5], [5, 5, 5]]]

    def test_nothing_is_converted_silently_without_numpy_either(self, without_numpy: dict) -> None:
        for case, outcome in without_numpy["refused"].items():
            assert outcome.startswith("TypeError"), (case, outcome)


@pytest.mark.native
def test_lint_warns_when_the_module_is_imported(installed: tuple[Path, dict]) -> None:
    warnings = installed[1]["import_warnings"]
    assert len(warnings) == 2
    assert warnings[0].startswith("RuntimeWarning: connective: 'add3' changes its first parameter")
    assert "does not end with _inplace" in warnings[0]
    assert warnings[1].startswith("RuntimeWarning: connective: 'peek_inplace' ends with _inplace")
    assert "takes the first parameter as const" in warnings[1]


@pytest.mark.native
def test_lint_is_an_error_under_w_error(installed: tuple[Path, dict]) -> None:
    env = {**os.environ, "PYTHONPATH": str(installed[0])}
    out = subprocess.run([sys.executable, "-W", "error::RuntimeWarning", "-c", "import dispatch_module"], capture_output=True, text=True, env=env)
    assert out.returncode != 0
    assert "connective: 'add3'" in out.stderr


@pytest.mark.native
def test_lint_off_makes_no_warning(vendored: tuple[Path, dict]) -> None:
    assert vendored[1]["import_warnings"] == []


def test_sparse_arrays_go_out_and_come_back_without_numpy_or_scipy(installed: tuple[Path, dict]) -> None:
    out = _run_checks(installed[0], "dispatch_sparse_checks.py")
    assert out["good"] == ["csr", [2, 3], 2, [2.0, 4.0], [2, 0], [0, 1, 2]]
    assert out["again"][3] == [6.0, 12.0]
    assert out["eye"] == ["csr", [3, 3], 3, [1.0] * 3, [0, 1, 2], [0, 1, 2, 3]]
    assert out["empty"] == ["csr", [0, 0], 0, [], [], [0]]
    assert out["coo"] == ["coo", [0, 1], [2, 0], [2.0, 4.0]]
    for name in ("index_out_of_range", "indptr_not_monotonic", "indptr_short"):
        assert out[name] == "ValueError", name
    assert out["other_dtype"] == out["other_format"] == "TypeError"
    assert out["no_scipy"] == "ImportError"
    # good is [[0, 0, 2], [4, 0, 0]]
    assert out["matvec"] == [6.0, 4.0]
    assert out["matmat"] == [[10.0, 12.0], [4.0, 8.0]]
    assert out["bad_length"] == "ValueError"
    assert out["bad_dtype"] == out["not_a_buffer"] == out["coo_has_none"] == "TypeError"
