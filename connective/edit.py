"""
connective.edit
~~~~~~~~~~~~~
``connective deps add`` and ``deps remove``: write or delete the tables of one dependency in the settings file, and nothing
else (comments and layout stay). Before a file is written, the new text is parsed and compared with what was asked for.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import tempfile
from pathlib import Path
from typing import Any

from connective.config import CONFIG_FILE, PYPROJECT_FILE, ConfigError, load_config, read_toml
from connective.lock import LOCK_FILE, read_lock, write_lock
from connective.vendor import selected_modules

# a table header on a line of its own: bare or "quoted" keys joined by dots
_KEY = r"(?:[A-Za-z0-9_-]+|\"[^\"\n]*\")"
_HEADER = re.compile(rf"^\s*\[\[?\s*({_KEY}(?:\s*\.\s*{_KEY})*)\s*\]\]?\s*(?:#.*)?$")


def _keys(line: str) -> list[str] | None:
    match = _HEADER.match(line)
    return [k.strip('"') for k in re.findall(_KEY, match[1])] if match else None


def _target_file(root: Path) -> tuple[Path, list[str]]:
    """The settings file that is edited, and the keys in front of ``deps`` in it."""
    if (root / CONFIG_FILE).is_file():
        return root / CONFIG_FILE, []
    if (root / PYPROJECT_FILE).is_file():
        return root / PYPROJECT_FILE, ["tool", "connective"]
    raise ConfigError(f"{root}: no {PYPROJECT_FILE} or {CONFIG_FILE}")


def _table(data: dict[str, Any], prefix: list[str]) -> dict[str, Any]:
    for key in prefix:
        data = data.get(key, {})
    return data


def _commit(root: Path, path: Path, text: str, expected: dict[str, Any], dry_run: bool) -> None:
    """Write ``text`` to ``path`` if it parses, its dependencies are valid and its connective settings are ``expected``."""
    from connective.deps import load_dependencies  # noqa: PLC0415 (deps imports this module)

    prefix = [] if path.name == CONFIG_FILE else ["tool", "connective"]
    with tempfile.TemporaryDirectory() as directory:
        trial = Path(directory) / path.name
        trial.write_bytes(text.encode("utf-8"))
        if _table(read_toml(trial), prefix) != expected:
            raise ConfigError(f"{path.name}: the layout of this file cannot be edited safely; change it by hand")
        load_dependencies(load_config(Path(directory)))
    if not dry_run:
        path.write_bytes(text.encode("utf-8"))


def render(prefix: list[str], name: str, args: argparse.Namespace) -> list[str]:
    """The TOML lines of one dependency."""
    key = name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else json.dumps(name)
    section = [*prefix, *(["optional-deps", args.group] if args.group else ["deps"]), key]
    lines = [f"[{'.'.join(section)}]"]
    if args.description:
        lines.append(f"description  = {json.dumps(args.description)}")
    if args.version:
        lines.append(f"version-spec = {json.dumps(args.version)}")
    lines.append(f"targets      = {json.dumps(args.target)}")
    if args.find_package:
        lines.append(f"find-package = {json.dumps(args.find_package)}")
    if args.runtime:
        lines.append("runtime      = true")
        lines.append("buildtime    = true")
    if not args.no_python:
        lines.append(f"python.package = {json.dumps(args.package or name)}")
        if args.cmake_dir_command:
            lines.append(f"python.commands.cmake-dir = {json.dumps(args.cmake_dir_command)}")
    if args.git:
        lines.append(f"fetch.url    = {json.dumps(args.git)}")
    return lines


def installed_targets(package: str) -> list[str]:
    """The imported targets that an installed Python package declares in its CMake files: a hint, not a choice."""
    try:
        spec = importlib.util.find_spec(package.replace("-", "_"))
    except (ImportError, ValueError):
        return []
    found: set[str] = set()
    for root in (spec.submodule_search_locations or []) if spec else []:
        for path in Path(root).rglob("*.cmake"):
            found.update(re.findall(r"add_library\(\s*([A-Za-z0-9_-]+::[A-Za-z0-9_.-]+)", path.read_text(errors="ignore")))
    return sorted(found)


def cmd_add(args: argparse.Namespace) -> int:
    root, name = args.root.resolve(), args.name
    if args.no_python and not args.git:
        raise ConfigError("a dependency needs a provider: a python package (the default) or --git URL")
    if not args.target:
        found = installed_targets(args.package or name)
        hint = f"; the installed package declares: {', '.join(found)}" if found else ""
        raise ConfigError(f"name the CMake targets to link with --target (repeatable){hint}")
    path, prefix = _target_file(root)
    group = ["optional-deps", args.group] if args.group else ["deps"]
    merged = load_config(root).data
    if name in _table(merged, group):
        raise ConfigError(f"'{name}' is already a dependency (remove it first: connective deps remove {name})")

    text = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    block = render(prefix, name, args)

    # after the last connective table and before the comments of whatever follows; else at the end
    at = len(lines)
    own = [i for i, line in enumerate(lines) if (k := _keys(line)) and prefix and k[: len(prefix)] == prefix]
    if own:
        at = next((i for i in range(own[-1] + 1, len(lines)) if _keys(lines[i])), len(lines))
        while at > own[-1] + 1 and (not lines[at - 1].strip() or lines[at - 1].lstrip().startswith("#")):
            at -= 1
    before = lines[:at] + ([""] if at and lines[at - 1].strip() else [])
    after = ([""] if at < len(lines) and lines[at].strip() else []) + lines[at:]
    new = newline.join(before + block + after) + newline

    expected = json.loads(json.dumps(_table(read_toml(path), prefix)))
    target = expected
    for key in group:
        target = target.setdefault(key, {})
    target[name] = _parsed_block(block, [*prefix, *group, name])
    _commit(root, path, new, expected, args.dry_run)
    print("\n".join(block))
    if not args.dry_run:
        extra = " (and connective sync)" if "deps" in selected_modules(load_config(root)) else ""
        print(f"\nadded to {path.name}. Next: connective deps install, build, then connective deps record{extra}")
        if _parsed_block(block, [*prefix, *group, name]).get("runtime"):
            targets = " ".join(args.target)
            print(f"\nA run-time dependency also needs, in CMakeLists.txt:\n  connective_resolve_dep({name})\n"
                  f"  target_link_libraries(<module> PRIVATE {targets})\n  connective_package(<package-dir> TARGET <module>)")
    return 0


def _parsed_block(block: list[str], keys: list[str]) -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as directory:
        alone = Path(directory) / "block.toml"
        alone.write_text("\n".join(block) + "\n", encoding="utf-8")
        return _table(read_toml(alone), keys)


def cmd_remove(args: argparse.Namespace) -> int:
    root, name = args.root.resolve(), args.name
    path, prefix = _target_file(root)
    group = ["optional-deps", args.group] if args.group else ["deps"]
    wanted = [*prefix, *group, name]
    where = ".".join([*prefix, *group])
    expected = json.loads(json.dumps(_table(read_toml(path), prefix)))
    parents = [expected]
    for key in group:
        parents.append(parents[-1].get(key, {}))
    if name not in parents[-1]:
        raise ConfigError(f"{path.name}: no dependency '{name}' in [{where}]")
    del parents[-1][name]
    for depth in range(len(group), 0, -1):  # a table with nothing left in it is not written any more
        if not parents[depth]:
            del parents[depth - 1][group[depth - 1]]

    text = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    kept: list[str] = []
    trailing: list[str] = []  # blank and comment lines of a removed table: they may belong to what follows
    inside = False
    for line in text.splitlines():
        keys = _keys(line)
        if keys:
            inside = keys[: len(wanted)] == wanted
            if not inside:
                while trailing and not trailing[0].strip() and kept and not kept[-1].strip():
                    trailing.pop(0)
                kept += [*trailing, line]
            trailing = []
        elif not inside:
            kept.append(line)
        elif not line.strip() or line.lstrip().startswith("#"):
            trailing.append(line)
        else:
            trailing = []
    while inside and kept and not kept[-1].strip():
        kept.pop()
    _commit(root, path, newline.join(kept) + newline, expected, args.dry_run)

    lock_path = root / LOCK_FILE
    if not args.dry_run and lock_path.is_file():
        lock = read_lock(lock_path)
        if name in lock.entries or name in lock.settings:
            lock.entries.pop(name, None)
            lock.settings.pop(name, None)
            write_lock(lock_path, lock)
    print(f"{'would remove' if args.dry_run else 'removed'} '{name}' from {path.name}")
    return 0


def add_commands(add: Any) -> None:
    """``add(name, help, handler)`` is the helper of ``connective deps``."""
    p = add("add", "declare a dependency in the settings", cmd_add)
    p.add_argument("name")
    p.add_argument("--target", action="append", default=[], help="a CMake target to link; repeatable")
    p.add_argument("--version", help='version-spec, e.g. "~=1.2.0"')
    p.add_argument("--git", metavar="URL", help="build from this repository when there is no package")
    p.add_argument("--package", help="the pip package (default: NAME)")
    p.add_argument("--no-python", action="store_true", help="not a pip package (needs --git)")
    p.add_argument("--cmake-dir-command", metavar="CMD", help="the command that prints the CMake directory")
    p.add_argument("--find-package", help="the find_package() name (default: NAME)")
    p.add_argument("--description")
    p.add_argument("--runtime", action="store_true", help="the wheel needs it at run time too")
    p.add_argument("--group", help="put it into [optional-deps.GROUP]")
    p.add_argument("--dry-run", action="store_true", help="check and show; write nothing")
    r = add("remove", "delete a dependency from the settings and the lock", cmd_remove)
    r.add_argument("name")
    r.add_argument("--group", help="it is in [optional-deps.GROUP]")
    r.add_argument("--dry-run", action="store_true", help="check only; write nothing")
