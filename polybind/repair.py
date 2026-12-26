"""
polybind.repair
~~~~~~~~~~~~~~~
``polybind repair -w DIR WHEEL``: run auditwheel, delocate or delvewheel on a wheel, leaving out the shared libraries of the
run-time dependencies (their own wheels bring them). Their names are the ones the build recorded in ``bundle.json``.
Needs the tool of the platform: ``pip install "polybind[repair]"``. It does not replace these tools, it calls them.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

from polybind.errors import PolybindError

_MACOS_ARCHS = {"universal2": "x86_64,arm64", "x86_64": "x86_64", "arm64": "arm64"}


def runtime_libraries(wheel: Path) -> list[str]:
    try:
        with zipfile.ZipFile(wheel) as archive:
            reports = [n for n in archive.namelist() if n.endswith("polybind_runtime/bundle.json")]
            if not reports:
                raise PolybindError(f"{wheel.name}: no polybind_runtime/bundle.json (is polybind_package() in the build?)")
            data = [json.loads(archive.read(n)) for n in reports]
    except (OSError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        raise PolybindError(f"{wheel}: cannot be read ({exc})") from exc
    if any("runtime_libraries" not in d for d in data):
        raise PolybindError(f"{wheel.name}: built with an older polybind, which did not record the library names")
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
        raise PolybindError(f"{wheel.name}: no repair tool for the platform '{platform}'")
    return [tool, *args, *extra, str(wheel)]


def cmd_repair(args: argparse.Namespace) -> int:
    call = command(args.wheel, args.wheel_dir, runtime_libraries(args.wheel), args.tool_args)
    program = shutil.which(call[0])
    if program is None:
        raise PolybindError(f'{call[0]} is not installed (pip install "polybind[repair]")')
    print("+ " + " ".join(call), flush=True)
    return subprocess.run([program, *call[1:]], check=False).returncode


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``polybind repair``."""
    p = subs.add_parser("repair", help="run the wheel repair tool of the platform, without the run-time libraries")
    p.add_argument("wheel", type=Path)
    p.add_argument("-w", "--wheel-dir", type=Path, required=True, help="where the repaired wheel goes")
    p.add_argument("--tool-arg", dest="tool_args", action="append", default=[], metavar="ARG",
                   help="passed on to the tool, e.g. --tool-arg=--require-archs=x86_64")
    p.set_defaults(func=cmd_repair)
