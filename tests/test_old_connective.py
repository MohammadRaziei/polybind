"""A connective older than the one that wrote connective.lock is not asked: the build reads the lock (spec 16)."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from connective.lock import Lock, write_lock

RESOLVER = Path(__file__).parents[1] / "connective" / "cmake" / "ConnectiveDeps.cmake"


@pytest.mark.skipif(not shutil.which("cmake"), reason="needs cmake")
def test_an_older_installed_connective_falls_back_to_the_lock(tmp_path):
    # to an old connective, newer settings are unknown ones; the lock says it was written by a newer one
    (tmp_path / "pyproject.toml").write_text("[tool.connective]\nschema = 1\n[tool.connective.from_the_future]\n")
    write_lock(tmp_path / "connective.lock", Lock(settings={"libx": {"targets": ["libx::libx"]}}, connective_version="999.0.0"))
    (tmp_path / "CMakeLists.txt").write_text(
        "cmake_minimum_required(VERSION 3.20)\nproject(p NONE)\n"
        f'include("{RESOLVER.as_posix()}")\nconnective_deps_load(ROOT "${{CMAKE_CURRENT_SOURCE_DIR}}")\n'
    )
    done = subprocess.run(
        ["cmake", "-S", str(tmp_path), "-B", str(tmp_path / "build"), f"-DPython3_EXECUTABLE={sys.executable}",
         f"-DPython_EXECUTABLE={sys.executable}"],
        capture_output=True, text=True, check=False,
    )
    assert done.returncode == 0, done.stderr
    assert "using connective.lock" in done.stdout
