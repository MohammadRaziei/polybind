"""tests/test_version_dynamic.py: ``connective version`` follows the build backend to the file that holds a dynamic version."""

from __future__ import annotations

from pathlib import Path

import pytest

from connective.cli import main as cli_main
from connective.version import (
    PlainFileSource,
    PoetrySource,
    PythonSource,
    VersionError,
    detect_source,
)

ABOUT = '__version__ = "1.2.3"\n'


def make(tmp_path: Path, pyproject: str, files: dict[str, str]) -> Path:
    (tmp_path / "pyproject.toml").write_text(pyproject)
    for name, text in files.items():
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return tmp_path


def run(root: Path, *args: str) -> int:
    return cli_main(["version", "--root", str(root), *args])


SETUPTOOLS = """\
[build-system]
requires = ["setuptools"]
build-backend = "setuptools.build_meta"

[project]
name = "demo"
dynamic = ["version"]

{dynamic}
"""


@pytest.mark.parametrize(
    ("dynamic", "files", "where"),
    [
        ('[tool.setuptools.dynamic]\nversion = { attr = "demo.__version__" }', {"demo/__init__.py": ABOUT}, "demo/__init__.py"),
        ('[tool.setuptools.dynamic]\nversion = {attr = "demo.__version__"}', {"src/demo/__init__.py": ABOUT}, "src/demo/__init__.py"),
        ('[tool.setuptools.dynamic.version]\nattr = "demo.__version__"', {"demo.py": ABOUT}, "demo.py"),
        ('[tool.setuptools.dynamic.version]\nattr = "demo.sub.__version__"', {"demo/sub.py": ABOUT}, "demo/sub.py"),
    ],
)
def test_setuptools_attr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], dynamic: str, files: dict[str, str], where: str
) -> None:
    root = make(tmp_path, SETUPTOOLS.format(dynamic=dynamic), files)
    assert run(root) == 0
    assert capsys.readouterr().out.strip() == "1.2.3"
    assert run(root, "minor", "+") == 0
    assert (root / where).read_text() == '__version__ = "1.3.3"\n'


def test_setuptools_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make(
        tmp_path,
        SETUPTOOLS.format(dynamic='[tool.setuptools.dynamic]\nversion = { file = "VERSION" }'),
        {"VERSION": "0.9.1\n"},
    )
    assert isinstance(detect_source(root), PlainFileSource)
    assert run(root) == 0
    assert capsys.readouterr().out.strip() == "0.9.1"
    assert run(root, "patch", "+") == 0
    assert (root / "VERSION").read_text() == "0.9.2\n"


def test_setuptools_module_missing(tmp_path: Path) -> None:
    root = make(tmp_path, SETUPTOOLS.format(dynamic='[tool.setuptools.dynamic]\nversion = { attr = "nope.__version__" }'), {})
    with pytest.raises(VersionError, match="no module file for 'nope'"):
        detect_source(root)


FLIT = """\
[build-system]
requires = ["flit_core>=3.2"]
build-backend = "flit_core.buildapi"

[project]
name = "my-demo"
dynamic = ["version", "description"]
{extra}
"""


def test_flit_uses_the_project_name(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make(tmp_path, FLIT.format(extra=""), {"my_demo/__init__.py": ABOUT})
    assert run(root) == 0
    assert capsys.readouterr().out.strip() == "1.2.3"


def test_flit_module_name(tmp_path: Path) -> None:
    root = make(tmp_path, FLIT.format(extra='\n[tool.flit.module]\nname = "other"'), {"src/other.py": ABOUT})
    source = detect_source(root)
    assert isinstance(source, PythonSource)
    assert source.path == root / "src" / "other.py"


def test_pdm_file_source(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make(
        tmp_path,
        '[build-system]\nrequires = ["pdm-backend"]\nbuild-backend = "pdm.backend"\n\n[project]\nname = "demo"\n'
        'dynamic = ["version"]\n\n[tool.pdm.version]\nsource = "file"\npath = "src/demo/__init__.py"\n',
        {"src/demo/__init__.py": ABOUT},
    )
    assert run(root) == 0
    assert capsys.readouterr().out.strip() == "1.2.3"


def test_scikit_build_core_regex_input(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make(
        tmp_path,
        '[build-system]\nrequires = ["scikit-build-core"]\nbuild-backend = "scikit_build_core.build"\n\n'
        '[project]\nname = "demo"\ndynamic = ["version"]\n\n[tool.scikit-build.metadata.version]\n'
        'provider = "scikit_build_core.metadata.regex"\ninput = "src/demo/_version.py"\n',
        {"src/demo/_version.py": ABOUT},
    )
    assert run(root) == 0
    assert capsys.readouterr().out.strip() == "1.2.3"


def test_poetry_static_version(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = make(
        tmp_path,
        '[build-system]\nrequires = ["poetry-core"]\nbuild-backend = "poetry.core.masonry.api"\n\n'
        '[tool.poetry]\nname = "demo"\nversion = "4.5.6"  # note\n\n[tool.poetry.dependencies]\npython = "^3.9"\n',
        {},
    )
    assert isinstance(detect_source(root), PoetrySource)
    assert run(root) == 0
    assert capsys.readouterr().out.strip() == "4.5.6"
    assert run(root, "set", "5.0.0") == 0
    assert 'version = "5.0.0"  # note' in (root / "pyproject.toml").read_text()


@pytest.mark.parametrize(
    "extra",
    [
        '\n[tool.setuptools_scm]\n',
        '\n[tool.hatch.version]\nsource = "vcs"\n',
        '\n[tool.pdm.version]\nsource = "scm"\n',
    ],
)
def test_git_tag_versions_explain_themselves(tmp_path: Path, extra: str) -> None:
    root = make(
        tmp_path,
        '[build-system]\nrequires = ["x"]\nbuild-backend = "x.y"\n\n[project]\nname = "demo"\ndynamic = ["version"]\n' + extra,
        {},
    )
    with pytest.raises(VersionError, match="git tag"):
        detect_source(root).read()


def test_a_plain_version_file_with_file_option(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "version.txt").write_bytes(b"v2.0.0\r\n")
    assert run(tmp_path, "--file", "version.txt", "major", "+") == 0
    assert (tmp_path / "version.txt").read_bytes() == b"v3.0.0\r\n"


def test_a_plain_file_with_other_text_is_an_error(tmp_path: Path) -> None:
    (tmp_path / "VERSION").write_text("version 1.2.3 and more\n")
    with pytest.raises(VersionError):
        detect_source(tmp_path, Path("VERSION"))


def test_nothing_found_still_explains(tmp_path: Path) -> None:
    root = make(tmp_path, '[project]\nname = "demo"\ndynamic = ["version"]\n', {})
    with pytest.raises(VersionError, match="no static"):
        detect_source(root).read()
