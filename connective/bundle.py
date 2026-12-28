"""
connective.bundle
~~~~~~~~~~~~~~~
``connective bundle``: what a wheel, or an installed package, has inside it from its native dependencies.

The build writes ``<package>/connective_runtime/bundle.json`` (``connective_package()`` in ConnectiveDeps.cmake, spec 8): every
dependency it resolved, with version and provider, and what of it was installed into the wheel. This module finds that file
in a wheel (``.whl``), in a directory (a package, a site-packages, an unpacked wheel) or in an importable package, and prints it.

    connective bundle novasvg-0.11.6-cp312-cp312-win_amd64.whl
    connective bundle --package novasvg
    connective bundle ./site-packages --json
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from connective.errors import ConnectiveError

REPORT_DIR = "connective_runtime"
REPORT_FILE = "bundle.json"
SCHEMA = 1


@dataclass
class Report:
    location: str  # where it was read: a path, or <wheel>:<path inside the wheel>
    data: dict[str, Any]

    @property
    def package(self) -> str:
        return str(self.data.get("package", ""))

    @property
    def dependencies(self) -> dict[str, dict[str, Any]]:
        return dict(self.data.get("dependencies", {}))


def parse_report(text: str, location: str) -> Report:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConnectiveError(f"{location}: not valid JSON ({exc})") from exc
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise ConnectiveError(f"{location}: not a connective bundle report of schema {SCHEMA} (written by a newer connective?)")
    if not isinstance(data.get("dependencies", {}), dict):
        raise ConnectiveError(f"{location}: 'dependencies' must be an object")
    return Report(location, data)


def _is_report(name: str) -> bool:
    parts = name.replace("\\", "/").split("/")
    return len(parts) >= 2 and parts[-1] == REPORT_FILE and parts[-2] == REPORT_DIR


def find_reports(source: Path) -> list[Report]:
    """Every connective_runtime/bundle.json in <source>: a wheel, a directory or the report file itself."""
    if not source.exists():
        raise ConnectiveError(f"{source}: no such file or directory")
    reports: list[Report] = []
    if source.is_file() and zipfile.is_zipfile(source):
        with zipfile.ZipFile(source) as archive:
            for name in sorted(n for n in archive.namelist() if _is_report(n)):
                reports.append(parse_report(archive.read(name).decode("utf-8"), f"{source.name}:{name}"))
    elif source.is_file():
        reports.append(parse_report(source.read_text(encoding="utf-8"), str(source)))
    else:
        found = sorted(p for p in source.rglob(REPORT_FILE) if p.parent.name == REPORT_DIR)
        for path in found:
            reports.append(parse_report(path.read_text(encoding="utf-8"), str(path)))
    if not reports:
        raise ConnectiveError(
            f"{source}: no {REPORT_DIR}/{REPORT_FILE} in it (the package was not built with connective_package())"
        )
    return reports


def package_directory(name: str) -> Path:
    """The directory of an importable package, found without importing it."""
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError) as exc:
        raise ConnectiveError(f"package '{name}' cannot be looked up: {exc}") from exc
    locations = list(spec.submodule_search_locations or []) if spec else []
    if not locations:
        raise ConnectiveError(f"package '{name}' is not installed in this interpreter (or is not a package)")
    return Path(locations[0])


def _installed(entry: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for kind, info in dict(entry.get("installed", {})).items():
        files = ", ".join(info.get("files") or info.get("targets") or [])
        lines.append(f"{kind:<8} {info.get('destination', '?')}" + (f"  [{files}]" if files else ""))
    return lines


def format_report(report: Report) -> str:
    data = report.data
    title = " ".join(x for x in (report.package, str(data.get("version", ""))) if x) or "package"
    built = f", built with connective {data['connective']}" if data.get("connective") else ""
    out = [f"{title}{built}", f"  {report.location}"]
    dependencies = report.dependencies
    if not dependencies:
        out.append("  no dependencies were resolved")
    for name, entry in dependencies.items():
        notes = ["runtime requirement"] if entry.get("runtime") else []
        installed = _installed(entry)
        if not installed:
            notes.append("not bundled")
        head = f"  {name} {entry.get('version', '?')} ({entry.get('provider', '?')})"
        out.append(head + (": " + ", ".join(notes) if notes else ""))
        out.extend(f"      {line}" for line in installed)
    return "\n".join(out)


def cmd_bundle(args: argparse.Namespace) -> int:
    if bool(args.path) == bool(args.package):
        raise ConnectiveError("give a PATH (wheel, directory or bundle.json) or --package NAME, not both and not neither")
    source = package_directory(args.package) if args.package else Path(args.path)
    reports = find_reports(source)
    if args.json:
        print(json.dumps([{"location": r.location, **r.data} for r in reports], indent=2))
    else:
        print("\n\n".join(format_report(r) for r in reports))
    return 0


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    help_ = "show what a wheel or an installed package has bundled from its native dependencies"
    parser = subs.add_parser(
        "bundle",
        help=help_,
        description=f"{help_.capitalize()}: reads connective_runtime/bundle.json, which connective_package() in CMake wrote.",
    )
    parser.add_argument("path", nargs="?", help="a .whl, a directory (package, site-packages, unpacked wheel) or a bundle.json")
    parser.add_argument("--package", metavar="NAME", help="an importable package instead of a path")
    parser.add_argument("--json", action="store_true", help="print the reports as JSON")
    parser.set_defaults(func=cmd_bundle)
