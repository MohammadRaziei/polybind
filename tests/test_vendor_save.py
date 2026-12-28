from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from connective.cli import main
from connective.lock import read_lock


def run(cwd: Path, *args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "connective", *map(str, args)], cwd=cwd, capture_output=True, text=True)


@pytest.mark.parametrize(("name", "content"), [
    (None, None), ("connective.toml", "schema = 1\n"), ("pyproject.toml", '[project]\nname = "x"\nversion = "1.0.0"\n'),
])
def test_vendor_saves_settings_and_lock(tmp_path: Path, name: str | None, content: str | None) -> None:
    if name:
        (tmp_path / name).write_text(content or "")
    out = run(tmp_path, "vendor", "cmake/vendor", "--deps")
    assert out.returncode == 0, out.stderr
    settings = tmp_path / (name or "connective.toml")
    text = settings.read_text()
    assert 'path = "cmake/vendor"' in text
    assert read_lock(tmp_path / "connective.lock").owner == settings.name
    assert run(tmp_path, "sync", "--check").returncode == 0
    assert run(tmp_path, "vendor", "cmake/vendor", "--deps").returncode == 0
    assert settings.read_text() == text
    other = run(tmp_path, "vendor", "elsewhere")
    assert other.returncode != 0
    assert not (tmp_path / "elsewhere").exists()


def test_no_save_only_copies(tmp_path: Path) -> None:
    assert run(tmp_path, "vendor", "v", "--no-save").returncode == 0
    assert not (tmp_path / "connective.toml").exists()
    assert not (tmp_path / "connective.lock").exists()


@pytest.mark.parametrize("owner", ['[connective]\nsettings = "pyproject.toml"\n', ""])
def test_lock_without_its_settings_is_refused(tmp_path: Path, owner: str) -> None:
    lock = f"schema = 1\n{owner}"
    (tmp_path / "connective.lock").write_text(lock)
    out = run(tmp_path, "vendor", "v")
    assert out.returncode != 0
    assert "missing" in out.stderr
    assert (tmp_path / "connective.lock").read_text() == lock
    assert not (tmp_path / "v").exists()
    assert not (tmp_path / "connective.toml").exists()


def test_failed_sync_leaves_the_settings(tmp_path: Path) -> None:
    (tmp_path / "connective.toml").write_text("schema = 1\n")
    (tmp_path / "v").write_text("a file, not a directory")
    assert run(tmp_path, "vendor", "v").returncode != 0
    assert (tmp_path / "connective.toml").read_text() == "schema = 1\n"


def test_vendor_saves_when_resolve_keeps_a_relative_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    real = Path.resolve

    def like_windows_before_310(self: Path, strict: bool = False) -> Path:
        return self if not self.is_absolute() and not self.exists() else real(self, strict)

    monkeypatch.setattr(Path, "resolve", like_windows_before_310)
    monkeypatch.chdir(tmp_path)
    assert main(["vendor", "cmake/vendor"]) == 0
    assert (tmp_path / "connective.toml").is_file()
