"""tests/test_version_python.py: ``connective version`` with a Python module (``__version__``) as the source.

This is the layout hatch projects use: ``dynamic = ["version"]`` and ``[tool.hatch.version] path = "pkg/__about__.py"``.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from connective.cli import main as cli_main
from connective.version import (
    PyprojectSource,
    PythonSource,
    VersionError,
    detect_source,
    project_source,
)
from tests.test_metadata import entry_points_dir, in_project, needs_hatchling, wheel_metadata

ABOUT = '__version__ = "0.6.0"\n'

HATCH_PYPROJECT = """\
[build-system]
requires = ["hatchling"]
build-backend = "hatchling.build"

[project]
name = "demo"
dynamic = ["version"]

[tool.hatch.version]
path = "demo/__about__.py"

[tool.hatch.build.targets.wheel]
packages = ["demo"]
"""


@pytest.fixture
def hatch_project(tmp_path: Path) -> Path:
    (tmp_path / "demo").mkdir()
    (tmp_path / "demo" / "__init__.py").write_text("")
    (tmp_path / "demo" / "__about__.py").write_text(ABOUT)
    (tmp_path / "pyproject.toml").write_text(HATCH_PYPROJECT)
    return tmp_path


def run(root: Path, *args: str) -> int:
    return cli_main(["version", "--root", str(root), *args])


def source_of(tmp_path: Path, text: str) -> PythonSource:
    path = tmp_path / "mod.py"
    path.write_bytes(text.encode())
    return PythonSource(path)


# ---------------------------------------------------------------------------- the source itself


@pytest.mark.parametrize(
    "line",
    [
        '__version__ = "1.2.3"',
        "__version__ = '1.2.3'",
        '__version__: str = "1.2.3"  # keep this comment',
        '__version__="1.2.3"',
        'VERSION = "1.2.3"',
        '__VERSION__ = "1.2.3"',
    ],
)
def test_read_and_write_change_only_the_number(tmp_path: Path, line: str) -> None:
    source = source_of(tmp_path, f'"""doc"""\n\n{line}\n\nother = "9.9.9"\n')
    assert str(source.read()) == "1.2.3"
    source.write(type(source.read()).parse("4.5.6"))
    assert source.path.read_text() == f'"""doc"""\n\n{line.replace("1.2.3", "4.5.6")}\n\nother = "9.9.9"\n'


def test_line_endings_survive(tmp_path: Path) -> None:
    source = source_of(tmp_path, 'a = 1\r\n__version__ = "1.2.3"\r\nb = 2\r\n')
    source.write(type(source.read()).parse("1.2.4"))
    assert source.path.read_bytes() == b'a = 1\r\n__version__ = "1.2.4"\r\nb = 2\r\n'


@pytest.mark.parametrize(
    "text",
    [
        "x = 1\n",  # nothing
        '__version__ = "1.2.3.dev1"\n',  # not X.Y.Z
        '__version__ = "1.2"\n',
        '    __version__ = "1.2.3"\n',  # not top level (inside an if or a class)
        '__version__ = get_version()\n',
    ],
)
def test_no_top_level_version(tmp_path: Path, text: str) -> None:
    with pytest.raises(VersionError, match="no top-level"):
        source_of(tmp_path, text).read()


def test_several_assignments_are_an_error(tmp_path: Path) -> None:
    with pytest.raises(VersionError, match="several"):
        source_of(tmp_path, '__version__ = "1.2.3"\nVERSION = "1.2.3"\n').read()


# ---------------------------------------------------------------------------- detection


def test_a_py_file_is_a_python_source(tmp_path: Path) -> None:
    (tmp_path / "v.py").write_text(ABOUT)
    assert isinstance(detect_source(tmp_path, Path("v.py")), PythonSource)


def test_the_hatch_path_is_found_when_the_version_is_dynamic(hatch_project: Path) -> None:
    source = detect_source(hatch_project)
    assert isinstance(source, PythonSource)
    assert source.path == hatch_project / "demo" / "__about__.py"


def test_a_static_project_version_wins_over_a_hatch_path(hatch_project: Path) -> None:
    text = HATCH_PYPROJECT.replace('dynamic = ["version"]', 'version = "7.8.9"')
    (hatch_project / "pyproject.toml").write_text(text)
    assert isinstance(detect_source(hatch_project), PyprojectSource)


def test_a_header_wins_over_a_hatch_path(hatch_project: Path) -> None:
    (hatch_project / "include").mkdir()
    (hatch_project / "include" / "d.h").write_text("#define D_VERSION_MAJOR 1\n")
    assert not isinstance(detect_source(hatch_project), PythonSource)


def test_the_hatch_path_must_exist(hatch_project: Path) -> None:
    (hatch_project / "demo" / "__about__.py").unlink()
    with pytest.raises(VersionError, match=r"\[tool.hatch.version\] path"):
        detect_source(hatch_project)


def test_other_tables_with_a_path_are_not_the_hatch_path(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "x"\ndynamic = ["version"]\n\n[tool.other]\npath = "nope.py"\n'
    )
    assert isinstance(detect_source(tmp_path), PyprojectSource)  # then the usual "is it dynamic?" error


# ---------------------------------------------------------------------------- commands


def test_show_bump_and_set(hatch_project: Path, capsys: pytest.CaptureFixture[str]) -> None:
    about = hatch_project / "demo" / "__about__.py"
    assert run(hatch_project) == 0
    assert capsys.readouterr().out.strip() == "0.6.0"
    assert run(hatch_project, "minor", "+") == 0
    assert about.read_text() == '__version__ = "0.7.0"\n'
    assert run(hatch_project, "set", "v1.0.0") == 0
    assert about.read_text() == '__version__ = "1.0.0"\n'
    assert run(hatch_project, "patch", "2", "--dry-run") == 0
    assert about.read_text() == '__version__ = "1.0.0"\n'


def test_pyproject_is_not_touched(hatch_project: Path) -> None:
    before = (hatch_project / "pyproject.toml").read_text()
    assert run(hatch_project, "major", "+") == 0
    assert (hatch_project / "pyproject.toml").read_text() == before


def test_explicit_file_setting(tmp_path: Path) -> None:
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "_v.py").write_text(ABOUT)
    (tmp_path / "connective.toml").write_text('schema = 1\n[version]\nfile = "pkg/_v.py"\n')
    assert run(tmp_path, "patch", "+") == 0
    assert (tmp_path / "pkg" / "_v.py").read_text() == '__version__ = "0.6.1"\n'


def test_sync_files_follow_a_python_source(hatch_project: Path) -> None:
    (hatch_project / "README.md").write_text("pip install demo==0.6.0\n")
    (hatch_project / "connective.toml").write_text(
        'schema = 1\n[[version.sync]]\nfile = "README.md"\nregex = "demo==(?P<version>[0-9.]+)"\n'
    )
    assert run(hatch_project, "minor", "+") == 0
    assert (hatch_project / "README.md").read_text() == "pip install demo==0.7.0\n"
    (hatch_project / "README.md").write_text("pip install demo==0.1.0\n")
    assert run(hatch_project, "sync") == 0
    assert (hatch_project / "README.md").read_text() == "pip install demo==0.7.0\n"


@pytest.fixture
def git_hatch_project(hatch_project: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for key, value in {
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t",
    }.items():
        monkeypatch.setenv(key, value)
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "init"]):
        subprocess.run(["git", *cmd], cwd=hatch_project, check=True, capture_output=True)
    return hatch_project


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout.strip()


def test_tag_create_commits_the_python_file(git_hatch_project: Path) -> None:
    assert run(git_hatch_project, "tag", "create", "minor") == 0
    assert git(git_hatch_project, "describe", "--tags", "--abbrev=0") == "v0.7.0"
    assert git(git_hatch_project, "show", "--name-only", "--format=", "HEAD") == "demo/__about__.py"
    assert run(git_hatch_project, "check") == 0


# ---------------------------------------------------------------------------- the dynamic version (hatch)


def test_a_dynamic_version_may_come_from_a_python_module(hatch_project: Path) -> None:
    assert str(project_source(hatch_project).read()) == "0.6.0"


def test_a_dynamic_version_from_the_version_file_setting(tmp_path: Path) -> None:
    (tmp_path / "v.py").write_text(ABOUT)
    (tmp_path / "connective.toml").write_text('schema = 1\n[version]\nfile = "v.py"\n')
    assert str(project_source(tmp_path).read()) == "0.6.0"


@needs_hatchling
def test_hatch_builds_with_the_python_version(tmp_path: Path) -> None:
    root = tmp_path / "p"
    (root / "demo").mkdir(parents=True)
    (root / "demo" / "__init__.py").write_text("")
    (root / "demo" / "__about__.py").write_text('__version__ = "2.3.4"\n')
    (root / "connective.toml").write_text('schema = 1\n[version]\nfile = "demo/__about__.py"\n')
    (root / "pyproject.toml").write_text(
        HATCH_PYPROJECT.replace('path = "demo/__about__.py"', 'source = "connective"')
    )
    dist = tmp_path / "dist"
    out = in_project(root, f"import hatchling.build as b; print(b.build_wheel({str(dist)!r}))", entry_points_dir(tmp_path))
    assert out.returncode == 0, out.stdout + out.stderr
    assert "Version: 2.3.4" in wheel_metadata(dist / out.stdout.splitlines()[-1])


@needs_hatchling
def test_hatch_set_version_writes_the_python_file(tmp_path: Path) -> None:
    root = tmp_path / "p"
    (root / "demo").mkdir(parents=True)
    (root / "demo" / "__about__.py").write_text('__version__ = "2.3.4"\n')
    (root / "connective.toml").write_text('schema = 1\n[version]\nfile = "demo/__about__.py"\n')
    (root / "pyproject.toml").write_text(
        HATCH_PYPROJECT.replace('path = "demo/__about__.py"', 'source = "connective"')
    )
    code = """
        from hatchling.metadata.core import ProjectMetadata
        from hatchling.plugin.manager import PluginManager
        ProjectMetadata(".", PluginManager()).hatch.version.source.set_version("2.4.0", {})
        print("done")
    """
    out = in_project(root, code, entry_points_dir(tmp_path))
    assert out.returncode == 0, out.stdout + out.stderr
    assert (root / "demo" / "__about__.py").read_text() == '__version__ = "2.4.0"\n'
