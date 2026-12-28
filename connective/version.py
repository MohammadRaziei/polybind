"""
connective.version
~~~~~~~~~~~~~~~~
Version and git-tag manager, generalised from httpp's ``version.py``.

One source of truth per project, either

* a C/C++ header with ``#define <PREFIX>VERSION_MAJOR|MINOR|PATCH <N>``,
* a Python module with ``__version__ = "X.Y.Z"`` (what hatch reads through ``[tool.hatch.version] path``), or
* the static ``version = "X.Y.Z"`` of ``[project]`` in ``pyproject.toml``, or
* the ``version = "X.Y.Z"`` of ``[package]`` in ``Cargo.toml`` (``version.workspace = true`` follows
  ``[workspace.package]``), or a file with nothing but ``X.Y.Z``.

When ``[project]`` says ``dynamic = ["version"]``, the build backend's own setting says where the version is, and
connective follows it: hatch (``[tool.hatch.version] path``), maturin (``Cargo.toml``), setuptools
(``[tool.setuptools.dynamic] version`` with ``attr`` or ``file``), flit (the module), pdm
(``[tool.pdm.version] path``) and scikit-build-core (``[tool.scikit-build.metadata.version] input``).

Settings (``--file``, ``--prefix``, ``--tag-format``) can live in ``connective.toml`` or
``[tool.connective.version]`` of pyproject.toml; see :mod:`connective.config`.

Files that must repeat the version (``Cargo.toml``, ``build.zig.zon``, README snippets, ...) are listed as
``[[version.sync]]`` tables, each a ``file`` and a ``regex`` with the named group ``(?P<version>...)``; every
command that writes the version writes them too.

Usage::

    connective version                    show X.Y.Z
    connective version minor              show the minor part
    connective version major +            major += 1
    connective version patch +2           patch += 2
    connective version minor -5           minor -= 5 (never below 0)
    connective version patch 4            patch = 4
    connective version set 1.2.3          set the whole version (a leading v is fine)
    connective version tag                show the latest git tag
    connective version tag set            set the version from the latest tag
    connective version tag create [what]  commit and tag (major|minor|patch|X.Y.Z)
    connective version sync               write the version into the [[version.sync]] files
    connective version check              exit 1 if a [[version.sync]] file or the latest tag differs
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import textwrap
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from connective.config import load_config
from connective.errors import ConnectiveError

if TYPE_CHECKING:
    from connective.config import Config

    Source = "HeaderSource | PythonSource | PyprojectSource | CargoSource | PoetrySource | PlainFileSource"

PARTS = ("major", "minor", "patch")
DEFAULT_TAG_FORMAT = "v%s"

_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
_HEADER_SUFFIXES = (".h", ".hh", ".hpp", ".hxx")
_DEFINE_ANY = re.compile(
    r"^[ \t]*#[ \t]*define[ \t]+(\w*?)VERSION_MAJOR[ \t]+\(?\d+\)?", re.MULTILINE
)


class VersionError(ConnectiveError):
    """A problem the user can fix (bad input, missing source, git refused)."""


# ---------------------------------------------------------------------------
# Version value
# ---------------------------------------------------------------------------


@dataclass
class Version:
    major: int
    minor: int
    patch: int

    @classmethod
    def parse(cls, text: str) -> Version:
        m = _SEMVER.match(text.strip())
        if not m:
            raise VersionError(f"invalid version '{text}' (expected X.Y.Z)")
        return cls(*map(int, m.groups()))

    def __str__(self) -> str:
        return f"{self.major}.{self.minor}.{self.patch}"

    def get(self, part: str) -> int:
        return int(getattr(self, part))

    def set(self, part: str, value: int) -> None:
        setattr(self, part, max(0, value))

    def bump(self, part: str) -> None:
        """Semantic bump: raising a part resets the parts below it."""
        if part == "major":
            self.major, self.minor, self.patch = self.major + 1, 0, 0
        elif part == "minor":
            self.minor, self.patch = self.minor + 1, 0
        elif part == "patch":
            self.patch += 1
        else:
            raise VersionError(f"unknown part '{part}'")


def apply_value(version: Version, part: str, value: str) -> None:
    """``value`` is a number (set) or an offset: ``+``, ``-``, ``+N``, ``-N``."""
    if value in ("+", "-"):
        value += "1"
    try:
        number = int(value)
    except ValueError:
        raise VersionError(f"invalid value for {part}: '{value}'") from None
    if value[0] in "+-":
        version.set(part, version.get(part) + number)
    elif number < 0:
        raise VersionError(f"invalid value for {part}: '{value}'")
    else:
        version.set(part, number)


# ---------------------------------------------------------------------------
# Sources
# ---------------------------------------------------------------------------


class HeaderSource:
    """``#define <prefix>VERSION_MAJOR|MINOR|PATCH <N>`` (``(N)`` is accepted)."""

    def __init__(self, path: Path, prefix: str) -> None:
        self.path = path
        self.prefix = prefix

    def _regex(self, part: str) -> re.Pattern[str]:
        return re.compile(
            rf"^([ \t]*#[ \t]*define[ \t]+{re.escape(self.prefix)}VERSION_{part.upper()}"
            r"[ \t]+\(?)(\d+)(\)?)",
            re.MULTILINE,
        )

    def read(self) -> Version:
        text = self.path.read_text(encoding="utf-8")
        values = []
        for part in PARTS:
            m = self._regex(part).search(text)
            if not m:
                raise VersionError(
                    f"{self.path}: no '#define {self.prefix}VERSION_{part.upper()} <N>'"
                )
            values.append(int(m.group(2)))
        return Version(*values)

    def write(self, version: Version) -> None:
        text = self.path.read_text(encoding="utf-8")
        for part in PARTS:
            text = self._regex(part).sub(
                lambda m, p=part: f"{m.group(1)}{version.get(p)}{m.group(3)}", text, count=1
            )
        self.path.write_text(text, encoding="utf-8")


class PythonSource:
    """``__version__ = "X.Y.Z"`` at the top level of a Python module, the file of ``[tool.hatch.version] path``.

    The names are the ones hatch looks for by default (``__version__`` and ``VERSION``, in any case). The value must
    be ``X.Y.Z``; quotes, an annotation, a trailing comment and line endings stay as they are.
    """

    _LINE = re.compile(
        r"""^((?:__version__|VERSION)(?:[ \t]*:[^=\n]+)?[ \t]*=[ \t]*)(["'])(\d+\.\d+\.\d+)(["'])""",
        re.MULTILINE | re.IGNORECASE,
    )

    def __init__(self, path: Path) -> None:
        self.path = path

    def _match(self, text: str) -> re.Match[str]:
        found = list(self._LINE.finditer(text))
        if not found:
            raise VersionError(f"{self.path}: no top-level '__version__ = \"X.Y.Z\"' found")
        if len(found) > 1:
            raise VersionError(f"{self.path}: several top-level '__version__' assignments; keep one")
        return found[0]

    def read(self) -> Version:
        return Version.parse(self._match(self.path.read_text(encoding="utf-8")).group(3))

    def write(self, version: Version) -> None:
        data = self.path.read_bytes().decode("utf-8")  # bytes, so line endings survive
        m = self._match(data)
        start, end = m.span(3)
        self.path.write_bytes((data[:start] + str(version) + data[end:]).encode("utf-8"))


class PyprojectSource:
    """The static ``version = "X.Y.Z"`` line of the ``[project]`` table."""

    _LINE = re.compile(r"""^(\s*version\s*=\s*)(["'])([^"']*)(["'])(.*)$""")
    _TABLES: tuple[str, ...] = ("[project]",)

    def __init__(self, path: Path) -> None:
        self.path = path

    def _missing(self) -> VersionError:
        return VersionError(
            f"{self.path}: no static 'version = \"X.Y.Z\"' in [project] "
            "(is it dynamic? then use --file with the header that defines it)"
        )

    def _locate(self, lines: list[str]) -> int:
        # The tables are tried in order, so a version of the first one wins over the later ones.
        for wanted in self._TABLES:
            table = ""
            for i, line in enumerate(lines):
                stripped = line.strip()
                if stripped.startswith("["):
                    table = stripped.split("#")[0].strip()
                elif table == wanted and self._LINE.match(line):
                    return i
        raise self._missing()

    def has_static_version(self) -> bool:
        try:
            self._locate(self.path.read_text(encoding="utf-8").splitlines())
        except VersionError:
            return False
        return True

    def read(self) -> Version:
        lines = self.path.read_text(encoding="utf-8").splitlines()
        m = self._LINE.match(lines[self._locate(lines)])
        assert m is not None
        return Version.parse(m.group(3))

    def write(self, version: Version) -> None:
        text = self.path.read_text(encoding="utf-8")
        lines = text.splitlines(keepends=True)
        i = self._locate([ln.rstrip("\r\n") for ln in lines])
        m = self._LINE.match(lines[i].rstrip("\r\n"))
        assert m is not None
        ending = lines[i][len(lines[i].rstrip("\r\n")) :]
        lines[i] = f"{m.group(1)}{m.group(2)}{version}{m.group(4)}{m.group(5)}{ending}"
        self.path.write_text("".join(lines), encoding="utf-8")



class CargoSource(PyprojectSource):
    """The ``version = "X.Y.Z"`` line of ``[package]`` in ``Cargo.toml``.

    This is where maturin takes the version of a Python project that says ``dynamic = ["version"]``. A crate that
    inherits it (``version.workspace = true``) has no line of its own in ``[package]``, so the one of
    ``[workspace.package]`` is used.
    """

    _TABLES = ("[package]", "[workspace.package]")

    def _missing(self) -> VersionError:
        return VersionError(
            f"{self.path}: no static 'version = \"X.Y.Z\"' in [package] or [workspace.package]"
        )


class PoetrySource(PyprojectSource):
    """The ``version = "X.Y.Z"`` line of ``[tool.poetry]`` (poetry before 2.0, or without a ``[project]`` table)."""

    _TABLES = ("[tool.poetry]",)

    def _missing(self) -> VersionError:
        return VersionError(f"{self.path}: no static 'version = \"X.Y.Z\"' in [tool.poetry]")


class PlainFileSource:
    """A file that holds nothing but ``X.Y.Z`` (``VERSION``, ``version.txt``): setuptools reads it through ``file =``."""

    TEXT = re.compile(r"^(\s*v?)(\d+\.\d+\.\d+)(\s*)$")

    def __init__(self, path: Path) -> None:
        self.path = path

    def _match(self, text: str) -> re.Match[str]:
        m = self.TEXT.match(text)
        if m is None:
            raise VersionError(f"{self.path}: expected nothing but 'X.Y.Z' in the file")
        return m

    def read(self) -> Version:
        return Version.parse(self._match(self.path.read_text(encoding="utf-8")).group(2))

    def write(self, version: Version) -> None:
        data = self.path.read_bytes().decode("utf-8")  # bytes, so line endings survive
        start, end = self._match(data).span(2)
        self.path.write_bytes((data[:start] + str(version) + data[end:]).encode("utf-8"))


# ---------------------------------------------------------------------------
# Files that repeat the version: [[version.sync]]
# ---------------------------------------------------------------------------


@dataclass
class SyncTarget:
    """One ``[[version.sync]]`` table: a file and a regex with the named group ``version``."""

    file: str
    regex: re.Pattern[str]
    expect: int = 1


def sync_targets(config: Config) -> list[SyncTarget]:
    tables = config.get("version", "sync", [])
    return [SyncTarget(t["file"], re.compile(t["regex"]), t.get("expect", 1)) for t in tables]


def _sync_text(root: Path, file: str) -> str:
    path = root / file
    if not path.is_file():
        raise VersionError(f"file not found: {path} (version.sync)")
    return path.read_bytes().decode("utf-8")  # bytes, so line endings survive


def _sync_matches(target: SyncTarget, text: str) -> list[re.Match[str]]:
    found = list(target.regex.finditer(text.replace("\r\n", "\n")))  # so that `$` works in a CRLF file
    if len(found) != target.expect:
        raise VersionError(
            f"{target.file}: the regex {target.regex.pattern!r} matched {len(found)} time(s), "
            f"expected {target.expect} (version.sync)"
        )
    for match in found:
        if match.start("version") < 0:
            raise VersionError(
                f"{target.file}: the group 'version' of {target.regex.pattern!r} did not take part in a match"
            )
    return found


def _span_in(text: str, match: re.Match[str]) -> tuple[int, int]:
    """The span of the version of ``match``, which was found with LF line ends, in ``text`` as it is."""
    start, end = match.span("version")
    for found in re.finditer("\r\n", text):
        if found.start() < start:  # one "\r" more before the version
            start, end = start + 1, end + 1
        elif found.start() < end:
            end += 1
    return start, end


def plan_sync(root: Path, targets: list[SyncTarget], version: Version) -> dict[Path, str]:
    """The new text of every file that has to change. Nothing is written, so a failing table changes no file."""
    texts: dict[Path, str] = {}
    original: dict[Path, str] = {}
    for target in targets:
        path = root / target.file
        if path not in texts:
            original[path] = texts[path] = _sync_text(root, target.file)
        text = texts[path]
        for match in reversed(_sync_matches(target, text)):
            start, end = _span_in(text, match)
            text = text[:start] + str(version) + text[end:]
        texts[path] = text
    return {path: text for path, text in texts.items() if text != original[path]}


def write_plan(plan: dict[Path, str]) -> None:
    for path, text in plan.items():
        path.write_bytes(text.encode("utf-8"))


def check_sync(root: Path, targets: list[SyncTarget], version: Version) -> list[str]:
    """One line per match that holds another version than ``version``."""
    problems: list[str] = []
    for target in targets:
        for match in _sync_matches(target, _sync_text(root, target.file)):
            value = match.group("version")
            if value != str(version):
                problems.append(f"{target.file}: {value} (expected {version})")
    return problems


def sync_files(root: Path, targets: list[SyncTarget]) -> list[Path]:
    files: list[Path] = []
    for target in targets:
        path = root / target.file
        if path not in files:
            files.append(path)
    return files


def _show(root: Path, path: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def _header_candidates(root: Path) -> list[Path]:
    found: list[Path] = []
    for base, pattern in ((root / "include", "**/*"), (root, "*")):
        if base.is_dir():
            found += [
                p
                for p in sorted(base.glob(pattern))
                if p.is_file()
                and p.suffix in _HEADER_SUFFIXES
                and _DEFINE_ANY.search(p.read_text(encoding="utf-8", errors="ignore"))
            ]
    return sorted(set(found))


# ---------------------------------------------------------------------------
# A dynamic version: ask the build backend where it reads the version from
# ---------------------------------------------------------------------------


def _table_lines(pyproject: Path, table: str) -> list[str]:
    """The lines of ``[table]``, found line by line so that no TOML reader is needed."""
    found: list[str] = []
    inside = False
    for line in pyproject.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            inside = stripped.split("#")[0].strip() == f"[{table}]"
        elif inside:
            found.append(line)
    return found


def _has_table(pyproject: Path, prefix: str) -> bool:
    """Whether ``[prefix]`` or one of its sub-tables is there."""
    for line in pyproject.read_text(encoding="utf-8").splitlines():
        head = line.strip().split("#")[0].strip()
        if head == f"[{prefix}]" or head.startswith(f"[{prefix}."):
            return True
    return False


def _toml_string(pyproject: Path, table: str, key: str) -> str | None:
    """The string value of ``key`` in ``[table]``."""
    pattern = re.compile(rf"""^\s*{re.escape(key)}\s*=\s*(["'])([^"']+)\1""")
    for line in _table_lines(pyproject, table):
        m = pattern.match(line)
        if m:
            return m.group(2)
    return None


def _module_file(root: Path, module: str) -> Path | None:
    """The file of a dotted module name: ``pkg/__init__.py`` or ``pkg.py``, in the project or under ``src/``."""
    relative = Path(*module.split("."))
    for base in (root, root / "src"):
        for candidate in (base / relative / "__init__.py", base / relative.with_suffix(".py")):
            if candidate.is_file():
                return candidate
    return None


def _file_source(path: Path, label: str) -> Source:
    """The source for a file a backend names (a module, a manifest, a plain file), whatever it is."""
    if not path.is_file():
        raise VersionError(f"file not found: {path} ({label})")
    return detect_source(path.parent, path)


def _module_source(root: Path, module: str, label: str) -> Source:
    path = _module_file(root, module)
    if path is None:
        raise VersionError(f"no module file for '{module}' under {root} or {root / 'src'} ({label})")
    return _file_source(path, label)


def _backend(pyproject: Path) -> str:
    return _toml_string(pyproject, "build-system", "build-backend") or ""


def _from_hatch(pyproject: Path) -> Source | None:
    """hatchling: ``[tool.hatch.version] path`` names a module with ``__version__``."""
    name = _toml_string(pyproject, "tool.hatch.version", "path")
    return _file_source(pyproject.parent / name, "[tool.hatch.version] path") if name else None


def _from_maturin(pyproject: Path) -> Source | None:
    """maturin: the ``version`` of ``Cargo.toml`` (``[tool.maturin] manifest-path`` names another manifest)."""
    if "maturin" not in _backend(pyproject) and not _has_table(pyproject, "tool.maturin"):
        return None
    name = _toml_string(pyproject, "tool.maturin", "manifest-path") or "Cargo.toml"
    return _file_source(pyproject.parent / name, "maturin manifest")


_SETUPTOOLS_KEY = re.compile(r"""\b(attr|file)\s*=\s*(["'])([^"']+)\2""")


def _from_setuptools(pyproject: Path) -> Source | None:
    """setuptools: ``[tool.setuptools.dynamic] version = {attr = "pkg.__version__"}`` or ``{file = "VERSION"}``."""
    spec = None
    for line in _table_lines(pyproject, "tool.setuptools.dynamic"):
        m = re.match(r"^\s*version\s*=\s*\{(.*)\}", line)
        if m:
            spec = m.group(1)
            break
    if spec is None:
        spec = "\n".join(_table_lines(pyproject, "tool.setuptools.dynamic.version")) or None
    found = _SETUPTOOLS_KEY.search(spec) if spec else None
    if found is None:
        return None
    kind, value = found.group(1), found.group(3)
    label = f"[tool.setuptools.dynamic] version {kind}"
    if kind == "file":
        return _file_source(pyproject.parent / value, label)
    return _module_source(pyproject.parent, value.rpartition(".")[0], label)


def _from_flit(pyproject: Path) -> Source | None:
    """flit: ``__version__`` of the module (``[tool.flit.module] name``, else the project name)."""
    if "flit" not in _backend(pyproject):
        return None
    name = _toml_string(pyproject, "tool.flit.module", "name")
    name = name or (_toml_string(pyproject, "project", "name") or "").replace("-", "_")
    return _module_source(pyproject.parent, name, "flit module") if name else None


def _from_pdm(pyproject: Path) -> Source | None:
    """pdm-backend: ``[tool.pdm.version] source = "file"`` and ``path``."""
    if _toml_string(pyproject, "tool.pdm.version", "source") != "file":
        return None
    name = _toml_string(pyproject, "tool.pdm.version", "path")
    return _file_source(pyproject.parent / name, "[tool.pdm.version] path") if name else None


def _from_skbuild(pyproject: Path) -> Source | None:
    """scikit-build-core: ``[tool.scikit-build.metadata.version] input`` names the file the provider reads."""
    name = _toml_string(pyproject, "tool.scikit-build.metadata.version", "input")
    return _file_source(pyproject.parent / name, "[tool.scikit-build.metadata.version] input") if name else None


_LOCATORS = (_from_hatch, _from_maturin, _from_setuptools, _from_flit, _from_pdm, _from_skbuild)


def _uses_git_tags(pyproject: Path) -> bool:
    """setuptools-scm, hatch-vcs, pdm's scm source: the version is made from a git tag, no file holds it."""
    text = pyproject.read_text(encoding="utf-8")
    return (
        any(name in text for name in ("setuptools_scm", "setuptools-scm", "hatch-vcs", "hatch_vcs", "versioningit"))
        or _toml_string(pyproject, "tool.hatch.version", "source") == "vcs"
        or _toml_string(pyproject, "tool.pdm.version", "source") == "scm"
    )


def _pyproject_source(pyproject: Path) -> Source:
    static = PyprojectSource(pyproject)
    if static.has_static_version():
        return static
    poetry = PoetrySource(pyproject)
    if poetry.has_static_version():
        return poetry
    for locate in _LOCATORS:
        found = locate(pyproject)
        if found is not None:
            return found
    if _uses_git_tags(pyproject):
        raise VersionError(
            f"{pyproject}: the version is made from a git tag (setuptools-scm, hatch-vcs, ...), "
            "so no file holds it; tag a release instead, or use --file with a file that holds it"
        )
    return static  # reading it raises the error that explains what is missing


def detect_source(root: Path, file: Path | None = None, prefix: str | None = None) -> Source:
    """Pick the version source: ``--file``, else a header under include/, else pyproject (its static version, or
    the file its build backend names when the version is dynamic: hatch, maturin, setuptools, flit, pdm,
    scikit-build-core), else a bare ``Cargo.toml``."""
    if file is not None:
        path = file if file.is_absolute() else root / file
        if not path.is_file():
            raise VersionError(f"file not found: {path}")
        if path.name.lower() == "cargo.toml":
            return CargoSource(path)
        if path.suffix == ".toml":
            return PyprojectSource(path)
        if path.suffix == ".py":
            return PythonSource(path)
        text = path.read_text(encoding="utf-8", errors="ignore")
        if path.suffix not in _HEADER_SUFFIXES and PlainFileSource.TEXT.match(text):
            return PlainFileSource(path)
        if prefix is None:
            m = _DEFINE_ANY.search(text)
            if not m:
                raise VersionError(f"{path}: no '#define ...VERSION_MAJOR <N>' found")
            prefix = m.group(1)
        return HeaderSource(path, prefix)

    headers = _header_candidates(root)
    if len(headers) > 1:
        names = ", ".join(str(h.relative_to(root)) for h in headers)
        raise VersionError(f"several headers define a version ({names}); choose with --file")
    if headers:
        return detect_source(root, headers[0], prefix)

    pyproject = root / "pyproject.toml"
    if pyproject.is_file():
        return _pyproject_source(pyproject)
    cargo = root / "Cargo.toml"
    if cargo.is_file():
        return CargoSource(cargo)
    raise VersionError(f"no version source found in {root}; use --file")


def project_source(root: Path) -> Source:
    """The version source for a build backend that asks for a *dynamic* version (``[project].dynamic = ["version"]``).

    The settings (``[version]``) are the same as for the command line. ``pyproject.toml`` cannot be the source here: a
    dynamic version is by definition not written in it (a ``Cargo.toml`` can).
    """
    config = load_config(root)
    name = config.get("version", "file")
    source = detect_source(root, Path(name) if name else None, config.get("version", "prefix"))
    if type(source) is PyprojectSource:
        raise VersionError(
            "the version is dynamic, so it cannot come from a pyproject.toml; "
            "put it in a header (#define <PREFIX>VERSION_MAJOR/MINOR/PATCH) or a Python module "
            "(__version__ = \"X.Y.Z\") or a Cargo.toml and set version.file if it is not found"
        )
    return source


def project_version(root: Path) -> Version:
    return project_source(root).read()


# ---------------------------------------------------------------------------
# Git
# ---------------------------------------------------------------------------


def _git(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            ["git", *args], cwd=root, capture_output=True, text=True, check=False
        )
    except FileNotFoundError:
        raise VersionError("git is not installed") from None
    if check and result.returncode != 0:
        raise VersionError(f"git {' '.join(args)}: {result.stderr.strip() or 'failed'}")
    return result


def git_last_tag(root: Path) -> str | None:
    result = _git(root, "describe", "--tags", "--abbrev=0", check=False)
    return result.stdout.strip() or None if result.returncode == 0 else None


def tag_name(version: Version, fmt: str) -> str:
    if "%s" not in fmt:
        raise VersionError(f"invalid tag format '{fmt}' (needs %s)")
    return fmt.replace("%s", str(version), 1)


def parse_tag(tag: str, fmt: str) -> Version:
    """``v1.2.3`` for the default format. A bare ``1.2.3`` is accepted too."""
    pre, _, post = fmt.partition("%s")
    if tag.startswith(pre) and tag.endswith(post) and len(tag) >= len(pre) + len(post):
        body = tag[len(pre) : len(tag) - len(post)]
        if _SEMVER.match(body):
            return Version.parse(body)
    if _SEMVER.match(tag):
        return Version.parse(tag)
    raise VersionError(f"tag '{tag}' does not match format '{fmt}'")


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def _resolve_target(args: argparse.Namespace, current: Version) -> Version:
    value = args.value
    target = Version(current.major, current.minor, current.patch)
    if value is None:
        return target
    if value in PARTS:
        target.bump(value)
        return target
    return Version.parse(value.lstrip("v"))


def cmd_show(args: argparse.Namespace, source: Source) -> int:
    version = source.read()
    print(version.get(args.part) if args.part else version)
    return 0


def _write_everywhere(args: argparse.Namespace, source: Source, version: Version, done: str, dry: str) -> None:
    """Write ``version`` to the source and every sync file; with ``--dry-run`` only say what would change.

    The sync files are planned first, so a table that fails (a regex that no longer matches) stops the command
    before the source or any other file is touched.
    """
    plan = plan_sync(args.root, args.sync, version)
    if args.dry_run:
        print(f"{dry} {version}")
        for path in plan:
            print(f"Would update {_show(args.root, path)}")
        return
    source.write(version)
    write_plan(plan)
    print(f"{done} {version}")
    for path in plan:
        print(f"Updated {_show(args.root, path)}")


def cmd_part(args: argparse.Namespace, source: Source) -> int:
    version = source.read()
    if args.value is None:
        print(version.get(args.part))
        return 0
    apply_value(version, args.part, args.value)
    _write_everywhere(args, source, version, "Version updated to", "Would update version to")
    return 0


def cmd_set(args: argparse.Namespace, source: Source) -> int:
    version = Version.parse(args.value.lstrip("v"))
    _write_everywhere(args, source, version, "Version updated to", "Would update version to")
    return 0


def cmd_sync(args: argparse.Namespace, source: Source) -> int:
    version = source.read()
    if not args.sync:
        print("no [[version.sync]] files are configured")
        return 0
    plan = plan_sync(args.root, args.sync, version)
    if not plan:
        print(f"{len(sync_files(args.root, args.sync))} file(s) already at {version}")
        return 0
    verb = "Would update" if args.dry_run else "Updated"
    if not args.dry_run:
        write_plan(plan)
    for path in plan:
        print(f"{verb} {_show(args.root, path)}")
    return 0


def cmd_tag(args: argparse.Namespace, source: Source) -> int:
    root: Path = args.root
    action = args.action

    if action is None:
        tag = git_last_tag(root)
        print(tag if tag else "No git tags found")
        return 0

    if action == "set":
        tag = git_last_tag(root)
        if not tag:
            raise VersionError("No git tags found")
        version = parse_tag(tag, args.tag_format)
        _write_everywhere(args, source, version, "Version set from tag ->", "Would set version from tag to")
        return 0

    # create
    version = _resolve_target(args, source.read())
    name = tag_name(version, args.tag_format)
    if _git(root, "rev-parse", "-q", "--verify", f"refs/tags/{name}", check=False).returncode == 0:
        raise VersionError(f"tag {name} already exists")
    paths = [str(source.path), *map(str, sync_files(root, args.sync))]
    if args.dry_run:
        plan = plan_sync(root, args.sync, version)
        print(f"Would write {version} to {', '.join(_show(root, Path(p)) for p in paths)}, commit them and tag {name}")
        for path in plan:
            print(f"Would update {_show(root, path)}")
        return 0
    plan = plan_sync(root, args.sync, version)
    source.write(version)
    write_plan(plan)
    _git(root, "add", "--", *paths)
    _git(root, "commit", "--allow-empty", "-m", f"Release {version}", "--", *paths)
    _git(root, "tag", name)
    print(f"Committed and tagged {name}")
    return 0


def cmd_check(args: argparse.Namespace, source: Source) -> int:
    version = source.read()
    status = 0
    for problem in check_sync(args.root, args.sync, version):
        print(problem, file=sys.stderr)
        status = 1
    tag = git_last_tag(args.root)
    if not tag:
        print("No git tags found", file=sys.stderr)
        return 1
    tagged = parse_tag(tag, args.tag_format)
    if tagged != version:
        print(f"version {version} does not match latest tag {tag}", file=sys.stderr)
        return 1
    if status == 0:
        print(f"version {version} matches tag {tag}")
    return status


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _add_common(parser: argparse.ArgumentParser, *, sub: bool) -> None:
    """Options valid before *and* after the subcommand (subparsers must not reset them)."""
    d = argparse.SUPPRESS

    def default(value: object) -> object:
        return d if sub else value

    parser.add_argument(
        "--root", type=Path, default=default(Path.cwd()), help="project directory (default: cwd)"
    )
    parser.add_argument(
        "--file", type=Path, default=default(None),
        help="version source: a header with VERSION_MAJOR/MINOR/PATCH defines, a .py module with __version__, pyproject.toml, Cargo.toml or a file with nothing but X.Y.Z",
    )
    parser.add_argument(
        "--prefix", default=default(None),
        help="define prefix before VERSION_MAJOR, e.g. HTTPP_ (default: detected)",
    )
    parser.add_argument(
        "--tag-format", default=default(None),
        help="git tag format, %%s is the version (default: v%%s)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", default=default(False),
        help="say what would change; write nothing",
    )


def _run(args: argparse.Namespace) -> int:
    """Settings: command line > connective.toml > [tool.connective] in pyproject.toml > built-in default."""
    args.root = args.root.resolve()
    config = load_config(args.root)
    file = args.file
    if file is None and config.get("version", "file"):
        file = Path(config.get("version", "file"))
    prefix = args.prefix if args.prefix is not None else config.get("version", "prefix")
    args.tag_format = args.tag_format or config.get("version", "tag-format") or DEFAULT_TAG_FORMAT
    args.sync = sync_targets(config)
    return int(args.handler(args, detect_source(args.root, file, prefix)))


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``connective version``."""
    parser = subs.add_parser(
        "version",
        help="show, change and tag the project version",
        description="Show, change and tag the project version.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(__doc__.split("Usage::")[1]),
    )
    _add_common(parser, sub=False)
    parser.set_defaults(func=_run, handler=cmd_show, part=None)
    subs = parser.add_subparsers(dest="command", metavar="COMMAND")

    for part in PARTS:
        p = subs.add_parser(part, help=f"show or change the {part} version")
        _add_common(p, sub=True)
        p.add_argument("value", nargs="?", help="a number (set) or an offset: + - +N -N")
        p.set_defaults(handler=cmd_part, part=part)

    set_ = subs.add_parser("set", help="set the whole version: X.Y.Z")
    _add_common(set_, sub=True)
    set_.add_argument("value", metavar="X.Y.Z", help="the new version (a leading v is fine)")
    set_.set_defaults(handler=cmd_set)

    tag = subs.add_parser("tag", help="show the latest git tag; set / create")
    _add_common(tag, sub=True)
    tag.set_defaults(handler=cmd_tag, action=None, value=None)
    tag_subs = tag.add_subparsers(dest="action", metavar="ACTION")
    tag_subs.add_parser("set", help="set the version from the latest tag").set_defaults(
        handler=cmd_tag
    )
    create = tag_subs.add_parser("create", help="write the version, commit it, tag it")
    create.add_argument("value", nargs="?", help="major | minor | patch | X.Y.Z")
    create.set_defaults(handler=cmd_tag)
    for p in tag_subs.choices.values():
        _add_common(p, sub=True)

    sync = subs.add_parser("sync", help="write the version into the [[version.sync]] files")
    _add_common(sync, sub=True)
    sync.set_defaults(handler=cmd_sync)

    check = subs.add_parser("check", help="exit 1 when a [[version.sync]] file or the latest tag differs")
    _add_common(check, sub=True)
    check.set_defaults(handler=cmd_check)
