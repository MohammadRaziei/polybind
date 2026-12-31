"""``vendor.modules``: which files the vendored copy holds."""

from pathlib import Path

import pytest

from connective import sync
from connective.errors import ConnectiveError


def settings(root: Path, lines: str) -> None:
    (root / "connective.toml").write_text(f'schema = 1\n[vendor]\npath = "v"\n{lines}\n', encoding="utf-8")


def copied(root: Path) -> set[str]:
    return {path.name for path in (root / "v" / "connective").iterdir()}


@pytest.mark.parametrize(("modules", "names"), [
    ('["deps"]', {"ConnectiveDeps.cmake"}),
    ('["dispatch"]', {"dispatch.hpp", "connective-config.cmake"}),
    ('["nanobind"]', {"dispatch.hpp", "connective-config.cmake", "nanobind.hpp"}),
])
def test_modules(tmp_path: Path, modules: str, names: set[str]) -> None:
    settings(tmp_path, f"modules = {modules}")
    sync.sync(tmp_path)
    assert copied(tmp_path) == names
    assert sync.check(tmp_path) == []


def test_the_default_is_deps(tmp_path: Path) -> None:
    settings(tmp_path, "")
    sync.sync(tmp_path)
    assert copied(tmp_path) == {"ConnectiveDeps.cmake"}


def test_files_no_longer_chosen_are_removed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    settings(tmp_path, 'modules = ["deps", "nanobind"]')
    sync.sync(tmp_path)
    settings(tmp_path, 'modules = ["deps"]')
    capsys.readouterr()
    sync.sync(tmp_path)
    assert copied(tmp_path) == {"ConnectiveDeps.cmake"}
    assert "removed connective-config.cmake, dispatch.hpp, nanobind.hpp" in capsys.readouterr().out


@pytest.mark.parametrize("lines", ['modules = []', 'modules = ["nope"]', 'modules = "deps"', 'deps = true'])
def test_bad_modules(tmp_path: Path, lines: str) -> None:
    settings(tmp_path, lines)
    with pytest.raises(ConnectiveError):
        sync.sync(tmp_path)
