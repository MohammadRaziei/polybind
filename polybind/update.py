"""
polybind.update
~~~~~~~~~~~~~~~
``polybind deps update [NAME...]`` moves the pins in ``polybind.lock`` to the newest git tag that ``version-spec``
allows. The settings are not changed, and nothing is built: a new pin is untested until the project is.
"""

from __future__ import annotations

import argparse
import subprocess
from typing import Any

from polybind.config import load_config
from polybind.deps import Dependency, declared_settings, load_dependencies
from polybind.errors import PolybindError
from polybind.lock import (
    LOCK_FILE,
    Lock,
    LockEntry,
    check_owner,
    read_lock,
    tag_to_version,
    write_lock,
)


def _numbers(version: str) -> tuple[int, ...]:
    parts = [int(p) for p in version.split(".")]
    while parts and parts[-1] == 0:  # 2.2 == 2.2.0
        parts.pop()
    return tuple(parts)


def satisfies(version: str, spec: str) -> bool:
    """The rules of ``polybind_version_satisfies`` in PolybindDeps.cmake; ``version`` is plain numbers."""
    have = _numbers(version)
    for clause in filter(None, spec.replace(" ", "").split(",")):
        op = clause.rstrip("0123456789.")
        text = clause[len(op) :]
        want = _numbers(text)
        if op == "~=":
            prefix = [int(p) for p in text.split(".")][:-1]
            if not prefix:
                raise PolybindError(f"'~={text}' needs at least two numbers")
            upper = (*prefix[:-1], prefix[-1] + 1)
            ok = want <= have < upper
        else:
            ok = {">=": have >= want, ">": have > want, "<=": have <= want,
                  "<": have < want, "==": have == want, "!=": have != want}[op]
        if not ok:
            return False
    return True


def remote_tags(url: str) -> dict[str, str]:
    """tag -> commit of a git repository (an annotated tag gives the commit it points to)."""
    try:
        out = subprocess.run(["git", "ls-remote", "--tags", url], capture_output=True, text=True, timeout=60, check=True)
    except (OSError, subprocess.SubprocessError) as exc:
        why = (getattr(exc, "stderr", None) or str(exc)).strip()
        raise PolybindError(f"cannot list the tags of {url}: {why}") from exc
    tags: dict[str, str] = {}
    for line in out.stdout.splitlines():
        commit, ref = line.split("\t", 1)
        name = ref.removeprefix("refs/tags/")
        if name.endswith("^{}"):
            tags[name[:-3]] = commit
        else:
            tags.setdefault(name, commit)
    return tags


def newest(dep: Dependency, tags: dict[str, str]) -> str | None:
    found = []
    for tag in tags:
        version = tag_to_version(tag, dep.tag_format)
        if version and version.replace(".", "").isdigit() and satisfies(version, dep.version_spec):
            found.append((_numbers(version), tag))
    return max(found)[1] if found else None


def cmd_update(args: argparse.Namespace) -> int:
    check_owner(args.root)
    deps = load_dependencies(load_config(args.root))
    for name in args.names:
        if name not in deps.deps:
            raise PolybindError(f"'{name}' is not a declared dependency")
        if deps.deps[name].fetch is None:
            raise PolybindError(f"'{name}' has no fetch.url, so there are no git tags to read")
    path = args.root / LOCK_FILE
    lock = read_lock(path) if path.is_file() else Lock()
    changed = False
    for name in args.names or sorted(deps.deps):
        dep = deps.deps[name]
        if dep.fetch is None:
            print(f"{name}: skipped, no fetch.url")
            continue
        tags = remote_tags(dep.fetch.url)
        tag = newest(dep, tags)
        if tag is None:
            raise PolybindError(f"{name}: no tag of {dep.fetch.url} satisfies '{dep.version_spec}' "
                                f"(tag-format {dep.tag_format})")
        old = lock.entries.get(name)
        provider = old.provider if old else "fetch"
        entry = LockEntry(tag, provider, tags[tag] if provider == "fetch" else None)
        if old == entry:
            print(f"{name}: {tag} is already the newest")
            continue
        print(f"{name}: {old.tag if old else '(not locked)'} -> {tag} ({provider})")
        lock.entries[name] = entry
        changed = True
    if changed and not args.dry_run:
        lock.settings = declared_settings(deps)
        write_lock(path, lock)
        print(f"{LOCK_FILE} updated. Nothing was built: configure and test before you commit it.")
    return 0


def add_commands(add: Any) -> None:
    """Register ``polybind deps update``."""
    p = add("update", "move the locked tags to the newest that version-spec allows", cmd_update)
    p.add_argument("names", nargs="*", metavar="NAME", help="dependencies to update (default: all)")
    p.add_argument("--dry-run", action="store_true", help="show the changes, write nothing")
