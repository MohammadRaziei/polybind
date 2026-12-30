"""
connective.config
~~~~~~~~~~~~~~~
Project settings for connective, read from TOML.

Two places, same keys, merged in this order (later wins)::

    pyproject.toml   [tool.connective] ...
    connective.toml    top level, no "tool.connective" prefix

The command line wins over both. Example ``connective.toml``::

    schema = 1

    [version]
    file = "include/httpp.h"
    prefix = "HTTPP_"
    tag-format = "v%s"

    [[version.sync]]                    # a file that repeats the version
    file = "Cargo.toml"
    regex = '(?m)^version = "(?P<version>[^"]*)"'

Top level: ``schema`` (``1``), and the sections ``version`` (checked key by key), ``wrap``,
``deps`` and ``optional-deps`` (checked by :mod:`connective.deps`).

TOML is read with ``tomllib`` (Python 3.11+) or its backport ``tomli`` (``pip install tomli``,
installed automatically on older Pythons). A project that has no connective settings never
needs either.
"""

from __future__ import annotations

import argparse
import difflib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from connective.errors import ConnectiveError

CONFIG_FILE = "connective.toml"
PYPROJECT_FILE = "pyproject.toml"
SCHEMA_VERSION = 1

# section -> allowed keys (None: checked elsewhere)
SCHEMA: dict[str, set[str] | None] = {
    "version": {"file", "prefix", "tag-format", "sync"},
    "wrap": None,
    "deps": None,
    "optional-deps": None,
    "vendor": {"path", "modules"},
    "dist": None,
    "build": None,
    "test": None,
}


SYNC_KEYS = {"file", "regex", "expect"}


class ConfigError(ConnectiveError):
    """Unreadable or invalid settings."""


def _toml() -> Any:
    try:
        import tomllib

        return tomllib
    except ImportError:
        pass
    try:
        import tomli

        return tomli
    except ImportError:
        raise ConfigError(
            "reading TOML needs Python 3.11+ or the 'tomli' package (pip install tomli)"
        ) from None


def read_toml(path: Path) -> dict[str, Any]:
    toml = _toml()
    try:
        with path.open("rb") as handle:
            return dict(toml.load(handle))
    except toml.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: {exc}") from None


def deep_merge(base: dict[str, Any], over: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def unknown_key(kind: str, name: str, allowed: set[str], origin: str) -> ConfigError:
    """The error for a misspelled key, with the closest valid one."""
    hint = difflib.get_close_matches(name, sorted(allowed), n=1)
    more = f" (did you mean '{hint[0]}'?)" if hint else f" (known: {', '.join(sorted(allowed))})"
    return ConfigError(f"{origin}: unknown {kind} '{name}'{more}")


def _validate_sync(value: Any, origin: str) -> None:
    """``[[version.sync]]``: files that repeat the version, each a ``file`` and a ``regex``."""
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise ConfigError(f"{origin}: version.sync must be an array of tables ([[version.sync]])")
    for number, item in enumerate(value, 1):
        where = f"{origin}: version.sync #{number}"
        for key in item:
            if key not in SYNC_KEYS:
                raise unknown_key("key", f"version.sync.{key}", {f"version.sync.{k}" for k in SYNC_KEYS}, origin)
        for key in ("file", "regex"):
            if not isinstance(item.get(key), str) or not item[key]:
                raise ConfigError(f"{where}: '{key}' is required and must be a string")
        expect = item.get("expect", 1)
        if isinstance(expect, bool) or not isinstance(expect, int) or expect < 1:
            raise ConfigError(f"{where}: 'expect' must be an integer >= 1")
        try:
            pattern = re.compile(item["regex"])
        except re.error as exc:
            raise ConfigError(f"{where}: 'regex' does not compile: {exc}") from None
        if "version" not in pattern.groupindex:
            raise ConfigError(f"{where}: 'regex' needs the named group (?P<version>...) around the version")


def _validate_dist(body: dict[str, Any], origin: str) -> None:
    allowed = {"needs": None, "dir": None, "cpp": "dist-format", "python": "sdist"}
    for key, value in body.items():
        if key not in allowed:
            raise unknown_key("key", f"dist.{key}", {f"dist.{k}" for k in allowed}, origin)
        inner = allowed[key]
        if inner and (not isinstance(value, dict) or set(value) - {inner}):
            raise ConfigError(f"{origin}: dist.{key} must be a table with only '{inner}'")
    needs = body.get("needs", [])
    if not isinstance(needs, list) or any(n not in ("build", "test") for n in needs):
        raise ConfigError(f"{origin}: dist.needs may list only 'build' and 'test'")
    if not isinstance(body.get("dir", ""), str):
        raise ConfigError(f"{origin}: dist.dir must be a string")
    if body.get("cpp", {}).get("dist-format", "zip") not in ("zip", "tar.gz"):
        raise ConfigError(f"{origin}: dist.cpp.dist-format must be 'zip' or 'tar.gz'")
    if not isinstance(body.get("python", {}).get("sdist", False), bool):
        raise ConfigError(f"{origin}: dist.python.sdist must be true or false")


_TABLES = {
    "build": {"": {"environment": dict},
              "cpp": {"before-build": str, "build-dir": str, "config": str, "cmake-args": list},
              "python": {"before-build": str}},
    "test": {"": {"environment": dict, "targets": list},
             "cpp": {"before-test": str, "test-command": str, "test-args": list},
             "python": {"before-test": str, "test-command": str, "test-args": list, "test-requires": list}},
}


def _validate_steps(section: str, body: dict[str, Any], origin: str) -> None:
    """[build] and [test]: shared keys, then one table per target."""
    tables = _TABLES[section]
    flat = {**{k: v for k, v in body.items() if k not in ("cpp", "python")}}
    for name, values in (("", flat), ("cpp", body.get("cpp", {})), ("python", body.get("python", {}))):
        where = f"{section}.{name}" if name else section
        if not isinstance(values, dict):
            raise ConfigError(f"{origin}: {where} must be a table")
        for key, value in values.items():
            kind = tables[name].get(key)
            if kind is None:
                raise unknown_key("key", f"{where}.{key}", {f"{where}.{k}" for k in tables[name]}, origin)
            items = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
            if not isinstance(value, kind) or not all(isinstance(item, str) for item in items):
                raise ConfigError(f"{origin}: {where}.{key} has the wrong type (strings only)")
        if "test-command" in values and "test-args" in values:
            raise ConfigError(f"{origin}: {where}: use test-command or test-args, not both")
    if not set(body.get("targets", [])) <= {"cpp", "python"}:
        raise ConfigError(f"{origin}: test.targets may list only 'cpp' and 'python'")


def validate(data: dict[str, Any], origin: str) -> None:
    for section, body in data.items():
        if section == "schema":
            if isinstance(body, bool) or body != SCHEMA_VERSION:
                raise ConfigError(f"{origin}: schema must be {SCHEMA_VERSION}")
            continue
        if section not in SCHEMA:
            raise unknown_key("section", section, set(SCHEMA) | {"schema"}, origin)
        if not isinstance(body, dict):
            raise ConfigError(f"{origin}: [{section}] must be a table")
        if section in _TABLES:
            _validate_steps(section, body, origin)
        if section == "dist":
            _validate_dist(body, origin)
        allowed = SCHEMA[section]
        if allowed is None:
            continue
        for key, value in body.items():
            if key not in allowed:
                raise unknown_key("key", f"{section}.{key}", {f"{section}.{k}" for k in allowed}, origin)
            if section == "version" and key == "sync":
                _validate_sync(value, origin)
            elif section == "vendor" and key == "modules":
                known = ("deps", "dispatch", "nanobind")  # connective.vendor.MODULES
                if not isinstance(value, list) or not value or not all(item in known for item in value):
                    raise ConfigError(f"{origin}: vendor.modules must be a non-empty list of: {', '.join(known)}")
            elif not isinstance(value, str):
                raise ConfigError(f"{origin}: {section}.{key} must be a string")


@dataclass
class Config:
    data: dict[str, Any] = field(default_factory=dict)
    sources: list[Path] = field(default_factory=list)

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.data.get(section, {}).get(key, default)

    @property
    def origin(self) -> str:
        return " + ".join(p.name for p in self.sources) or "settings"


def load_config(root: Path) -> Config:
    """Merged settings of ``root``; empty when the project has none."""
    config = Config()

    pyproject = root / PYPROJECT_FILE
    # Do not need a TOML reader for projects that never mention connective.
    if pyproject.is_file() and "tool.connective" in pyproject.read_text(encoding="utf-8"):
        table = read_toml(pyproject).get("tool", {}).get("connective")
        if table is not None:
            if not isinstance(table, dict):
                raise ConfigError(f"{pyproject}: [tool.connective] must be a table")
            validate(table, f"{pyproject} [tool.connective]")
            config.data = deep_merge(config.data, table)
            config.sources.append(pyproject)

    dotfile = root / CONFIG_FILE
    if dotfile.is_file():
        table = read_toml(dotfile)
        validate(table, str(dotfile))
        config.data = deep_merge(config.data, table)
        config.sources.append(dotfile)
    return config


def cmd_config(args: argparse.Namespace) -> int:
    config = load_config(args.root.resolve())
    if not config.sources:
        print("no connective settings found")
        return 0
    for source in config.sources:
        print(f"# {source}")
    print(json.dumps(config.data, indent=2))
    return 0


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``connective config``."""
    p = subs.add_parser(
        "config",
        help="show the effective settings and the files they come from",
        description="Show the effective connective settings: [tool.connective] of pyproject.toml "
        "merged with connective.toml (the latter wins), as JSON.",
    )
    p.add_argument("--root", type=Path, default=Path.cwd(), help="project directory (default: cwd)")
    p.set_defaults(func=cmd_config)
