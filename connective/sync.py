"""
connective.sync
~~~~~~~~~~~~~
``connective sync`` makes the project match its settings, ``connective upgrade`` first raises the connective it asks for.

What is wanted is written by hand in ``pyproject.toml`` or ``connective.toml``::

    [tool.connective.vendor]      # [vendor] in connective.toml
    path = "cmake/vendor"
    modules = ["deps"]           # deps, dispatch, nanobind

What was done is written by the tool into ``connective.lock``: the connective version and the sha256 of every vendored file.
A file that is not what the lock says (edited by hand) is never overwritten or removed without ``--force``.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path, PurePosixPath

from connective import vendor
from connective.config import load_config
from connective.errors import ConnectiveError
from connective.lock import LOCK_FILE, Lock, check_owner, read_lock, write_lock

_PREFIX = "sha256:"
# `connective>=1.2`, `connective[repair]~=1.2`: a quoted string in TOML, a line of its own in a requirements file
_REQUIREMENT = r"(?P<head>connective(?:\[[A-Za-z0-9_,.-]+\])?[ \t]*(?:>=|==|~=)[ \t]*)(?P<version>[0-9]+(?:\.[0-9]+)*)"


def _settings(root: Path) -> tuple[Path, tuple[str, ...]]:
    config = load_config(root)
    path = config.get("vendor", "path")
    if not path:
        raise ConnectiveError(f"{root}: nothing to sync, set [tool.connective.vendor] path (or [vendor] in connective.toml)")
    relative = PurePosixPath(path.replace("\\", "/"))
    if relative.is_absolute() or ".." in relative.parts or ":" in path:
        raise ConnectiveError(f"vendor.path must be a directory inside the project, not '{path}'")
    return root / relative / "connective", vendor.selected_modules(config)


def _lock(root: Path) -> Lock:
    return read_lock(root / LOCK_FILE) if (root / LOCK_FILE).is_file() else Lock()


def _recorded(lock: Lock, target: Path) -> dict[str, str]:
    """name -> sha256 of what connective last wrote: from the lock, or from the stamp of an older `connective vendor`."""
    if lock.vendor_files:
        return {name: digest[len(_PREFIX) :] for name, digest in lock.vendor_files.items()}
    stamp = target / vendor.STAMP
    return vendor._read_stamp(stamp)[1] if stamp.is_file() else {}


def _sources(modules: tuple[str, ...]) -> dict[str, Path]:
    return {name: source for source, name in vendor.module_files(modules)}


def _edited(target: Path, recorded: dict[str, str], sources: dict[str, Path]) -> list[str]:
    """Files that would be lost: neither what connective wrote last nor what it is about to write."""
    lost = []
    for name in sorted(recorded.keys() | sources.keys()):
        path = target / name
        if not path.is_file():
            continue
        digest = vendor._sha256(path)
        if digest != recorded.get(name) and (name not in sources or digest != vendor._sha256(sources[name])):
            lost.append(name)
    return lost


def _refuse_edited(target: Path, recorded: dict[str, str], sources: dict[str, Path], force: bool) -> None:
    lost = _edited(target, recorded, sources)
    if lost and not force:
        raise ConnectiveError(f"{target}: changed by hand: {', '.join(lost)} (--force overwrites them)")


def sync(root: Path, force: bool = False) -> list[str]:
    """Write the vendored copy and the lock; return the names in the copy."""
    check_owner(root)
    target, modules = _settings(root)
    sources = _sources(modules)
    lock = _lock(root)
    recorded = _recorded(lock, target)
    _refuse_edited(target, recorded, sources, force)
    if "deps" in modules:
        vendor._record_settings(root)
        lock = _lock(root)
    target.mkdir(parents=True, exist_ok=True)
    for name, source in sources.items():
        (target / name).write_bytes(source.read_bytes())
    removed = []
    for name in sorted(recorded.keys() - sources.keys()):
        # the lock is a file like any other: never remove outside the copy
        if name == Path(name).name and (target / name).is_file():
            (target / name).unlink()
            removed.append(name)
    if removed:  # said here, for every command that syncs: a build may include one of them
        print(f"removed {', '.join(removed)} (not in vendor.modules: {', '.join(modules)})")
    (target / vendor.STAMP).unlink(missing_ok=True)  # the lock says it now
    lock.connective_version = vendor._own_version()
    lock.vendor_files = {name: _PREFIX + vendor._sha256(source) for name, source in sources.items()}
    write_lock(root / LOCK_FILE, lock)
    return sorted(sources)


def check(root: Path) -> list[str]:
    """What `sync` would change; writes nothing."""
    check_owner(root)
    target, modules = _settings(root)
    sources = _sources(modules)
    lock = _lock(root)
    recorded = _recorded(lock, target)
    problems = []
    if lock.connective_version != vendor._own_version():
        problems.append(f"{LOCK_FILE}: written by connective {lock.connective_version}, installed is {vendor._own_version()}")
    for name in sorted(recorded.keys() | sources.keys()):
        path = target / name
        if name not in sources:
            problems.append(f"{name}: no longer part of the copy")
        elif not path.is_file():
            problems.append(f"{name}: missing")
        elif vendor._sha256(path) != recorded.get(name):
            problems.append(f"{name}: not what {LOCK_FILE} records")
        elif recorded[name] != vendor._sha256(sources[name]):
            problems.append(f"{name}: the installed connective has another one")
    if "deps" in modules and (problem := vendor._lock_problem(root)):
        problems.append(problem)
    return problems


def _number(version: str) -> tuple[int, ...]:
    parts = [int(p) for p in re.findall(r"\d+", version.split("+")[0])[:3]]
    return tuple(parts + [0] * (3 - len(parts)))


def _raised(text: str, pattern: re.Pattern[str], version: str, name: str) -> str:
    def replace(match: re.Match[str]) -> str:
        if _number(match["version"]) > _number(version):
            raise ConnectiveError(f"{name}: asks for connective {match['version']}, newer than the installed {version}; "
                                "upgrade connective with pip or uv first")
        return match[0][: match.start("version") - match.start()] + version

    return pattern.sub(replace, text)


def _requirement_files(root: Path) -> list[tuple[Path, re.Pattern[str]]]:
    """The files that can require connective, each with the pattern that finds a versioned requirement in it."""
    quoted = re.compile(r"(?<=[\"'])" + _REQUIREMENT)
    line = re.compile(r"(?m)^" + _REQUIREMENT)
    files = [(root / "pyproject.toml", quoted), *((p, line) for p in sorted(root.glob("requirements*.txt")))]
    return [(path, pattern) for path, pattern in files if path.is_file()]


def upgrade(root: Path, force: bool = False, dry_run: bool = False) -> list[str]:
    """Raise the connective requirements to the installed version, then sync. Only the version number is edited."""
    version = vendor._own_version()
    changes: dict[Path, bytes] = {}
    for path, pattern in _requirement_files(root):
        text = path.read_bytes().decode("utf-8")  # bytes: the line endings stay as they are
        new = _raised(text, pattern, version, path.name)
        if new != text:
            changes[path] = new.encode("utf-8")
    vendored = load_config(root).get("vendor", "path") is not None
    if vendored:  # before any file is edited: an upgrade happens completely or not at all
        target, modules = _settings(root)
        _refuse_edited(target, _recorded(_lock(root), target), _sources(modules), force)
    done = [f"{path.name}: connective -> {version}" for path in changes]
    if dry_run:
        return done + (["vendored copy: would be synced"] if vendored else [])
    for path, data in changes.items():
        path.write_bytes(data)
    if vendored:
        done.append(f"vendored copy: synced ({', '.join(sync(root, force))})")
    return done


def is_synced_copy(root: Path, directory: Path) -> bool:
    """Whether ``directory/connective`` is the copy that ``connective sync`` keeps for this project."""
    return bool(_lock(root).vendor_files) and _settings(root)[0].resolve() == (directory / "connective").resolve()


def report(root: Path) -> int:
    """``sync --check``; also what ``vendor --check`` does with a copy that ``sync`` keeps."""
    problems = check(root)
    for problem in problems:
        print(f"connective sync: {problem}")
    if not problems:
        print(f"in sync with connective {vendor._own_version()}")
    return 1 if problems else 0


def cmd_sync(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    if args.check:
        return report(root)
    print(f"connective {vendor._own_version()}: synced {', '.join(sync(root, args.force))}")
    return 0


def cmd_upgrade(args: argparse.Namespace) -> int:
    done = upgrade(args.root.resolve(), args.force, args.dry_run)
    if done:
        print("\n".join(done))
        return 0
    root = args.root.resolve()
    installed = f"{vendor._own_version()} (from {Path(__file__).parent})"
    if any(pattern.search(path.read_bytes().decode("utf-8")) for path, pattern in _requirement_files(root)):
        print(f"nothing to do: the requirements already match the installed connective {installed}")
    else:
        print("nothing to do: no versioned connective requirement in pyproject.toml or requirements*.txt "
              f"(installed: {installed})")
    print("upgrade installs nothing; for a newer connective run first: pip install -U connective")
    return 0


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``connective sync`` and ``connective upgrade``."""
    for name, func, text in (
        ("sync", cmd_sync, "make the vendored copy and connective.lock match the settings"),
        ("upgrade", cmd_upgrade, "raise the connective requirements to the installed version, then sync (installs nothing)"),
    ):
        p = subs.add_parser(name, help=text, description=text)
        p.add_argument("--root", type=Path, default=Path.cwd(), help="project directory (default: cwd)")
        p.add_argument("--force", action="store_true", help="also overwrite vendored files changed by hand")
        if name == "sync":
            p.add_argument("--check", action="store_true", help="write nothing: exit 1 if something is out of sync")
        else:
            p.add_argument("--dry-run", action="store_true", help="write nothing: say what would change")
        p.set_defaults(func=func)
