"""
connective.deps
~~~~~~~~~~~~~
Native dependencies of a hybrid C++/Python project: ``[deps.<name>]`` and
``[optional-deps.<group>.<name>]`` of the settings, checked against ``connective.lock``.

Usage::

    connective deps validate                    check settings, dependencies and the lock
    connective deps list [--json]               every dependency with all defaults filled in
    connective deps requirements --kind build   PEP 508 requirements, one per line
                               --kind runtime
                               --kind extra:<group>
    connective deps install [--all] [--kind K] [-- INSTALLER-ARGS]
                                              install requirements (pyproject.toml + [deps]) into an environment
    connective deps export                      JSON for the CMake resolver (dependencies + the lock)
    connective deps record --build-dir DIR      write connective.lock from what a build resolved

The rules are in spec.md, sections 5 to 7 and 9.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import sys
import textwrap
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from connective.config import Config, ConfigError, load_config, unknown_key
from connective.lock import (
    DEFAULT_TAG_FORMAT,
    LOCK_FILE,
    Lock,
    LockEntry,
    check_owner,
    declared_fingerprint,
    read_lock,
    tag_to_version,
    write_lock,
)

PROVIDERS = ("python", "uv", "pip", "fetch", "system")
CMAKE_DIR = Path(__file__).resolve().parent / "cmake"
BUILD_SUBDIR = "connective-deps"  # <build dir>/connective-deps/<name>.{provider,version,tag,commit}.txt, pin.txt

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SPEC_ITEM = re.compile(r"^(~=|==|!=|<=|>=|<|>)\s*[0-9]+(\.[0-9]+)*$")

DEP_KEYS = {
    "description", "version-spec", "targets", "find-package", "optional", "prefer-provider",
    "runtime", "buildtime", "python", "fetch",
}
PYTHON_KEYS = {"package", "module", "commands"}
COMMAND_KEYS = {"cmake-dir", "version"}
# Keys of 0.3.0 and the one that replaced each: the error says what to write instead of "unknown key".
RENAMED_PYTHON_KEYS = {
    "module-cli": "python.commands: a command is always written out (the default is `<PYTHON> -m <MODULE> --cmake-dir`)",
    "cmake-flag": 'python.commands.cmake-dir, the whole command (for example "<PYTHON> -m httpp py --cmake-dir")',
    "cmake-function": 'python.commands.cmake-dir, the whole command (for example ["<PYTHON>", "-c", "print(__import__(\'nanobind\').cmake_dir())"])',
    "version-command": "python.commands.version",
    "version-flag": "python.commands.version",
}
_INTERPRETER_WORDS = {"python", "python3", "py"}
FETCH_KEYS = {"url", "tag-format", "build-options", "submodules"}


@dataclass
class PythonProvider:
    package: str
    module: str
    # The command that prints the CMake directory. `<PYTHON>` in it stands for the interpreter the resolver found; a command
    # without it is a console script of the package (looked for in the install's scripts directory, then on PATH).
    cmake_dir_command: list[str]
    # The command that prints the version; [] = read it from the package metadata. The same rules as cmake_dir_command.
    version_command: list[str]


@dataclass
class FetchProvider:
    url: str
    tag_format: str
    build_options: dict[str, str]
    submodules: bool = False


@dataclass
class Dependency:
    name: str
    group: str | None
    description: str
    version_spec: str
    targets: list[str]
    find_package: str
    optional: bool
    prefer_provider: str
    runtime: bool
    buildtime: bool
    python: PythonProvider | None
    fetch: FetchProvider | None

    @property
    def providers(self) -> list[str]:
        """The providers that are on (spec 5.2)."""
        return (["python"] if self.python else []) + (["fetch"] if self.fetch else [])

    @property
    def tag_format(self) -> str:
        return self.fetch.tag_format if self.fetch else DEFAULT_TAG_FORMAT


@dataclass
class Dependencies:
    deps: dict[str, Dependency] = field(default_factory=dict)
    groups: dict[str, dict[str, Dependency]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


class _Table:
    """A TOML table whose keys are checked and whose values are read with a type."""

    def __init__(self, data: dict[str, Any], where: str, origin: str, allowed: set[str]) -> None:
        self.data, self.where, self.origin = data, where, origin
        for key in data:
            if key not in allowed:
                raise unknown_key("key", f"{where}.{key}", {f"{where}.{k}" for k in allowed}, origin)

    def has(self, key: str) -> bool:
        return key in self.data

    def error(self, key: str, message: str) -> ConfigError:
        return ConfigError(f"{self.origin}: {self.where}.{key} {message}")

    def string(self, key: str, default: str, *, empty: bool = True) -> str:
        value = self.data.get(key, default)
        if not isinstance(value, str):
            raise self.error(key, "must be a string")
        if not empty and not value:
            raise self.error(key, "must not be empty")
        return value

    def boolean(self, key: str, default: bool) -> bool:
        value = self.data.get(key, default)
        if not isinstance(value, bool):
            raise self.error(key, "must be true or false")
        return value

    def strings(self, key: str, default: list[str], *, single: bool = False) -> list[str]:
        value = self.data.get(key, default)
        if single and isinstance(value, str):
            value = [value]
        if not isinstance(value, list) or not value or not all(isinstance(v, str) and v for v in value):
            raise self.error(key, "must be a list of non-empty strings")
        return list(value)


def _check_spec(spec: str, table: _Table) -> None:
    if not spec.strip():
        return
    for item in spec.split(","):
        if not _SPEC_ITEM.match(item.strip()):
            raise table.error("version-spec", f"has an invalid item '{item.strip()}' (an operator and a plain number, e.g. '>=2.2.0,<3')")


def _command(t: _Table, key: str, module: str, default: list[str], *, empty: bool = False) -> list[str]:
    """`python.commands.<key>`: a string (split like a shell would) or a list. `<MODULE>` is the module name, `<PYTHON>` stays
    for the resolver. `""` is allowed only where `empty` is true: it means "read the package metadata" (the version)."""
    if not t.has(key):
        return list(default)
    value = t.data[key]
    if isinstance(value, str):
        try:
            words = shlex.split(value)
        except ValueError as exc:
            raise t.error(key, f"is not a command ({exc})") from exc
        if not words and not empty:
            raise t.error(key, "must not be empty")
        if not words:
            return []
    elif isinstance(value, list) and value and all(isinstance(v, str) and v for v in value):
        words = list(value)
    else:
        raise t.error(key, "must be a command (a string or a list of non-empty strings)" + (' or "" for the package metadata' if empty else ""))
    if words[0].lower().removesuffix(".exe") in _INTERPRETER_WORDS:
        raise t.error(key, f"starts with '{words[0]}': write <PYTHON>, the interpreter connective found, as the first word")
    return [word.replace("<MODULE>", module) for word in words]


def _parse_python(name: str, data: object, where: str, origin: str) -> PythonProvider:
    if not isinstance(data, dict):
        raise ConfigError(f"{origin}: {where}.python must be a table (leave it out to turn the provider off)")
    for key, replacement in RENAMED_PYTHON_KEYS.items():
        if key in data:
            raise ConfigError(f"{origin}: {where}.python.{key} was replaced by {replacement}")
    t = _Table(data, f"{where}.python", origin, PYTHON_KEYS)
    package = t.string("package", name, empty=False)
    module = t.string("module", package.replace("-", "_"), empty=False)
    commands = t.data.get("commands", {})
    if not isinstance(commands, dict):
        raise t.error("commands", "must be a table (cmake-dir, version)")
    c = _Table(commands, f"{where}.python.commands", origin, COMMAND_KEYS)
    return PythonProvider(
        package, module,
        _command(c, "cmake-dir", module, ["<PYTHON>", "-m", module, "--cmake-dir"]),
        _command(c, "version", module, ["<PYTHON>", "-m", module, "--version"], empty=True),
    )


def _parse_fetch(data: object, where: str, origin: str) -> FetchProvider:
    if not isinstance(data, dict):
        raise ConfigError(f"{origin}: {where}.fetch must be a table (leave it out to turn the provider off)")
    t = _Table(data, f"{where}.fetch", origin, FETCH_KEYS)
    if not t.has("url"):
        raise t.error("url", "is required: it is what turns the fetch provider on")
    url = t.string("url", "", empty=False)
    tag_format = t.string("tag-format", DEFAULT_TAG_FORMAT, empty=False)
    if "%s" not in tag_format:
        raise t.error("tag-format", "must contain %s")
    options = t.data.get("build-options", {})
    if not isinstance(options, dict) or not all(isinstance(v, str) for v in options.values()):
        raise t.error("build-options", "must be a table of strings")
    return FetchProvider(url, tag_format, dict(options), t.boolean("submodules", False))


def parse_dependency(
    name: str, data: object, origin: str, warnings: list[str], group: str | None = None
) -> Dependency:
    where = f"deps.{name}" if group is None else f"optional-deps.{group}.{name}"
    if not _NAME.match(name):
        raise ConfigError(f"{origin}: invalid dependency name '{name}'")
    if not isinstance(data, dict):
        raise ConfigError(f"{origin}: [{where}] must be a table")
    if "bundle" in data:
        raise ConfigError(
            f"{origin}: {where}.bundle was removed: shipping a dependency inside the wheel is written in CMake, "
            "`connective_install_dep(<name> RUNTIME DESTINATION <dir> ...)` (spec 8)"
        )
    t = _Table(data, where, origin, DEP_KEYS)

    spec = t.string("version-spec", "")
    _check_spec(spec, t)
    prefer = t.string("prefer-provider", "")
    if prefer and prefer not in PROVIDERS:
        raise t.error("prefer-provider", f"is '{prefer}', expected one of {', '.join(PROVIDERS)} or empty")
    runtime = t.boolean("runtime", False)
    buildtime = t.boolean("buildtime", True)
    if not runtime and not buildtime:
        raise ConfigError(f"{origin}: {where}: runtime and buildtime are both false, it would go nowhere")

    python = _parse_python(name, data["python"], where, origin) if "python" in data else None
    fetch = _parse_fetch(data["fetch"], where, origin) if "fetch" in data else None

    if runtime and python is None:
        raise t.error("runtime", "needs the python provider ([...python] table): only a pip package can be a requirement")
    if prefer in ("python", "uv", "pip") and python is None:
        warnings.append(f"{origin}: {where}: prefer-provider = {prefer}, but [{where}.python] is not set")
    if prefer == "fetch" and fetch is None:
        warnings.append(f"{origin}: {where}: prefer-provider = fetch, but {where}.fetch.url is not set")

    return Dependency(
        name=name, group=group,
        description=t.string("description", ""),
        version_spec=spec.replace(" ", ""),
        targets=t.strings("targets", [f"{name}::{name}"]),
        find_package=t.string("find-package", name, empty=False),
        optional=t.boolean("optional", False),
        prefer_provider=prefer, runtime=runtime, buildtime=buildtime,
        python=python, fetch=fetch,
    )


def load_dependencies(config: Config) -> Dependencies:
    origin = config.origin
    out = Dependencies()
    deps = config.data.get("deps", {})
    for name, body in deps.items():
        out.deps[name] = parse_dependency(name, body, origin, out.warnings)
    for group, members in config.data.get("optional-deps", {}).items():
        if not _NAME.match(group):
            raise ConfigError(f"{origin}: invalid group name '{group}'")
        if not isinstance(members, dict):
            raise ConfigError(f"{origin}: [optional-deps.{group}] must be a table of dependencies")
        out.groups[group] = {
            name: parse_dependency(name, body, origin, out.warnings, group) for name, body in members.items()
        }
    return out


# --------------------------------------------------------------------------- requirements


def requirement(dep: Dependency) -> str | None:
    """``liburlparser>=2.2.0,<3``; ``None`` for a dependency that is not a pip package."""
    return f"{dep.python.package}{dep.version_spec}" if dep.python else None


def requirements(deps: Dependencies, kind: str, groups: tuple[str, ...] = ()) -> list[str]:
    """PEP 508 requirements: ``build``, ``runtime`` or ``extra:<group>`` (spec 7.1).

    ``groups`` are the groups selected at build time; their buildtime entries join ``build`` (spec 6, option a).
    """
    out: list[str] = []

    def add(items: Any, flag: str) -> None:
        for dep in items:
            req = requirement(dep)
            if req and getattr(dep, flag) and req not in out:
                out.append(req)

    def group(name: str) -> dict[str, Dependency]:
        if name not in deps.groups:
            raise ConfigError(f"unknown group '{name}' (known: {', '.join(deps.groups) or 'none'})")
        return deps.groups[name]

    if kind == "build":
        add(deps.deps.values(), "buildtime")
        for name in groups:
            add(group(name).values(), "buildtime")
    elif kind == "runtime":
        add(deps.deps.values(), "runtime")
    elif kind.startswith("extra:"):
        add(group(kind[len("extra:") :]).values(), "runtime")
    else:
        raise ConfigError(f"unknown kind '{kind}' (build, runtime or extra:<group>)")
    return out


# --------------------------------------------------------------------------- lock


def check_lock(deps: Dependencies, lock: Lock) -> tuple[list[str], list[str]]:
    """``(warnings, errors)`` of the lock against the declared dependencies (spec 9)."""
    warnings: list[str] = []
    errors: list[str] = []
    for name, entry in lock.entries.items():
        dep = deps.deps.get(name)
        if dep is None:
            warnings.append(f"{LOCK_FILE}: [deps.{name}] is not declared in the settings (stale entry)")
        elif entry.provider == "fetch":
            if dep.fetch is None:
                warnings.append(f"{LOCK_FILE}: [deps.{name}] records provider fetch, but {name} has no fetch.url")
        else:
            if dep.python is None:
                warnings.append(f"{LOCK_FILE}: [deps.{name}] records provider {entry.provider}, but {name} has no python provider")
            if tag_to_version(entry.tag, dep.tag_format) is None:
                errors.append(
                    f"{LOCK_FILE}: [deps.{name}] tag '{entry.tag}' cannot name a pip version "
                    f"(format {dep.tag_format}); a commit id works with fetch only"
                )
    if stale_settings(deps, lock):
        warnings.append(f"{LOCK_FILE}: the recorded settings differ from the declared ones (run `connective deps record`)")
    return warnings, errors


def declared_settings(deps: Dependencies) -> dict[str, dict]:
    out = export(deps, Lock())["dependencies"]
    for entry in out.values():
        del entry["lock"]
    return out


def stale_settings(deps: Dependencies, lock: Lock) -> bool:
    return bool(lock.settings) and lock.settings != declared_settings(deps)


# --------------------------------------------------------------------------- command line


def _describe(dep: Dependency) -> str:
    flags = [f for f, on in (("build", dep.buildtime), ("runtime", dep.runtime), ("optional", dep.optional)) if on]
    name = dep.name if dep.group is None else f"{dep.group}/{dep.name}"
    spec = dep.version_spec or "any"
    return f"{name:<24} {spec:<16} providers: {', '.join(dep.providers) or 'none':<14} {' '.join(flags)}"


def _load(root: Path) -> tuple[Config, Dependencies]:
    config = load_config(root)
    return config, load_dependencies(config)


def cmd_validate(args: argparse.Namespace) -> int:
    config, deps = _load(args.root)
    warnings = list(deps.warnings)
    errors: list[str] = []
    lock_path = args.root / LOCK_FILE
    if lock_path.is_file():
        lock_warnings, errors = check_lock(deps, read_lock(lock_path))
        warnings += lock_warnings
    for message in warnings:
        print(f"warning: {message}", file=sys.stderr)
    for message in errors:
        print(f"error: {message}", file=sys.stderr)
    if errors:
        return 2
    count = len(deps.deps) + sum(len(g) for g in deps.groups.values())
    print(f"ok: {count} dependenc{'y' if count == 1 else 'ies'}, {len(warnings)} warning(s)")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    _, deps = _load(args.root)
    everything = list(deps.deps.values()) + [d for g in deps.groups.values() for d in g.values()]
    if args.json:
        print(json.dumps([asdict(d) for d in everything], indent=2))
    else:
        for dep in everything:
            print(_describe(dep))
    return 0


def cmd_requirements(args: argparse.Namespace) -> int:
    _, deps = _load(args.root)
    if args.with_pyproject:
        from connective.install import gather, read_project

        lines = gather(read_project(args.root), deps, [args.kind])
    else:
        lines = requirements(deps, args.kind, tuple(args.group or ()))
    for line in lines:
        print(line)
    return 0


def cmd_install(args: argparse.Namespace) -> int:
    from connective.install import DEFAULT_KINDS, install, read_project

    _, deps = _load(args.root)
    kinds = ["all"] if args.all else list(args.kind or DEFAULT_KINDS)
    return install(
        read_project(args.root), deps, kinds,
        installer=args.installer, python=args.python, extra=list(args.installer_args), dry_run=args.dry_run,
    )


def export(deps: Dependencies, lock: Lock) -> dict[str, Any]:
    """What the CMake resolver reads: the top level dependencies with defaults filled in, and their lock entry."""
    out: dict[str, Any] = {}
    for name, dep in deps.deps.items():
        entry = asdict(dep)
        del entry["name"], entry["group"]
        # written only when set, so that the recorded settings of other projects stay as they are
        if entry["fetch"] and not entry["fetch"]["submodules"]:
            del entry["fetch"]["submodules"]
        locked = lock.entries.get(name)
        entry["lock"] = None if locked is None else {
            "tag": locked.tag,
            "provider": locked.provider,
            "commit": locked.commit or "",
            "version": tag_to_version(locked.tag, dep.tag_format) or "",
        }
        out[name] = entry
    return {"schema": 1, "dependencies": out}


def cmd_export(args: argparse.Namespace) -> int:
    _, deps = _load(args.root)
    lock_path = args.root / LOCK_FILE
    lock = read_lock(lock_path) if lock_path.is_file() else Lock()
    for message in deps.warnings:
        print(f"warning: {message}", file=sys.stderr)
    warnings, errors = check_lock(deps, lock)
    for message in warnings:
        print(f"warning: {message}", file=sys.stderr)
    if errors:
        raise ConfigError("; ".join(errors))
    print(json.dumps(export(deps, lock), indent=2))
    return 0


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8").strip()


def cmd_record(args: argparse.Namespace) -> int:
    """Write connective.lock from what the build resolved (<build dir>/connective-deps/*.txt)."""
    _, deps = _load(args.root)
    build = args.build_dir / BUILD_SUBDIR
    pin = build / "pin.txt"
    if pin.is_file() and _read_text(pin).upper() in ("ON", "TRUE", "1"):
        raise ConfigError(
            "CONNECTIVE_DEPS_PIN is ON, so the build used the recorded versions and the lock is not updated. "
            "Configure with -DCONNECTIVE_DEPS_PIN=OFF, build, test, and record again."
        )
    check_owner(args.root)
    lock_path = args.root / LOCK_FILE
    lock = read_lock(lock_path) if lock_path.is_file() else Lock()
    entries = dict(lock.entries)
    for name in deps.deps:
        stem = build / name.lower()
        provider_file = stem.with_name(stem.name + ".provider.txt")
        if not provider_file.is_file():
            raise ConfigError(f"{provider_file} does not exist: the build did not resolve {name}. "
                              "Configure and run the tests first.")
        provider = _read_text(provider_file)
        if provider in ("none", "system"):
            why = "was not used by this build" if provider == "none" else "came from the system, which has no tag"
            print(f"{name}: {why}, its record is unchanged")
            continue
        tag_file = stem.with_name(stem.name + ".tag.txt")
        if not tag_file.is_file():
            raise ConfigError(f"{tag_file} does not exist: the build did not resolve {name}.")
        commit_file = stem.with_name(stem.name + ".commit.txt")
        commit = _read_text(commit_file) if provider == "fetch" and commit_file.is_file() else ""
        entries[name] = LockEntry(_read_text(tag_file), provider, commit or None)
        print(f"{name}: recorded {entries[name].tag} ({provider})")
    write_lock(lock_path, Lock(entries, declared_settings(deps), lock.connective_version, lock.vendor_files, lock.owner,
                               declared_fingerprint(lock_path.parent, lock.owner)))
    return 0


def _run(args: argparse.Namespace) -> int:
    args.root = args.root.resolve()
    if getattr(args, "build_dir", None) is not None:
        args.build_dir = args.build_dir.resolve()
    return int(args.handler(args))


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``connective deps`` and its commands."""
    parser = subs.add_parser(
        "deps",
        help="native dependencies: validate, list, requirements, install, export, record",
        description="Native dependencies: validate, list, requirements, install, export, record.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=textwrap.dedent(__doc__.split("Usage::")[1]),
    )
    subs = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)

    def add(name: str, help_: str, handler: Any) -> argparse.ArgumentParser:
        p = subs.add_parser(name, help=help_, description=help_)
        p.add_argument("--root", type=Path, default=Path.cwd(), help="project directory (default: cwd)")
        p.set_defaults(func=_run, handler=handler)
        return p

    from connective import edit  # noqa: PLC0415 (edit needs this module)

    edit.add_commands(add)
    from connective import update  # noqa: PLC0415 (update needs this module)

    update.add_commands(add)
    add("validate", "check settings, dependencies and the lock", cmd_validate)
    p = add("list", "the dependencies with every default filled in", cmd_list)
    p.add_argument("--json", action="store_true", help="machine readable")
    p = add("requirements", "PEP 508 requirements, one per line", cmd_requirements)
    p.add_argument("--kind", required=True, help="build | runtime | extra:<group>")
    p.add_argument("--group", action="append", help="a group selected at build time (kind build); repeatable")
    p.add_argument("--with-pyproject", action="store_true",
                   help="also the requirements of pyproject.toml; then --kind may be group:<name> or all")
    p = add("install", "install requirements into an environment", cmd_install)
    p.add_argument("--kind", action="append",
                   help="build | runtime | extra:<name> | group:<name> | all; repeatable (default: build and runtime)")
    p.add_argument("--all", action="store_true", help="every kind: build, runtime, all extras and all dependency groups")
    p.add_argument("--installer", choices=("auto", "uv", "pip"), default="auto", help="uv when found, else pip")
    p.add_argument("--python", default=sys.executable, help="the interpreter whose environment is changed (default: this one)")
    p.add_argument("--dry-run", action="store_true", help="show what would be installed and the command; install nothing")
    p.add_argument("installer_args", nargs="*", metavar="INSTALLER-ARGS", help="after --: passed to uv pip / pip install")
    add("export", "JSON for the CMake resolver", cmd_export)
    p = add("record", "write connective.lock from what a build resolved", cmd_record)
    p.add_argument("--build-dir", type=Path, required=True, help="the CMake build directory that resolved the dependencies")
