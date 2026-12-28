from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from connective.build import installed


def run(cwd: Path, *args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "connective", "build", *map(str, args)], cwd=cwd, capture_output=True, text=True)


@pytest.mark.skipif(shutil.which("cmake") is None, reason="needs cmake")
def test_cpp_configures_and_builds_but_does_not_test(tmp_path: Path) -> None:
    lists = ('cmake_minimum_required(VERSION 3.20)\nproject(x NONE)\nenable_testing()\n'
             'add_test(NAME t COMMAND "${CMAKE_COMMAND}" -E ${WHAT})\n')
    (tmp_path / "CMakeLists.txt").write_text(lists)
    assert run(tmp_path, "cpp", "--dry-run").returncode == 0
    assert not (tmp_path / "build").exists()
    out = run(tmp_path, "cpp", "-DWHAT=true", "--provider", "lock")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "-DCONNECTIVE_DEPS_PROVIDER=lock" in out.stdout and "ctest" not in out.stdout
    assert run(tmp_path, "cpp", "-DWHAT=false").returncode == 0


def test_python_refuses_defines_for_another_backend(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[build-system]\nbuild-backend = "hatchling.build"\n')
    out = run(tmp_path, "python", "--provider", "lock")
    assert out.returncode != 0 and "scikit-build-core" in out.stderr


@pytest.mark.skipif(not all(map(installed, ("build", "hatchling"))), reason="needs build, hatchling")
def test_python_builds_a_wheel(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["hatchling"]\nbuild-backend = "hatchling.build"\n'
        '[project]\nname = "demo"\nversion = "1.0.0"\n')
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "__init__.py").write_text("")
    out = run(tmp_path, "python", "--no-isolation", "--no-repair")
    assert out.returncode == 0, out.stdout + out.stderr
    assert list((tmp_path / "dist").glob("demo-1.0.0-*.whl"))


@pytest.mark.skipif(sys.platform != "linux" or any(shutil.which(t) is None for t in ("auditwheel", "patchelf", "cc"))
                    or not all(map(installed, ("build", "setuptools"))),
                    reason="needs Linux with auditwheel, patchelf, a C compiler, build and setuptools")
def test_python_repairs_a_platform_wheel(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[build-system]\nrequires = ["setuptools"]\nbuild-backend = "setuptools.build_meta"\n'
        '[project]\nname = "demo"\nversion = "1.0.0"\n')
    (tmp_path / "setup.py").write_text(
        'from setuptools import Extension, setup\nsetup(py_modules=[], ext_modules=[Extension("demo", ["demo.c"])])\n')
    (tmp_path / "demo.c").write_text(
        '#include <Python.h>\n#include <stdlib.h>\nstatic struct PyModuleDef m = {PyModuleDef_HEAD_INIT, "demo", 0, -1, 0};\n'
        # auditwheel reads the libc from the symbols a library uses: getenv makes it use one
        'PyMODINIT_FUNC PyInit_demo(void) { return getenv("DEMO") ? NULL : PyModule_Create(&m); }\n')
    out = run(tmp_path, "python", "--no-isolation")
    assert out.returncode == 0, out.stdout + out.stderr
    assert "connective repair" in out.stdout or "-m connective repair" in out.stdout
    assert any("manylinux" in wheel.name for wheel in (tmp_path / "dist").glob("*.whl"))


def test_a_directory_called_build_is_not_the_build_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "not_a_distribution").mkdir()
    monkeypatch.syspath_prepend(str(tmp_path))
    assert importlib.util.find_spec("not_a_distribution") is not None
    assert not installed("not_a_distribution")
    assert installed("pytest")
