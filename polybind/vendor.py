"""
polybind.vendor
~~~~~~~~~~~~~~~
``polybind vendor DIR``: copy the C++ dispatch helpers (the headers and their CMake config) into a project, for a build
that must not need polybind installed. ``polybind vendor --check DIR`` says whether that copy is still the one of the
installed polybind.

The copy is ``DIR/polybind/`` (``dispatch.hpp``, ``nanobind.hpp``, ``polybind-config.cmake``) and a stamp file
``VENDORED`` with the polybind version and the sha256 of every file. The CMake config is the same file as in the
installed package: it finds the headers next to itself, so ``include(DIR/polybind/polybind-config.cmake)`` gives the
target ``polybind::polybind`` with the include path ``DIR``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

from polybind.errors import PolybindError

PACKAGE = Path(__file__).resolve().parent
STAMP = "VENDORED"

# (path in the installed package, name in the copy)
FILES: tuple[tuple[Path, str], ...] = (
    (PACKAGE / "include" / "polybind" / "dispatch.hpp", "dispatch.hpp"),
    (PACKAGE / "include" / "polybind" / "nanobind.hpp", "nanobind.hpp"),
    (PACKAGE / "cmake" / "polybind-config.cmake", "polybind-config.cmake"),
)
# ``--deps``: the dependency resolver too, and the settings it reads as JSON (CMake cannot read TOML), so that a build
# needs no Python: ``include(DIR/polybind/PolybindDeps.cmake)`` and ``polybind_deps_load(JSON DIR/polybind/deps.json)``.
RESOLVER = (PACKAGE / "cmake" / "PolybindDeps.cmake", "PolybindDeps.cmake")
SNAPSHOT = "deps.json"


def _snapshot(root: Path) -> str:
    """The text of ``deps.json``: what ``polybind deps export`` gives for the project in ``root``, lock included."""
    from polybind.config import load_config  # noqa: PLC0415 (only --deps needs them)
    from polybind.deps import check_lock, export, load_dependencies  # noqa: PLC0415
    from polybind.lock import Lock, read_lock  # noqa: PLC0415

    deps = load_dependencies(load_config(root))
    lock_path = root / "polybind.lock"
    lock = read_lock(lock_path) if lock_path.is_file() else Lock()
    _warnings, errors = check_lock(deps, lock)
    if errors:
        raise PolybindError("; ".join(errors))
    return json.dumps(export(deps, lock), indent=2) + "\n"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _own_version() -> str:
    from polybind.cli import _get_version

    return _get_version()


def _stamp_text(version: str, hashes: dict[str, str]) -> str:
    lines = [f"polybind {version}", ""]
    lines += [f"{digest}  {name}" for name, digest in sorted(hashes.items())]
    return "\n".join(lines) + "\n"


_STAMP_VERSION = re.compile(r"^polybind (\S+)$")
_STAMP_HASH = re.compile(r"^([0-9a-f]{64})  (\S+)$")


def _read_stamp(path: Path) -> tuple[str, dict[str, str]]:
    """The version and the hashes written by :func:`vendor`; a stamp that is not that is an error."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise PolybindError(f"{path}: cannot be read ({exc})") from exc
    head = _STAMP_VERSION.match(lines[0]) if lines else None
    hashes = {}
    for line in lines[2:]:
        match = _STAMP_HASH.match(line)
        if not match:
            head = None
            break
        hashes[match.group(2)] = match.group(1)
    if head is None or len(lines) < 3 or lines[1] != "" or not hashes:
        raise PolybindError(f"{path}: not a polybind VENDORED stamp")
    return head.group(1), hashes


def vendor(directory: Path, deps_root: Path | None = None) -> list[str]:
    """Copy the helpers to ``directory/polybind``; return the names written. ``deps_root``: also the resolver and the snapshot."""
    files = FILES + ((RESOLVER,) if deps_root else ())
    for source, _name in files:
        if not source.is_file():
            raise PolybindError(f"{source}: missing from the installed polybind (reinstall it)")
    snapshot = _snapshot(deps_root) if deps_root else None
    target = directory / "polybind"
    target.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for source, name in files:
        shutil.copyfile(source, target / name)
        hashes[name] = _sha256(source)
    if snapshot is not None:
        (target / SNAPSHOT).write_text(snapshot, encoding="utf-8")
        hashes[SNAPSHOT] = hashlib.sha256(snapshot.encode("utf-8")).hexdigest()
    (target / STAMP).write_text(_stamp_text(_own_version(), hashes), encoding="utf-8")
    return list(hashes)


def check(directory: Path, deps_root: Path | None = None) -> list[str]:
    """What is wrong with the copy in ``directory/polybind``: empty when it is the installed polybind's, byte for byte.

    A copy made with ``--deps`` (the stamp lists ``deps.json``) is also compared with the settings of ``deps_root`` now:
    a changed ``pyproject.toml``/``polybind.toml`` or a new ``polybind.lock`` makes the snapshot stale."""
    target = directory / "polybind"
    stamp = target / STAMP
    if not stamp.is_file():
        raise PolybindError(f"{target}: no {STAMP} stamp, so this is not a copy made by `polybind vendor`")
    version, stamped = _read_stamp(stamp)
    problems: list[str] = []
    sources = {name: source for source, name in (*FILES, RESOLVER)}
    for name in stamped.keys() | {n for _s, n in FILES}:
        path = target / name
        if not path.is_file():
            problems.append(f"{name}: missing")
        elif _sha256(path) != stamped.get(name):
            problems.append(f"{name}: changed since it was copied (the stamp has another hash)")
        elif name in sources and _sha256(path) != _sha256(sources[name]):
            problems.append(f"{name}: from polybind {version}, the installed one differs (run `polybind vendor` again)")
    if (
        SNAPSHOT in stamped
        and deps_root is not None
        and (target / SNAPSHOT).is_file()
        and (target / SNAPSHOT).read_text(encoding="utf-8") != _snapshot(deps_root)
    ):
        problems.append(f"{SNAPSHOT}: the settings or the lock of {deps_root} changed (run `polybind vendor --deps` again)")
    return problems


def cmd_vendor(args: argparse.Namespace) -> int:
    deps_root = args.root if args.deps else None
    if args.check:
        problems = check(args.directory, deps_root)
        if problems:
            for problem in problems:
                print(f"polybind vendor: {problem}")
            return 1
        print(f"{args.directory / 'polybind'}: up to date with polybind {_own_version()}")
        return 0
    names = vendor(args.directory, deps_root)
    print(f"polybind {_own_version()}: wrote {', '.join(names)} to {args.directory / 'polybind'}")
    return 0


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``polybind vendor``."""
    p = subs.add_parser(
        "vendor",
        help="copy the C++ dispatch helpers (headers and CMake config) into a project",
        description="Copy the C++ dispatch helpers into DIR/polybind (dispatch.hpp, nanobind.hpp, polybind-config.cmake)\n"
        "and a VENDORED stamp, for a project that must build without polybind installed. In CMake:\n"
        "  include(DIR/polybind/polybind-config.cmake)\n"
        "  target_link_libraries(my_module PRIVATE polybind::polybind)\n"
        "With --deps, PolybindDeps.cmake and deps.json come too (no Python at configure time):\n"
        "  include(DIR/polybind/PolybindDeps.cmake)\n"
        "  polybind_deps_load(JSON DIR/polybind/deps.json)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("directory", metavar="DIR", type=Path, help="where to put the polybind/ directory (the include path)")
    p.add_argument(
        "--check", action="store_true",
        help="write nothing: exit 1 if the copy in DIR is missing a file, was changed, or is not the installed polybind's",
    )
    p.add_argument(
        "--deps", action="store_true",
        help="also copy PolybindDeps.cmake and write deps.json (the settings and lock of --root), so that CMake resolves the "
        "dependencies with no Python; with --check, deps.json is compared with the settings now",
    )
    p.add_argument("--root", type=Path, default=Path.cwd(), help="project directory for --deps (default: cwd)")
    p.set_defaults(func=cmd_vendor)
