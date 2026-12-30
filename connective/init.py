"""
connective.init
~~~~~~~~~~~~~
``connective init``: adopt connective in a project that already has a ``pyproject.toml`` (and usually CMake).

A project that has ``vendor.path`` is initialised already: ``--add-missing`` adds what is not there.
Only text is added; what is written by hand is never changed. Where a setting already exists, the suggestion is put
beside it as a comment. CMake files are not edited: the lines to add are printed.
"""

from __future__ import annotations

import argparse
import json
import re
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from connective import sync, vendor
from connective.config import CONFIG_FILE, PYPROJECT_FILE, load_config, read_toml
from connective.errors import ConnectiveError
from connective.version import HeaderSource, _header_candidates, detect_source

_MARK = "# connective init:"
_KEY = r"""(?:[A-Za-z0-9_-]+|"[^"\n]*"|'[^'\n]*')"""
_HEADER = re.compile(rf"^\s*\[\[?\s*({_KEY}(?:\s*\.\s*{_KEY})*)\s*\]\]?\s*(?:#.*)?$")
_TOKEN = re.compile(r'"""[\s\S]*?"""|\'\'\'[\s\S]*?\'\'\'|"(?:\\.|[^"\\\n])*"|\'[^\'\n]*\'|\#[^\n]*|[\[\]{},]|\s+|[^\s"\'#\[\]{},]+')
_CONNECTIVE = re.compile(r"^\s*connective(?![A-Za-z0-9._-])", re.IGNORECASE)

_DEPS_TEMPLATE = """\
{mark} a native dependency; uncomment and edit (or: connective deps add NAME --target NAME::NAME)
# [{p}deps.mylib]
# version-spec = "~=1.0"
# targets = ["mylib::mylib"]
# runtime = true   # also needs "dependencies" in [project].dynamic and the connective.metadata provider
#
# [{p}deps.mylib.python]
# package = "mylib"
#
# [{p}deps.mylib.fetch]
# url = "https://github.com/user/mylib.git\""""


def _table_of(line: str) -> str | None:
    match = _HEADER.match(line)
    return ".".join(k.strip("\"'") for k in re.findall(_KEY, match[1])) if match else None


class Document:
    """A TOML file as text, edited only by inserting."""

    def __init__(self, text: str) -> None:
        self.newline = "\r\n" if "\r\n" in text else "\n"
        self.text = text.replace("\r\n", "\n")

    def tables(self) -> Iterator[tuple[str, int, int]]:
        """``(name, start of the header line, end of the table)``; the name of the top level is ``""``."""
        name, start, offset, depth = "", 0, 0, 0
        for line in self.text.splitlines(keepends=True):
            found = _table_of(line.rstrip("\n")) if depth == 0 else None
            if found is not None:
                yield name, start, offset
                name, start = found, offset
            else:
                for token in _TOKEN.findall(line):  # a "[x]" inside a multiline array is not a header
                    depth += {"[": 1, "{": 1, "]": -1, "}": -1}.get(token, 0)
            offset += len(line)
        yield name, start, offset

    def key(self, table: str, key: str) -> re.Match[str] | None:
        """The ``key =`` of ``table``."""
        pattern = re.compile(rf"(?m)^[ \t]*{re.escape(key)}[ \t]*=[ \t]*")
        for name, start, end in self.tables():
            if name == table and (match := pattern.search(self.text, start, end)):
                return match
        return None

    def insert(self, at: int, piece: str) -> None:
        self.text = self.text[:at] + piece + self.text[at:]

    def under(self, table: str, lines: str) -> None:
        """Put ``lines`` right below the header of ``table``, which is added at the end when it is not there."""
        for name, start, _ in self.tables():
            if name == table and table:
                at = self.text.find("\n", start)
                if at < 0:
                    self.text += "\n"
                    at = len(self.text) - 1
                self.insert(at + 1, lines + "\n")
                return
        self.append(f"[{table}]\n{lines}")

    def append(self, block: str) -> None:
        head = self.text.rstrip("\n")
        self.text = (head + "\n\n" if head else "") + block + "\n"

    def add_item(self, table: str, key: str, value: str) -> bool:
        """Add a string to the array ``key`` of ``table``; False when there is no such array."""
        match = self.key(table, key)
        if not match or not self.text.startswith("[", match.end()):
            return False
        depth, last = 0, None
        for token in _TOKEN.finditer(self.text, match.end()):
            char = token[0]
            if char in "[{":
                depth += 1
            elif char in "]}":
                depth -= 1
                if depth == 0:
                    break
            if not char.isspace() and not char.startswith("#"):
                last = token
        else:
            return False
        assert last is not None
        close = token.start()
        item = json.dumps(value) if '"' not in value else f"'{value}'"
        if "\n" not in self.text[match.end() : close]:
            comma = "" if last[0] == "[" else (" " if last[0] == "," else ", ")
            self.insert(close, comma + item)
            return True
        line = self.text.rfind("\n", 0, close) + 1
        previous = self.text.rfind("\n", 0, last.start()) + 1
        indent = re.match(r"[ \t]*", self.text[previous:])[0] if last[0] != "[" else "    "  # type: ignore[index]
        self.insert(line, f"{indent}{item},\n")
        if last[0] not in "[,":
            self.insert(last.end(), ",")
        return True


def _toml(text: str) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "trial.toml"
        path.write_bytes(text.encode("utf-8"))
        return read_toml(path)


def _keeps(old: Any, new: Any) -> bool:
    """Whether everything of ``old`` is still in ``new`` (arrays may have grown at the end)."""
    if isinstance(old, dict):
        return isinstance(new, dict) and all(k in new and _keeps(v, new[k]) for k, v in old.items())
    if isinstance(old, list):
        return isinstance(new, list) and len(new) >= len(old) and all(map(_keeps, old, new))
    return bool(old == new)


def _header_version(root: Path, notes: list[str]) -> str | None:
    file = load_config(root).get("version", "file")
    if file:
        source = detect_source(root, Path(file), load_config(root).get("version", "prefix"))
    else:
        headers = _header_candidates(root)
        if len(headers) > 1:
            names = ", ".join(str(h.relative_to(root).as_posix()) for h in headers)
            notes.append(f"version: several headers define one ({names}); set version.file")
        if len(headers) != 1:
            return None
        source = detect_source(root, headers[0])
    return str(source.read()) if isinstance(source, HeaderSource) else None


def _version(root: Path, doc: Document, data: dict[str, Any], notes: list[str]) -> None:
    project = data.get("project", {})
    static, dynamic = project.get("version"), project.get("dynamic", [])
    if "version" in dynamic:
        notes.append("version: already dynamic, left as it is")
        return
    header = _header_version(root, notes)
    if header is None:
        where = f"pyproject.toml ({static})" if static else "not found"
        notes.append(f"version: {where}")
        return
    if static is not None:
        if static != header:
            raise ConnectiveError(f"the header says version {header}, pyproject.toml says {static}: make them agree first")
        notes.append(f"version: {header} is in the header and in pyproject.toml; to keep only the header, replace the "
                     '`version` line of [project] with dynamic = ["version"] and run connective init again')
        return
    backend = data.get("build-system", {}).get("build-backend", "")
    if not backend.startswith(("scikit_build_core", "hatchling")) or "project" not in data:
        notes.append(f"version: {header} from the header; a dynamic version needs scikit-build-core or hatchling")
        return
    if not doc.add_item("project", "dynamic", "version"):
        doc.under("project", 'dynamic = ["version"]')
    if backend.startswith("hatchling"):
        doc.under("tool.hatch.version", 'source = "connective"')
    else:
        providers = data.get("tool", {}).get("dynamic-metadata", [])
        if not any(p.get("provider") == "connective.metadata" for p in providers if isinstance(p, dict)):
            doc.append('[[tool.dynamic-metadata]]\nprovider = "connective.metadata"')
    notes.append(f"version: {header}, read from the header (dynamic)")


def _cibuildwheel(doc: Document, requirement: str, notes: list[str]) -> None:
    before = f'pip install "{requirement}"'
    repair = "connective repair -w {dest_dir} {wheel}"
    for key, command in (("before-build", before), ("repair-wheel-command", repair)):
        found = []  # (table, the existing value or None)
        for name, start, end in list(doc.tables()):
            if name != "tool.cibuildwheel" and not name.startswith("tool.cibuildwheel."):
                continue
            match = re.compile(rf"(?m)^[ \t]*{key}[ \t]*=[ \t]*").search(doc.text, start, end)
            if match:
                found.append((name, match))
        for name, match in reversed(found):  # from the end, so the earlier positions stay right
            block = doc.text[: match.start()].rstrip("\n").rsplit("\n", 2)[-2:]
            line = doc.text[match.start() : doc.text.find("\n", match.end()) % (len(doc.text) + 1)]
            if any(b.startswith(_MARK) for b in block) or "connective repair" in line or "connective[repair]" in line:
                continue
            suggestion = command
            if key == "before-build":
                try:
                    old = _toml(line)[key]
                except (ConnectiveError, KeyError):
                    old = None
                if isinstance(old, str) and "\n" not in old:
                    suggestion = f"{old} && {command}"
            doc.insert(match.start(), f"{_MARK} suggested (merge with the line below)\n# {key} = {_string(suggestion)}\n")
            notes.append(f"[{name}] already has {key}: a suggestion is in a comment above it")
        if not any(name == "tool.cibuildwheel" for name, _ in found):
            doc.under("tool.cibuildwheel", f"{key} = {_string(command)}")


def _string(value: str) -> str:
    return f"'{value}'" if '"' in value and "'" not in value else json.dumps(value)


def _modules(deps: bool, dispatch: bool) -> list[str]:
    return (["deps"] if deps else []) + (["dispatch", "nanobind"] if dispatch else [])


def plan(root: Path, deps: bool, dispatch: bool) -> tuple[dict[Path, str], list[str]]:
    """The files to write (path -> new text) and what to tell the user."""
    pyproject = root / PYPROJECT_FILE
    if not pyproject.is_file():
        raise ConnectiveError(f"{root}: no {PYPROJECT_FILE}; connective init adds connective to an existing project")
    original = pyproject.read_bytes().decode("utf-8")
    doc, data, notes = Document(original), _toml(original), []
    requirement = f"connective>={vendor._own_version()}"

    _version(root, doc, data, notes)
    # connective is needed at build time only for something: a dependency, the dispatch helpers or the version provider
    needed = deps or dispatch or "connective.metadata" in doc.text or 'source = "connective"' in doc.text
    requires = data.get("build-system", {}).get("requires")
    if not needed:
        pass
    elif requires is None:
        notes.append(f'no [build-system] requires: choose a build backend and add "{requirement}" to it')
    elif old := [item for item in requires if _CONNECTIVE.match(item)]:
        if requirement not in (item.replace(" ", "") for item in old):
            notes.append(f"[build-system] asks for {old[0]!r}, installed is {vendor._own_version()}: see connective upgrade")
    elif not doc.add_item("build-system", "requires", requirement):
        notes.append(f'add "{requirement}" to [build-system] requires')

    if deps:  # `connective repair` is about the libraries of dependencies
        _cibuildwheel(doc, f"connective[repair]>={vendor._own_version()}", notes)

    dotfile = root / CONFIG_FILE
    own = Document(dotfile.read_bytes().decode("utf-8")) if dotfile.is_file() else doc
    prefix = "" if dotfile.is_file() else "tool.connective."
    config = load_config(root).data
    if not dotfile.is_file() and "connective" not in data.get("tool", {}):
        own.append("[tool.connective]\nschema = 1")
    if (deps or dispatch) and "path" not in config.get("vendor", {}):
        lines = 'path = "cmake/vendor"'
        if "modules" not in config.get("vendor", {}):
            lines += f"\nmodules = {json.dumps(_modules(deps, dispatch))}"
        own.under(f"{prefix}vendor", lines)
    if deps and not config.get("deps") and f"# [{prefix}deps.mylib]" not in own.text:
        own.append(_DEPS_TEMPLATE.format(mark=_MARK, p=prefix))
    if (deps or dispatch) and f"# [{prefix}test]" not in own.text and not config.get("test"):
        own.append(f'# [{prefix}test]\n# targets = ["cpp", "python"]   # default: whatever tests the project has')

    changes = {}
    for path, document in [(pyproject, doc), *([(dotfile, own)] if own is not doc else [])]:
        old = path.read_bytes().decode("utf-8")
        if document.text == old.replace("\r\n", "\n"):
            continue
        if not _keeps(_toml(old), _toml(document.text)):
            raise ConnectiveError(f"{path.name}: the layout of this file cannot be edited safely; add connective by hand")
        changes[path] = document.text.replace("\n", document.newline)
    return changes, notes


def _cmake_lines(path: str, deps: bool, dispatch: bool) -> list[str]:
    base = f"${{CMAKE_CURRENT_SOURCE_DIR}}/{path}/connective"
    lines = []
    if deps:
        lines += [f'include("{base}/ConnectiveDeps.cmake")', 'connective_deps_load(ROOT "${CMAKE_CURRENT_SOURCE_DIR}")']
    if dispatch:
        lines += [f'include("{base}/connective-config.cmake")', "target_link_libraries(<module> PRIVATE connective::connective)"]
    return lines


def _pybind11_only(root: Path) -> bool:
    requires = read_toml(root / PYPROJECT_FILE).get("build-system", {}).get("requires", [])
    names = {re.split(r"[^A-Za-z0-9._-]", item.strip(), maxsplit=1)[0].lower() for item in requires}
    return "pybind11" in names and "nanobind" not in names


def cmd_init(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    config = load_config(root)
    path = config.get("vendor", "path")
    if path is not None and not args.add_missing:
        raise ConnectiveError(f"already initialised (vendor.path = '{path}'): use connective sync or connective upgrade, "
                            "or connective init --add-missing to add what is not there")
    # settings that already choose win over the flags
    chosen = path is not None or config.get("vendor", "modules") is not None
    modules = vendor.selected_modules(config) if chosen else ()
    deps = "deps" in modules if chosen else not args.no_deps
    dispatch = not args.no_dispatch and (not chosen or "dispatch" in modules)
    pybind11 = dispatch and _pybind11_only(root) if (root / PYPROJECT_FILE).is_file() else False
    dispatch = dispatch and not pybind11
    # nothing to vendor: no dependency resolver and no dispatch helpers (--no-deps --no-dispatch)
    vendored = path is not None or deps or dispatch
    changes, notes = plan(root, deps, dispatch)
    # before anything is written: a vendored file that was changed by hand stops the whole command
    if vendored:
        target = root / (path or "cmake/vendor") / "connective"
        sync._refuse_edited(target, sync._recorded(sync._lock(root), target), sync._sources(modules if chosen else tuple(_modules(deps, dispatch))), False)
    for file, text in changes.items():
        if not args.dry_run:
            file.write_bytes(text.encode("utf-8"))
        print(f"{'would change' if args.dry_run else 'changed'} {file.name}")
    if vendored and not args.dry_run:
        print(f"synced {', '.join(sync.sync(root))}")
    for note in notes:
        print(f"note: {note}")
    if pybind11:
        print("note: the C++ dispatch helpers are for nanobind only; their CMake lines are left out")
    lines = _cmake_lines(path or "cmake/vendor", deps, dispatch)
    if lines:
        print("\nAdd to CMakeLists.txt (it is not edited for you):\n  " + "\n  ".join(lines))
    return 0


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``connective init``."""
    text = "add connective to an existing project (settings, version, cibuildwheel, vendored copy)"
    p = subs.add_parser("init", help=text, description=text)
    p.add_argument("--root", type=Path, default=Path.cwd(), help="project directory (default: cwd)")
    p.add_argument("--add-missing", action="store_true", help="for an initialised project: add what is not there")
    p.add_argument("--dry-run", action="store_true", help="write nothing: say what would change")
    p.add_argument("--no-deps", action="store_true", help="no native dependency resolver, no template for one")
    p.add_argument("--no-dispatch", action="store_true", help="do not vendor the C++ dispatch helpers")
    p.set_defaults(func=cmd_init)
