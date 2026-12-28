"""tests/test_version_cargo.py: ``connective version`` with a ``Cargo.toml`` as the source.

This is the layout maturin projects use: ``dynamic = ["version"]`` in ``[project]`` and the version in ``[package]``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from connective.cli import main as cli_main
from connective.version import (
    CargoSource,
    PyprojectSource,
    VersionError,
    detect_source,
    project_source,
)

CARGO = """\
[package]
name = "demo"
version = "0.4.2"  # keep this comment
edition = "2021"

[dependencies]
serde = { version = "1.0" }
"""

MATURIN_PYPROJECT = """\
[build-system]
requires = ["maturin>=1.7,<2.0"]
build-backend = "maturin"

[project]
name = "demo"
# the version is read from Cargo.toml by maturin
dynamic = ["version"]
"""


@pytest.fixture
def maturin_project(tmp_path: Path) -> Path:
    (tmp_path / "pyproject.toml").write_text(MATURIN_PYPROJECT)
    (tmp_path / "Cargo.toml").write_text(CARGO)
    return tmp_path


def run(root: Path, *args: str) -> int:
    return cli_main(["version", "--root", str(root), *args])


def test_detected_from_a_maturin_pyproject(maturin_project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(maturin_project) == 0
    assert capsys.readouterr().out.strip() == "0.4.2"
    assert isinstance(detect_source(maturin_project), CargoSource)


def test_file_option_reads_cargo_toml(maturin_project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(maturin_project, "--file", "Cargo.toml") == 0
    assert capsys.readouterr().out.strip() == "0.4.2"


def test_writing_changes_only_the_number(maturin_project: Path) -> None:
    pyproject = (maturin_project / "pyproject.toml").read_text()
    assert run(maturin_project, "minor", "+") == 0
    assert (maturin_project / "Cargo.toml").read_text() == CARGO.replace('"0.4.2"', '"0.5.2"')
    assert (maturin_project / "pyproject.toml").read_text() == pyproject


def test_set_writes_the_whole_version(maturin_project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(maturin_project, "set", "1.2.3") == 0
    assert 'version = "1.2.3"  # keep this comment' in (maturin_project / "Cargo.toml").read_text()
    assert capsys.readouterr().out
    assert run(maturin_project) == 0


def test_dependency_versions_are_not_touched(maturin_project: Path) -> None:
    assert run(maturin_project, "major", "+") == 0
    text = (maturin_project / "Cargo.toml").read_text()
    assert 'serde = { version = "1.0" }' in text


def test_manifest_path_of_maturin(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        MATURIN_PYPROJECT + '\n[tool.maturin]\nmanifest-path = "crates/demo/Cargo.toml"\n'
    )
    (tmp_path / "crates" / "demo").mkdir(parents=True)
    (tmp_path / "crates" / "demo" / "Cargo.toml").write_text(CARGO)
    source = detect_source(tmp_path)
    assert isinstance(source, CargoSource)
    assert source.path == tmp_path / "crates" / "demo" / "Cargo.toml"
    assert str(source.read()) == "0.4.2"


def test_workspace_inherited_version(tmp_path: Path) -> None:
    path = tmp_path / "Cargo.toml"
    path.write_text(
        '[workspace.package]\nversion = "2.0.1"\n\n[package]\nname = "demo"\nversion.workspace = true\n'
    )
    source = CargoSource(path)
    assert str(source.read()) == "2.0.1"
    source.write(source.read().__class__.parse("2.1.0"))
    assert 'version = "2.1.0"' in path.read_text()
    assert "version.workspace = true" in path.read_text()


def test_package_version_wins_over_workspace(tmp_path: Path) -> None:
    path = tmp_path / "Cargo.toml"
    path.write_text('[workspace.package]\nversion = "9.9.9"\n\n[package]\nname = "demo"\nversion = "1.0.0"\n')
    assert str(CargoSource(path).read()) == "1.0.0"


def test_static_pyproject_version_still_wins(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        MATURIN_PYPROJECT.replace('dynamic = ["version"]', 'version = "3.0.0"')
    )
    (tmp_path / "Cargo.toml").write_text(CARGO)
    assert isinstance(detect_source(tmp_path), PyprojectSource)
    assert str(detect_source(tmp_path).read()) == "3.0.0"


def test_bare_cargo_project(tmp_path: Path) -> None:
    (tmp_path / "Cargo.toml").write_text(CARGO)
    assert isinstance(detect_source(tmp_path), CargoSource)


def test_missing_manifest_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(MATURIN_PYPROJECT)
    with pytest.raises(VersionError, match="maturin manifest"):
        detect_source(tmp_path)


def test_cargo_without_a_version_is_an_error(tmp_path: Path) -> None:
    path = tmp_path / "Cargo.toml"
    path.write_text('[package]\nname = "demo"\n')
    with pytest.raises(VersionError, match=r"\[package\]"):
        CargoSource(path).read()


def test_tag_create_commits_cargo_toml(maturin_project: Path) -> None:
    import subprocess

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", *args], cwd=maturin_project, capture_output=True, text=True, check=True
        ).stdout

    git("init", "-q")
    git("config", "user.email", "t@example.com")
    git("config", "user.name", "t")
    git("add", ".")
    git("commit", "-q", "-m", "init")
    assert run(maturin_project, "tag", "create", "minor") == 0
    assert git("tag").split() == ["v0.5.0"]
    assert git("status", "--porcelain").strip() == ""


def test_project_source_accepts_cargo(maturin_project: Path) -> None:
    assert isinstance(project_source(maturin_project), CargoSource)
