"""
polybind.sync
~~~~~~~~~~~~~
``polybind sync`` makes the project match its settings, ``polybind upgrade`` first raises the polybind it asks for.

What is wanted is written by hand in ``pyproject.toml`` or ``polybind.toml``::

    [tool.polybind.vendor]      # [vendor] in polybind.toml
    path = "cmake/vendor"
    deps = true                 # PolybindDeps.cmake too

What was done is written by the tool into ``polybind.lock``: the polybind version and the sha256 of every vendored file.
A file that is not what the lock says (edited by hand) is never overwritten or removed without ``--force``.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path, PurePosixPath

from polybind import vendor
from polybind.config import load_config
from polybind.errors import PolybindError
from polybind.lock import LOCK_FILE, Lock, check_owner, read_lock, write_lock

_PREFIX = "sha256:"
# `polybind>=1.2`, `polybind[repair]~=1.2`: a quoted string in TOML, a line of its own in a requirements file
_REQUIREMENT = r"(?P<head>polybind(?:\[[A-Za-z0-9_,.-]+\])?[ \t]*(?:>=|==|~=)[ \t]*)(?P<version>[0-9]+(?:\.[0-9]+)*)"


def _settings(root: Path) -> tuple[Path, bool]:
    config = load_config(root)
    path = config.get("vendor", "path")
    if not path:
        raise PolybindError(f"{root}: nothing to sync, set [tool.polybind.vendor] path (or [vendor] in polybind.toml)")
    relative = PurePosixPath(path.replace("\\", "/"))
    if relative.is_absolute() or ".." in relative.parts or ":" in path:
        raise PolybindError(f"vendor.path must be a directory inside the project, not '{path}'")
    return root / relative / "polybind", bool(config.get("vendor", "deps", False))


def _lock(root: Path) -> Lock:
    return read_lock(root / LOCK_FILE) if (root / LOCK_FILE).is_file() else Lock()


def _recorded(lock: Lock, target: Path) -> dict[str, str]:
    """name -> sha256 of what polybind last wrote: from the lock, or from the stamp of an older `polybind vendor`."""
    if lock.vendor_files:
        return {name: digest[len(_PREFIX) :] for name, digest in lock.vendor_files.items()}
    stamp = target / vendor.STAMP
    return vendor._read_stamp(stamp)[1] if stamp.is_file() else {}


def _sources(deps: bool) -> dict[str, Path]:
    files = vendor.FILES + ((vendor.RESOLVER,) if deps else ())
    return {name: source for source, name in files}


def _edited(target: Path, recorded: dict[str, str], sources: dict[str, Path]) -> list[str]:
    """Files that would be lost: neither what polybind wrote last nor what it is about to write."""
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
        raise PolybindError(f"{target}: changed by hand: {', '.join(lost)} (--force overwrites them)")


def sync(root: Path, force: bool = False) -> list[str]:
    """Write the vendored copy and the lock; return the names in the copy."""
    check_owner(root)
    target, deps = _settings(root)
    sources = _sources(deps)
    lock = _lock(root)
    recorded = _recorded(lock, target)
    _refuse_edited(target, recorded, sources, force)
    if deps:
        vendor._record_settings(root)
        lock = _lock(root)
    target.mkdir(parents=True, exist_ok=True)
    for name, source in sources.items():
        (target / name).write_bytes(source.read_bytes())
    for name in recorded.keys() - sources.keys():
        if name == Path(name).name:  # the lock is a file like any other: never remove outside the copy
            (target / name).unlink(missing_ok=True)
    (target / vendor.STAMP).unlink(missing_ok=True)  # the lock says it now
    lock.polybind_version = vendor._own_version()
    lock.vendor_files = {name: _PREFIX + vendor._sha256(source) for name, source in sources.items()}
    write_lock(root / LOCK_FILE, lock)
    return sorted(sources)


def check(root: Path) -> list[str]:
    """What `sync` would change; writes nothing."""
    check_owner(root)
    target, deps = _settings(root)
    sources = _sources(deps)
    lock = _lock(root)
    recorded = _recorded(lock, target)
    problems = []
    if lock.polybind_version != vendor._own_version():
        problems.append(f"{LOCK_FILE}: written by polybind {lock.polybind_version}, installed is {vendor._own_version()}")
    for name in sorted(recorded.keys() | sources.keys()):
        path = target / name
        if name not in sources:
            problems.append(f"{name}: no longer part of the copy")
        elif not path.is_file():
            problems.append(f"{name}: missing")
        elif vendor._sha256(path) != recorded.get(name):
            problems.append(f"{name}: not what {LOCK_FILE} records")
        elif recorded[name] != vendor._sha256(sources[name]):
            problems.append(f"{name}: the installed polybind has another one")
    if deps and (problem := vendor._lock_problem(root)):
        problems.append(problem)
    return problems


def _number(version: str) -> tuple[int, ...]:
    parts = [int(p) for p in re.findall(r"\d+", version.split("+")[0])[:3]]
    return tuple(parts + [0] * (3 - len(parts)))


def _raised(text: str, pattern: re.Pattern[str], version: str, name: str) -> str:
    def replace(match: re.Match[str]) -> str:
        if _number(match["version"]) > _number(version):
            raise PolybindError(f"{name}: asks for polybind {match['version']}, newer than the installed {version}; "
                                "upgrade polybind with pip or uv first")
        return match[0][: match.start("version") - match.start()] + version

    return pattern.sub(replace, text)


def upgrade(root: Path, force: bool = False, dry_run: bool = False) -> list[str]:
    """Raise the polybind requirements to the installed version, then sync. Only the version number is edited."""
    version = vendor._own_version()
    changes: dict[Path, bytes] = {}
    quoted = re.compile(r"(?<=[\"'])" + _REQUIREMENT)
    line = re.compile(r"(?m)^" + _REQUIREMENT)
    for path, pattern in [(root / "pyproject.toml", quoted), *((p, line) for p in sorted(root.glob("requirements*.txt")))]:
        if not path.is_file():
            continue
        text = path.read_bytes().decode("utf-8")  # bytes: the line endings stay as they are
        new = _raised(text, pattern, version, path.name)
        if new != text:
            changes[path] = new.encode("utf-8")
    vendored = load_config(root).get("vendor", "path") is not None
    if vendored:  # before any file is edited: an upgrade happens completely or not at all
        target, deps = _settings(root)
        _refuse_edited(target, _recorded(_lock(root), target), _sources(deps), force)
    done = [f"{path.name}: polybind -> {version}" for path in changes]
    if dry_run:
        return done + (["vendored copy: would be synced"] if vendored else [])
    for path, data in changes.items():
        path.write_bytes(data)
    if vendored:
        done.append(f"vendored copy: synced ({', '.join(sync(root, force))})")
    return done


def is_synced_copy(root: Path, directory: Path) -> bool:
    """Whether ``directory/polybind`` is the copy that ``polybind sync`` keeps for this project."""
    return bool(_lock(root).vendor_files) and _settings(root)[0].resolve() == (directory / "polybind").resolve()


def report(root: Path) -> int:
    """``sync --check``; also what ``vendor --check`` does with a copy that ``sync`` keeps."""
    problems = check(root)
    for problem in problems:
        print(f"polybind sync: {problem}")
    if not problems:
        print(f"in sync with polybind {vendor._own_version()}")
    return 1 if problems else 0


def cmd_sync(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    if args.check:
        return report(root)
    print(f"polybind {vendor._own_version()}: synced {', '.join(sync(root, args.force))}")
    return 0


def cmd_upgrade(args: argparse.Namespace) -> int:
    done = upgrade(args.root.resolve(), args.force, args.dry_run)
    print("\n".join(done) if done else f"nothing to do: already at polybind {vendor._own_version()}")
    return 0


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``polybind sync`` and ``polybind upgrade``."""
    for name, func, text in (
        ("sync", cmd_sync, "make the vendored copy and polybind.lock match the settings"),
        ("upgrade", cmd_upgrade, "raise the polybind requirements to the installed version, then sync"),
    ):
        p = subs.add_parser(name, help=text, description=text)
        p.add_argument("--root", type=Path, default=Path.cwd(), help="project directory (default: cwd)")
        p.add_argument("--force", action="store_true", help="also overwrite vendored files changed by hand")
        if name == "sync":
            p.add_argument("--check", action="store_true", help="write nothing: exit 1 if something is out of sync")
        else:
            p.add_argument("--dry-run", action="store_true", help="write nothing: say what would change")
        p.set_defaults(func=func)
