"""
connective.repair
~~~~~~~~~~~~~~~
``connective repair -w DIR WHEEL``: run auditwheel, delocate or delvewheel on a wheel, leaving out the shared libraries of the
run-time dependencies (their own wheels bring them). Their names are the ones the build recorded in ``bundle.json``.
Needs the tool of the platform: ``pip install "connective[repair]"``. It does not replace these tools, it calls them.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

from connective.config import load_config
from connective.deps import load_dependencies
from connective.errors import ConnectiveError

_MACOS_ARCHS = {"universal2": "x86_64,arm64", "x86_64": "x86_64", "arm64": "arm64"}


def _without_report(wheel: str, root: Path) -> None:
    """A wheel with no ``bundle.json``: whether that is fine depends on the settings of the project in ``root``."""
    config = load_config(root)
    if not config.sources:
        print(f"connective repair: warning: {wheel} has no connective_runtime/bundle.json and {root} has no connective settings: "
              "every library is copied into the wheel", file=sys.stderr)
        return
    deps = load_dependencies(config)
    found = [d.name for table in (deps.deps, *deps.groups.values()) for d in table.values() if d.runtime]
    if found:
        raise ConnectiveError(f"{wheel}: no connective_runtime/bundle.json, but {', '.join(found)} is a run-time dependency whose "
                            "libraries must stay out of the wheel; call connective_package() in CMake")


def runtime_libraries(wheel: Path, root: Path | None = None) -> list[str]:
    root = root or Path.cwd()
    try:
        with zipfile.ZipFile(wheel) as archive:
            reports = [n for n in archive.namelist() if n.endswith("connective_runtime/bundle.json")]
            if not reports:
                _without_report(wheel.name, root)
            data = [json.loads(archive.read(n)) for n in reports]
    except (OSError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        raise ConnectiveError(f"{wheel}: cannot be read ({exc})") from exc
    if any("runtime_libraries" not in d for d in data):
        raise ConnectiveError(f"{wheel.name}: built with an older connective, which did not record the library names")
    return sorted({name for d in data for name in d["runtime_libraries"]})


def command(wheel: Path, destination: Path, libraries: list[str], extra: list[str]) -> list[str]:
    """The call of the repair tool for the platform of the wheel (its file name says which)."""
    platform = wheel.stem.split("-")[-1]
    if platform.startswith("win"):
        tool, args = "delvewheel", ["repair", "--ignore-existing"]
        for name in libraries:
            args += ["--exclude", name]
        args += ["-w", str(destination)]
    elif platform.startswith("macosx"):
        tool, args = "delocate-wheel", ["--ignore-missing-dependencies"]
        # every architecture that the file name promises must really be in the libraries
        archs = next((a for end, a in _MACOS_ARCHS.items() if platform.endswith(end)), None)
        if archs and not any(a.startswith("--require-archs") for a in extra):
            args += ["--require-archs", archs]
        for name in libraries:
            args += ["--exclude", name.split(".")[0]]  # a part of the path: libhttpp.0.dylib -> libhttpp
        args += ["-w", str(destination)]
    elif "linux" in platform:
        tool, args = "auditwheel", ["repair"]
        for name in libraries:
            args += ["--exclude", name]
        args += ["-w", str(destination)]
    else:
        raise ConnectiveError(f"{wheel.name}: no repair tool for the platform '{platform}'")
    return [tool, *args, *extra, str(wheel)]


def cmd_repair(args: argparse.Namespace) -> int:
    call = command(args.wheel, args.wheel_dir, runtime_libraries(args.wheel), args.tool_args)
    program = shutil.which(call[0])
    if program is None:
        raise ConnectiveError(f'{call[0]} is not installed (pip install "connective[repair]")')
    print("+ " + " ".join(call), flush=True)
    return subprocess.run([program, *call[1:]], check=False).returncode


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``connective repair``."""
    p = subs.add_parser("repair", help="run the wheel repair tool of the platform, without the run-time libraries")
    p.add_argument("wheel", type=Path)
    p.add_argument("-w", "--wheel-dir", type=Path, required=True, help="where the repaired wheel goes")
    p.add_argument("--tool-arg", dest="tool_args", action="append", default=[], metavar="ARG",
                   help="passed on to the tool, e.g. --tool-arg=--require-archs=x86_64")
    p.set_defaults(func=cmd_repair)
