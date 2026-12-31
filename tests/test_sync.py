"""``connective sync``, ``upgrade`` and ``repair`` (spec 16)."""

from __future__ import annotations

import json
import zipfile

import pytest

from connective import repair, sync, vendor
from connective.errors import ConnectiveError
from connective.lock import read_lock

SETTINGS = '[build-system]\nrequires = ["connective>=0.1.0",  # keep this comment\n]\n\n[tool.connective.vendor]\npath = "cmake/vendor"\nmodules = ["dispatch", "nanobind"]\n'


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    monkeypatch.setattr(vendor, "_own_version", lambda: "9.0.0")


@pytest.fixture
def project(tmp_path):
    (tmp_path / "pyproject.toml").write_text(SETTINGS)
    return tmp_path


def copy_of(project):
    return project / "cmake/vendor/connective"


def test_sync_writes_the_copy_and_the_lock(project):
    names = sync.sync(project)
    lock = read_lock(project / "connective.lock")
    assert lock.connective_version == "9.0.0" and sorted(lock.vendor_files) == names
    assert sync.check(project) == []


def test_a_file_changed_by_hand_is_kept(project):
    sync.sync(project)
    (copy_of(project) / "dispatch.hpp").write_text("mine")
    assert any("dispatch.hpp" in p for p in sync.check(project))
    with pytest.raises(ConnectiveError, match="changed by hand"):
        sync.sync(project)
    assert (copy_of(project) / "dispatch.hpp").read_text() == "mine"
    sync.sync(project, force=True)
    assert sync.check(project) == []


def test_an_old_vendored_copy_is_taken_over(project):
    vendor.vendor(project / "cmake/vendor", ("dispatch", "nanobind"))
    sync.sync(project)
    assert not (copy_of(project) / vendor.STAMP).exists()


def test_upgrade_edits_only_the_version(project):
    (project / "requirements-dev.txt").write_bytes(b"connective>=0.1.0\r\nother>=1\r\n")
    assert sync.upgrade(project, dry_run=True) and "0.1.0" in (project / "pyproject.toml").read_text()
    sync.upgrade(project)
    assert (project / "pyproject.toml").read_text() == SETTINGS.replace("0.1.0", "9.0.0")
    assert (project / "requirements-dev.txt").read_bytes() == b"connective>=9.0.0\r\nother>=1\r\n"


def test_upgrade_does_not_downgrade(project):
    (project / "pyproject.toml").write_text(SETTINGS.replace("0.1.0", "10.0"))
    with pytest.raises(ConnectiveError, match="newer than the installed"):
        sync.upgrade(project)


def test_the_path_stays_inside_the_project(project):
    (project / "pyproject.toml").write_text(SETTINGS.replace("cmake/vendor", "../out"))
    with pytest.raises(ConnectiveError, match="inside the project"):
        sync.sync(project)


def wheel(tmp_path, platform, report):
    path = tmp_path / f"demo-1.0-cp39-cp39-{platform}.whl"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("demo/connective_runtime/bundle.json", json.dumps(report))
    return path


@pytest.mark.parametrize(
    ("platform", "library", "tool", "excluded"),
    [
        ("win_amd64", "httpp.dll", "delvewheel", "httpp.dll"),
        ("manylinux_2_28_x86_64", "liburlparser.so.2", "auditwheel", "liburlparser.so.2"),
        ("macosx_11_0_arm64", "libhttpp.0.dylib", "delocate-wheel", "libhttpp"),
    ],
)
def test_repair_leaves_out_the_runtime_libraries(tmp_path, platform, library, tool, excluded):
    path = wheel(tmp_path, platform, {"runtime_libraries": [library]})
    call = repair.command(path, tmp_path, repair.runtime_libraries(path), [])
    assert call[0] == tool and call[call.index("--exclude") + 1] == excluded and call[-1] == str(path)


def test_repair_needs_the_recorded_names(tmp_path):
    with pytest.raises(ConnectiveError, match="older connective"):
        repair.runtime_libraries(wheel(tmp_path, "win32", {}))


def test_the_old_vendor_check_still_works_on_a_synced_copy(project, monkeypatch):
    from connective.cli import main

    sync.sync(project)
    monkeypatch.chdir(project)
    assert main(["vendor", "--check", "cmake/vendor"]) == 0
    (copy_of(project) / "dispatch.hpp").write_text("mine")
    assert main(["vendor", "--check", "cmake/vendor"]) == 1


@pytest.mark.parametrize(("arch", "required"), [("universal2", "x86_64,arm64"), ("x86_64", "x86_64"), ("arm64", "arm64")])
def test_repair_knows_the_architectures_of_a_mac_wheel(tmp_path, arch, required):
    path = wheel(tmp_path, f"macosx_10_15_{arch}", {"runtime_libraries": []})
    call = repair.command(path, tmp_path, [], [])
    assert call[call.index("--require-archs") + 1] == required
    assert "--require-archs" not in repair.command(path, tmp_path, [], ["--require-archs=arm64"])


def test_upgrade_says_why_there_is_nothing_to_do(tmp_path, capsys):
    from connective.cli import main

    (tmp_path / "pyproject.toml").write_text("[tool.connective]\nschema = 1\n")
    assert main(["upgrade", "--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "no versioned connective requirement" in out and "installs nothing" in out

    (tmp_path / "requirements-dev.txt").write_text(f"connective>={vendor._own_version()}\n")
    assert main(["upgrade", "--root", str(tmp_path)]) == 0
    assert "requirements already match" in capsys.readouterr().out
