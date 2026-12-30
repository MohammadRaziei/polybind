"""
connective.vendor
~~~~~~~~~~~~~~~
``connective vendor DIR``: copy the C++ dispatch helpers (the headers and their CMake config) into a project, for a build
that must not need connective installed. ``connective vendor --check DIR`` says whether that copy is still the one of the
installed connective.

The copy is ``DIR/connective/`` (``dispatch.hpp``, ``nanobind.hpp``, ``connective-config.cmake``) and a stamp file
``VENDORED`` with the connective version and the sha256 of every file. The CMake config is the same file as in the
installed package: it finds the headers next to itself, so ``include(DIR/connective/connective-config.cmake)`` gives the
target ``connective::connective`` with the include path ``DIR``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

from connective.config import Config
from connective.errors import ConnectiveError

PACKAGE = Path(__file__).resolve().parent
STAMP = "VENDORED"

# (path in the installed package, name in the copy)
FILES: tuple[tuple[Path, str], ...] = (
    (PACKAGE / "include" / "connective" / "dispatch.hpp", "dispatch.hpp"),
    (PACKAGE / "include" / "connective" / "nanobind.hpp", "nanobind.hpp"),
    (PACKAGE / "cmake" / "connective-config.cmake", "connective-config.cmake"),
)
# ``--deps``: the dependency resolver too, and the settings it reads as JSON (CMake cannot read TOML), so that a build
# needs no Python: ``include(DIR/connective/ConnectiveDeps.cmake)`` and ``connective_deps_load() (reads connective.lock)``.
RESOLVER = (PACKAGE / "cmake" / "ConnectiveDeps.cmake", "ConnectiveDeps.cmake")

# the names of `vendor.modules`, and the files each one brings
MODULES: dict[str, tuple[str, ...]] = {
    "deps": ("ConnectiveDeps.cmake",),
    "dispatch": ("dispatch.hpp", "connective-config.cmake"),
    "nanobind": ("nanobind.hpp",),
}
_NEEDS = {"nanobind": ("dispatch",)}  # nanobind.hpp includes dispatch.hpp


def selected_modules(config: Config) -> tuple[str, ...]:
    """The modules the settings ask for, with what they need."""
    chosen = config.get("vendor", "modules")
    if chosen is None:
        raise ConnectiveError(f"vendor.modules is not set: list what to vendor ({', '.join(MODULES)})")
    wanted = set(chosen).union(*(_NEEDS.get(name, ()) for name in chosen))
    return tuple(name for name in MODULES if name in wanted)


def module_files(modules: tuple[str, ...]) -> tuple[tuple[Path, str], ...]:
    """(path in the installed package, name in the copy) of the files of ``modules``."""
    names = {name for module in modules for name in MODULES[module]}
    return tuple((source, name) for source, name in (*FILES, RESOLVER) if name in names)


def _lock_problem(root: Path) -> str | None:
    """Why connective.lock cannot serve a build with no Python, or None."""
    from connective.config import load_config  # noqa: PLC0415 (only --deps needs them)
    from connective.deps import declared_settings, load_dependencies  # noqa: PLC0415
    from connective.lock import Lock, declared_fingerprint, read_lock  # noqa: PLC0415

    lock_path = root / "connective.lock"
    lock = read_lock(lock_path) if lock_path.is_file() else Lock()
    deps = load_dependencies(load_config(root))
    if lock.settings != declared_settings(deps) or (lock.settings and lock.declared != declared_fingerprint(root, lock.owner)):
        return "connective.lock: the recorded settings are missing or out of date (run `connective vendor --deps`)"
    return None


def _record_settings(root: Path) -> None:
    """Put the declared settings into connective.lock (tags and providers stay as recorded)."""
    from connective.config import load_config  # noqa: PLC0415
    from connective.deps import check_lock, declared_settings, load_dependencies  # noqa: PLC0415
    from connective.lock import Lock, declared_fingerprint, read_lock, write_lock  # noqa: PLC0415

    deps = load_dependencies(load_config(root))
    lock_path = root / "connective.lock"
    lock = read_lock(lock_path) if lock_path.is_file() else Lock()
    _warnings, errors = check_lock(deps, lock)
    if errors:
        raise ConnectiveError("; ".join(errors))
    lock.settings = declared_settings(deps)
    lock.declared = declared_fingerprint(lock_path.parent, lock.owner)
    write_lock(lock_path, lock)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _own_version() -> str:
    from connective.cli import _get_version

    return _get_version()


def _stamp_text(version: str, hashes: dict[str, str]) -> str:
    lines = [f"connective {version}", ""]
    lines += [f"{digest}  {name}" for name, digest in sorted(hashes.items())]
    return "\n".join(lines) + "\n"


_STAMP_VERSION = re.compile(r"^connective (\S+)$")
_STAMP_HASH = re.compile(r"^([0-9a-f]{64})  (\S+)$")


def _read_stamp(path: Path) -> tuple[str, dict[str, str]]:
    """The version and the hashes written by :func:`vendor`; a stamp that is not that is an error."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise ConnectiveError(f"{path}: cannot be read ({exc})") from exc
    head = _STAMP_VERSION.match(lines[0]) if lines else None
    hashes = {}
    for line in lines[2:]:
        match = _STAMP_HASH.match(line)
        if not match:
            head = None
            break
        hashes[match.group(2)] = match.group(1)
    if head is None or len(lines) < 3 or lines[1] != "" or not hashes:
        raise ConnectiveError(f"{path}: not a connective VENDORED stamp")
    return head.group(1), hashes


def vendor(directory: Path, deps_root: Path | None = None) -> list[str]:
    """Copy the helpers to ``directory/connective``; return the names written. ``deps_root``: also the resolver."""
    files = FILES + ((RESOLVER,) if deps_root else ())
    for source, _name in files:
        if not source.is_file():
            raise ConnectiveError(f"{source}: missing from the installed connective (reinstall it)")
    if deps_root:
        _record_settings(deps_root)
    target = directory / "connective"
    target.mkdir(parents=True, exist_ok=True)
    hashes: dict[str, str] = {}
    for source, name in files:
        shutil.copyfile(source, target / name)
        hashes[name] = _sha256(source)
    (target / STAMP).write_text(_stamp_text(_own_version(), hashes), encoding="utf-8")
    return list(hashes)


def check(directory: Path, deps_root: Path | None = None) -> list[str]:
    """What is wrong with the copy in ``directory/connective``: empty when it is the installed connective's, byte for byte.

    A copy made with ``--deps`` (the stamp lists ``ConnectiveDeps.cmake``) is also compared with the settings of ``deps_root`` now:
    a changed ``pyproject.toml``/``connective.toml`` makes the lock stale."""
    target = directory / "connective"
    stamp = target / STAMP
    if not stamp.is_file():
        raise ConnectiveError(f"{target}: no {STAMP} stamp, so this is not a copy made by `connective vendor`")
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
            problems.append(f"{name}: from connective {version}, the installed one differs (run `connective vendor` again)")
    if RESOLVER[1] in stamped and deps_root is not None and (problem := _lock_problem(deps_root)):
        problems.append(problem)
    return problems


def _add_settings(root: Path, relative: str, deps: bool) -> tuple[Path, bytes | None]:
    """Append the vendor table to the settings file; return the file and what it held (None: it is new)."""
    from connective.config import _toml  # noqa: PLC0415
    from connective.lock import LOCK_FILE, default_owner, read_lock  # noqa: PLC0415

    tomllib = _toml()
    owner = read_lock(root / LOCK_FILE).owner if (root / LOCK_FILE).is_file() else None
    name = owner or default_owner(root) or "connective.toml"
    path = root / name
    before = path.read_bytes() if path.is_file() else None
    text = "schema = 1\n" if before is None else before.decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    table = "tool.connective.vendor" if name == "pyproject.toml" else "vendor"
    modules = (["deps"] if deps else []) + ["dispatch", "nanobind"]
    block = ["", f"[{table}]", f"path = {json.dumps(relative)}", f"modules = {json.dumps(modules)}"]
    text = text.rstrip() + newline + newline.join(block) + newline
    try:
        tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ConnectiveError(f"{path}: cannot add [{table}] ({exc}); set path there by hand") from exc
    path.write_bytes(text.encode("utf-8"))
    return path, before


def _vendor_and_save(root: Path, directory: Path, deps: bool, force: bool) -> None:
    """Record ``directory`` in the settings, then do what `connective sync` does."""
    from connective import sync  # noqa: PLC0415 (sync needs this module)
    from connective.config import load_config  # noqa: PLC0415
    from connective.lock import LOCK_FILE, check_owner  # noqa: PLC0415

    check_owner(root)
    relative = directory.relative_to(root).as_posix()
    config = load_config(root)
    current = config.get("vendor", "path")
    saved: tuple[Path, bytes | None] | None = None
    if current:
        if (root / current).resolve() != directory:
            raise ConnectiveError(f"the settings already vendor to '{current}', not '{relative}' "
                                "(change vendor.path there, or use --no-save)")
        if deps and "deps" not in selected_modules(config):
            raise ConnectiveError('the settings do not vendor deps: add "deps" to vendor.modules there, or use --no-save')
    else:
        saved = _add_settings(root, relative, deps)
    try:
        names = sync.sync(root, force)
    except Exception:
        if saved:  # all or nothing
            path, before = saved
            path.unlink() if before is None else path.write_bytes(before)
        raise
    print(f"connective {_own_version()}: wrote {', '.join(names)} to {directory / 'connective'}")
    if saved:
        print(f"{'created' if saved[1] is None else 'updated'} {saved[0].name}")
    print(f"recorded in {LOCK_FILE}")


def cmd_vendor(args: argparse.Namespace) -> int:
    deps_root = args.root if args.deps else None
    if args.check and not (args.directory / "connective" / STAMP).is_file():
        from connective import sync  # noqa: PLC0415 (sync needs this module)

        if sync.is_synced_copy(args.root.resolve(), args.directory):
            return sync.report(args.root.resolve())
    if args.check:
        problems = check(args.directory, deps_root)
        if problems:
            for problem in problems:
                print(f"connective vendor: {problem}")
            return 1
        print(f"{args.directory / 'connective'}: up to date with connective {_own_version()}")
        return 0
    if not args.no_save:
        # absolute() first: before 3.10, resolve() leaves a relative path that does not exist yet relative on Windows
        root, directory = args.root.absolute().resolve(), args.directory.absolute().resolve()
        if directory == root or root in directory.parents:
            _vendor_and_save(root, directory, args.deps, args.force)
            return 0
        print(f"not saved: {directory} is outside the project {root}")
    names = vendor(args.directory, deps_root)
    print(f"connective {_own_version()}: wrote {', '.join(names)} to {args.directory / 'connective'}")
    return 0


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``connective vendor``."""
    p = subs.add_parser(
        "vendor",
        help="copy the C++ dispatch helpers (headers and CMake config) into a project",
        description="Copy the C++ dispatch helpers into DIR/connective (dispatch.hpp, nanobind.hpp, connective-config.cmake)\n"
        "and a VENDORED stamp, for a project that must build without connective installed. In CMake:\n"
        "  include(DIR/connective/connective-config.cmake)\n"
        "  target_link_libraries(my_module PRIVATE connective::connective)\n"
        "With --deps, ConnectiveDeps.cmake comes too (no Python at configure time):\n"
        "  include(DIR/connective/ConnectiveDeps.cmake)\n"
        "  connective_deps_load() (reads connective.lock)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("directory", metavar="DIR", type=Path, help="where to put the connective/ directory (the include path)")
    p.add_argument(
        "--check", action="store_true",
        help="write nothing: exit 1 if the copy in DIR is missing a file, was changed, or is not the installed connective's",
    )
    p.add_argument(
        "--deps", action="store_true",
        help="also copy ConnectiveDeps.cmake, so that CMake resolves the "
        "dependencies with no Python; with --check, connective.lock of --root is compared with the settings now",
    )
    p.add_argument("--no-save", action="store_true", help="only copy: leave the settings and connective.lock alone")
    p.add_argument("--force", action="store_true", help="overwrite files changed by hand")
    p.add_argument("--root", type=Path, default=Path.cwd(), help="project directory (default: cwd)")
    p.set_defaults(func=cmd_vendor)
