"""
connective.lock
~~~~~~~~~~~~~
``connective.lock``: the tag and the provider that delivered each dependency.

A separate file at the project root, written only by ``connective deps record``::

    schema = 1

    [deps.liburlparser]
    tag      = "v2.2.0"
    provider = "fetch"
    commit   = "1cc8355a90720d282e5b66fdb06063396d9194f4"   # optional, fetch only

See spec.md, section 9.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from connective.config import SCHEMA_VERSION, ConfigError, read_toml, unknown_key

LOCK_FILE = "connective.lock"
LOCK_PROVIDERS = ("fetch", "uv", "pip")
DEFAULT_TAG_FORMAT = "v%s"

_COMMIT = re.compile(r"^[0-9a-fA-F]{7,64}$")
_VERSION = re.compile(r"^[0-9]+(\.[0-9A-Za-z]+)*$")
_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
_ENTRY_KEYS = {"tag", "provider", "commit"}

HEADER = (
    "# DO NOT EDIT: connective.lock is written by connective. Commit it.\n"
    "# After changing the settings run `cnv sync`; for newer dependency versions run `cnv deps update`.\n"
)


class LockError(ConfigError):
    """An invalid lock file."""


@dataclass
class LockEntry:
    tag: str
    provider: str
    commit: str | None = None


@dataclass
class Lock:
    entries: dict[str, LockEntry] = field(default_factory=dict)
    # name -> the resolved settings, so that CMake can fetch with no Python
    settings: dict[str, dict] = field(default_factory=dict)
    # written by `connective sync`: who wrote the vendored copy, and the sha256 of each of its files
    connective_version: str | None = None
    vendor_files: dict[str, str] = field(default_factory=dict)
    # the settings file this lock belongs to, relative to the lock
    owner: str | None = None
    # fingerprint of the dependency tables the recorded settings came from (see declared_fingerprint)
    declared: str | None = None


SETTINGS_FILES = ("connective.toml", "pyproject.toml")


def default_owner(root: Path) -> str | None:
    return next((name for name in SETTINGS_FILES if (root / name).is_file()), None)


_DEPS_HEADER = re.compile(r"^\[(tool\.connective\.)?deps[.\]]")


def declared_fingerprint(root: Path, owner: str | None = None) -> str | None:
    """sha256 of the dependency tables of the settings file, as text. CMake computes the same with no TOML parser:
    the lines under ``[deps...]`` / ``[tool.connective.deps...]``, without blanks, spaces, tabs and comment lines."""
    name = owner or default_owner(root)
    if name is None or not (root / name).is_file():
        return None
    kept, inside = [], False
    for raw in (root / name).read_text(encoding="utf-8").split("\n"):
        line = raw.replace(" ", "").replace("\t", "").replace("\r", "").replace("\\", "/")
        if line.startswith("["):
            inside = bool(_DEPS_HEADER.match(line))
        if inside and line and not line.startswith("#"):
            kept.append(line + "\n")
    return hashlib.sha256("".join(kept).encode()).hexdigest()


def check_owner(root: Path) -> None:
    """Refuse a lock whose settings file is gone: nothing is guessed and nothing is written."""
    path = root / LOCK_FILE
    if not path.is_file():
        return
    owner = read_lock(path).owner
    if owner is None and default_owner(root) is None:
        missing = " or ".join(SETTINGS_FILES)
    elif owner is not None and not (root / owner).is_file():
        missing = owner
    else:
        return
    raise LockError(
        f"{path} expects {missing}, which is missing. Restore it (for example: git checkout -- <file>). "
        f"Only if the lock is obsolete, delete {LOCK_FILE} and run again (pinned tags are lost)."
    )


def _unknown(kind: str, name: str, allowed: set[str], origin: str) -> LockError:
    return LockError(str(unknown_key(kind, name, allowed, origin)))


def tag_to_version(tag: str, tag_format: str = DEFAULT_TAG_FORMAT) -> str | None:
    """``v2.2.0`` -> ``2.2.0``. ``None`` when the tag does not follow the format (a commit id)."""
    pre, _, post = tag_format.partition("%s")
    if tag.startswith(pre) and tag.endswith(post) and len(tag) > len(pre) + len(post):
        body = tag[len(pre) : len(tag) - len(post)]
        if _VERSION.match(body):
            return body
    return None


def validate_entry(name: str, data: object, origin: str) -> LockEntry:
    where = f"deps.{name}"
    if not isinstance(data, dict):
        raise LockError(f"{origin}: [{where}] must be a table")
    for key in data:
        if key not in _ENTRY_KEYS:
            raise _unknown("key", f"{where}.{key}", {f"{where}.{k}" for k in _ENTRY_KEYS}, origin)
    for key in ("tag", "provider"):
        if key not in data:
            raise LockError(f"{origin}: {where}.{key} is required")
    for key, value in data.items():
        if not isinstance(value, str) or not value:
            raise LockError(f"{origin}: {where}.{key} must be a non-empty string")
    provider = data["provider"]
    if provider not in LOCK_PROVIDERS:
        raise LockError(
            f"{origin}: {where}.provider is '{provider}', expected one of {', '.join(LOCK_PROVIDERS)}"
        )
    commit = data.get("commit")
    if commit is not None:
        if provider != "fetch":
            raise LockError(f"{origin}: {where}.commit is only recorded for provider 'fetch'")
        if not _COMMIT.match(commit):
            raise LockError(f"{origin}: {where}.commit is not a commit id")
    return LockEntry(data["tag"], provider, commit)


def read_lock(path: Path) -> Lock:
    data = read_toml(path)
    origin = str(path)
    for key in data:
        if key not in ("schema", "deps", "connective", "vendor"):
            raise _unknown("section", key, {"schema", "deps", "connective", "vendor"}, origin)
    schema = data.get("schema")
    if isinstance(schema, bool) or schema != SCHEMA_VERSION:
        raise LockError(f"{origin}: schema must be {SCHEMA_VERSION}")
    deps = data.get("deps", {})
    if not isinstance(deps, dict):
        raise LockError(f"{origin}: [deps] must be a table")
    lock = Lock()
    tool, vendored = data.get("connective", {}), data.get("vendor", {})
    files = vendored.get("files", {}) if isinstance(vendored, dict) else None
    if not isinstance(tool, dict) or not isinstance(files, dict) or not all(isinstance(v, str) for v in files.values()):
        raise LockError(f"{origin}: [connective] and [vendor.files] must be tables of strings")
    lock.connective_version = tool.get("version")
    lock.vendor_files = dict(files)
    lock.owner = tool.get("settings")
    lock.declared = tool.get("declared")
    if lock.owner is not None and lock.owner not in SETTINGS_FILES:
        raise LockError(f"{origin}: connective.settings must be one of {', '.join(SETTINGS_FILES)}")
    for name, body in deps.items():
        if isinstance(body, dict) and "settings" in body:
            body = dict(body)
            settings = body.pop("settings")
            if not isinstance(settings, dict):
                raise LockError(f"{origin}: [deps.{name}.settings] must be a table")
            lock.settings[name] = _restore_nulls(settings)
            if not body:
                continue
        lock.entries[name] = validate_entry(name, body, origin)
    return lock


def _restore_nulls(table: dict) -> dict:
    out = {k: _restore_nulls(v) if isinstance(v, dict) else v for k, v in table.items() if k != "null_keys"}
    out.update(dict.fromkeys(table.get("null_keys", [])))
    return out


def _setting_key(key: str) -> str:
    """A key of the recorded settings: the CMake reader takes no escapes and no list characters."""
    if any(c in key for c in '"\\;[]'):
        raise LockError(f"{LOCK_FILE}: key '{key}' cannot be recorded")
    return key if _BARE_KEY.match(key) else f'"{key}"'


def _render_table(path: str, table: dict) -> list[str]:
    """TOML that the CMake reader also understands: bare keys, one JSON value per line."""
    lines = ["", f"[{path}]"]
    nulls = [k for k, v in table.items() if v is None]
    subtables = []
    for key, value in table.items():
        name = _setting_key(key)
        if isinstance(value, dict):
            subtables.append((name, value))
        elif value is not None:
            lines.append(f"{name} = {json.dumps(value, ensure_ascii=False)}")
    if nulls:
        lines.append(f"null_keys = {json.dumps(nulls)}")
    for key, value in subtables:
        lines += _render_table(f"{path}.{key}", value)
    return lines


def _key(name: str) -> str:
    return name if _BARE_KEY.match(name) else json.dumps(name)


def render_lock(lock: Lock) -> str:
    lines = [HEADER.rstrip("\n"), "", f"schema = {SCHEMA_VERSION}"]
    tool = [("version", lock.connective_version), ("settings", lock.owner), ("declared", lock.declared)]
    if any(value for _key_, value in tool):  # version first: CMake reads it right after the header
        lines += ["", "[connective]", *(f"{key} = {json.dumps(value)}" for key, value in tool if value)]
    if lock.vendor_files:
        lines += ["", "[vendor.files]"]
        lines += [f"{json.dumps(name)} = {json.dumps(digest)}" for name, digest in sorted(lock.vendor_files.items())]
    for name in sorted(lock.entries):
        entry = lock.entries[name]
        validate_entry(
            name,
            {k: v for k, v in (("tag", entry.tag), ("provider", entry.provider), ("commit", entry.commit)) if v},
            LOCK_FILE,
        )
        lines += ["", f"[deps.{_key(name)}]", f"tag      = {json.dumps(entry.tag)}"]
        lines.append(f"provider = {json.dumps(entry.provider)}")
        if entry.commit:
            lines.append(f"commit   = {json.dumps(entry.commit)}")
    for name in sorted(lock.settings):
        lines += _render_table(f"deps.{_setting_key(name)}.settings", lock.settings[name])
    return "\n".join(lines) + "\n"


def write_lock(path: Path, lock: Lock) -> None:
    lock.owner = lock.owner or default_owner(path.parent)
    path.write_text(render_lock(lock), encoding="utf-8")
