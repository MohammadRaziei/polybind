"""tests/test_vendor.py: ``connective vendor`` copies the C++ dispatch helpers into a project and ``--check`` finds a stale copy."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from connective import vendor
from connective.config import load_config
from connective.deps import export, load_dependencies
from connective.lock import Lock, read_lock

REPO_ROOT = Path(__file__).resolve().parent.parent
HEADERS = ("dispatch.hpp", "nanobind.hpp")


def _connective(*args: str | Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT)}
    return subprocess.run([sys.executable, "-m", "connective", *map(str, args)], capture_output=True, text=True, env=env)


def test_the_package_carries_the_headers_and_the_cmake_config() -> None:
    for name in HEADERS:
        assert (REPO_ROOT / "connective" / "include" / "connective" / name).is_file()
    assert (REPO_ROOT / "connective" / "cmake" / "connective-config.cmake").is_file()


def test_vendor_copies_the_files_and_writes_a_stamp(tmp_path: Path) -> None:
    out = _connective("vendor", tmp_path, "--modules", "nanobind")
    assert out.returncode == 0, out.stderr
    copy = tmp_path / "connective"
    for name in (*HEADERS, "connective-config.cmake"):
        assert (copy / name).read_bytes() == dict((n, s) for s, n in vendor.FILES)[name].read_bytes()
    stamp = (copy / "VENDORED").read_text(encoding="utf-8")
    assert stamp.startswith("connective ")
    for name in (*HEADERS, "connective-config.cmake"):
        assert f"  {name}\n" in stamp


def test_vendor_creates_the_directory_and_can_be_run_again(tmp_path: Path) -> None:
    target = tmp_path / "third_party" / "deep"
    assert _connective("vendor", target, "--modules", "nanobind").returncode == 0
    (target / "connective" / "dispatch.hpp").write_text("edited", encoding="utf-8")
    assert _connective("vendor", target, "--modules", "nanobind").returncode == 0  # overwrites the edit
    assert (target / "connective" / "dispatch.hpp").read_text(encoding="utf-8") != "edited"
    assert _connective("vendor", "--check", target).returncode == 0


def test_check_accepts_a_fresh_copy(tmp_path: Path) -> None:
    vendor.vendor(tmp_path, ("dispatch", "nanobind"))
    assert vendor.check(tmp_path) == []
    out = _connective("vendor", "--check", tmp_path)
    assert out.returncode == 0 and "up to date" in out.stdout


def test_check_finds_a_file_that_was_changed(tmp_path: Path) -> None:
    vendor.vendor(tmp_path, ("dispatch", "nanobind"))
    path = tmp_path / "connective" / "nanobind.hpp"
    path.write_text(path.read_text(encoding="utf-8") + "// local edit\n", encoding="utf-8")
    assert vendor.check(tmp_path) == ["nanobind.hpp: changed since it was copied (the stamp has another hash)"]
    out = _connective("vendor", "--check", tmp_path)
    assert out.returncode == 1 and "nanobind.hpp: changed since it was copied" in out.stdout


def test_check_finds_a_missing_file(tmp_path: Path) -> None:
    vendor.vendor(tmp_path, ("dispatch", "nanobind"))
    (tmp_path / "connective" / "connective-config.cmake").unlink()
    assert vendor.check(tmp_path) == ["connective-config.cmake: missing"]


def test_check_finds_a_copy_of_another_connective(tmp_path: Path) -> None:
    # a copy that is whole and untouched, but of a connective whose header was different: its stamp matches its files
    vendor.vendor(tmp_path, ("dispatch", "nanobind"))
    copy = tmp_path / "connective"
    old = b"// an older dispatch.hpp\n"
    (copy / "dispatch.hpp").write_bytes(old)
    hashes = {name: vendor._sha256(copy / name) for _s, name in vendor.FILES}
    (copy / "VENDORED").write_text(vendor._stamp_text("0.4.0", hashes), encoding="utf-8")
    problems = vendor.check(tmp_path)
    assert len(problems) == 1
    assert problems[0].startswith("dispatch.hpp: from connective 0.4.0, the installed one differs")


def test_check_of_a_directory_that_is_not_a_copy_is_an_error(tmp_path: Path) -> None:
    out = _connective("vendor", "--check", tmp_path)
    assert out.returncode == 2
    assert "no VENDORED stamp" in out.stderr


def test_a_damaged_stamp_is_an_error(tmp_path: Path) -> None:
    vendor.vendor(tmp_path, ("dispatch", "nanobind"))
    (tmp_path / "connective" / "VENDORED").write_text("not a stamp", encoding="utf-8")
    out = _connective("vendor", "--check", tmp_path)
    assert out.returncode == 2 and "not a connective VENDORED stamp" in out.stderr


def test_the_command_is_listed_and_documented() -> None:
    assert "vendor" in _connective("-h").stdout
    out = _connective("vendor", "-h")
    assert out.returncode == 0 and "--check" in out.stdout and "connective::connective" in out.stdout


@pytest.mark.parametrize("missing", ["dispatch.hpp", "nanobind.hpp"])
def test_vendor_names_a_header_that_is_missing_from_the_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str) -> None:
    files = tuple((tmp_path / "nowhere" / n if n == missing else s, n) for s, n in vendor.FILES)
    monkeypatch.setattr(vendor, "FILES", files)
    with pytest.raises(vendor.ConnectiveError, match="missing from the installed connective"):
        vendor.vendor(tmp_path / "out", ("dispatch", "nanobind"))


# ---- module deps: the resolver and the settings as JSON, for a configure without Python ----------------------------------

DEPS_TOML = '[deps.fakelib]\nversion-spec = ">=1,<3"\nfetch.url = "file:///nowhere"\n'


def _project(path: Path, toml: str = DEPS_TOML) -> Path:
    path.mkdir()
    (path / "connective.toml").write_text(toml, encoding="utf-8")
    return path


def test_vendor_deps_copies_the_resolver_and_writes_the_settings_as_json(tmp_path: Path) -> None:
    root = _project(tmp_path / "proj")
    out = _connective("vendor", tmp_path / "out", "--modules", "deps", "nanobind", "--root", root)
    assert out.returncode == 0, out.stderr
    copy = tmp_path / "out" / "connective"
    assert (copy / "ConnectiveDeps.cmake").read_bytes() == vendor.RESOLVER[0].read_bytes()
    assert read_lock(root / "connective.lock").settings["fakelib"]["fetch"]["url"] == "file:///nowhere"
    assert not (copy / "deps.json").exists()
    stamp = (copy / "VENDORED").read_text(encoding="utf-8")
    assert "  ConnectiveDeps.cmake\n" in stamp


def test_vendor_without_deps_does_not_copy_the_resolver(tmp_path: Path) -> None:
    assert _connective("vendor", tmp_path, "--modules", "nanobind").returncode == 0
    assert not (tmp_path / "connective" / "ConnectiveDeps.cmake").exists()
    assert not (tmp_path / "connective" / "deps.json").exists()


def test_check_finds_a_stale_snapshot(tmp_path: Path) -> None:
    root = _project(tmp_path / "proj")
    vendor.vendor(tmp_path / "out", ("deps", "dispatch", "nanobind"), root)
    assert vendor.check(tmp_path / "out", root) == []
    (root / "connective.toml").write_text(DEPS_TOML.replace(">=1,<3", ">=2,<3"), encoding="utf-8")
    problems = vendor.check(tmp_path / "out", root)
    assert len(problems) == 1 and problems[0].startswith("connective.lock:")
    out = _connective("vendor", "--check", "--root", root, tmp_path / "out")
    assert out.returncode == 1 and "connective.lock" in out.stdout


@pytest.mark.parametrize("toml", [
    DEPS_TOML,
    '[deps."fake.lib"]\nfetch.url = "file:///nowhere"\n',
    DEPS_TOML + 'fetch.build-options = { "CMAKE_X:BOOL" = "ON" }\n',
])
def test_cmake_reads_the_lock_without_connective(tmp_path: Path, toml: str) -> None:
    cmake = shutil.which("cmake")
    if cmake is None:
        pytest.skip("no cmake")
    root = _project(tmp_path / "proj", toml)
    vendor.vendor(tmp_path / "out", ("deps", "dispatch", "nanobind"), root)
    script = tmp_path / "t.cmake"
    script.write_text(
        f'include("{vendor.RESOLVER[0].as_posix()}")\n'
        f'_connective_deps_lock_json("{(root / "connective.lock").as_posix()}" json)\n'
        'message("${json}")\n',
        encoding="utf-8",
    )
    out = subprocess.run([cmake, "-P", str(script)], capture_output=True, text=True, check=True)
    expected = export(load_dependencies(load_config(root)), Lock())
    assert json.loads(out.stderr) == expected


def test_every_file_that_is_copied_says_not_to_edit_it() -> None:
    package = Path(vendor.__file__).parent
    files = [*package.glob("cmake/*.cmake"), *package.glob("include/connective/*.hpp")]
    assert files and all("DO NOT EDIT" in f.read_text(encoding="utf-8").splitlines()[0] for f in files)
