"""
connective.cli
~~~~~~~~~~~~
The command line: one parser, one command per tool. Every tool lives in its own module and
registers itself with ``add_parser``; this module only builds the root parser and runs.

    connective init      :mod:`connective.init`     add connective to an existing project
    connective version   :mod:`connective.version`  show, change and tag the project version
    connective deps      :mod:`connective.deps`     native dependencies
    connective config    :mod:`connective.config`   the effective settings
    connective bundle    :mod:`connective.bundle`   what a wheel has bundled from its native dependencies
    connective cmake-dir                          the directory of ConnectiveDeps.cmake
    connective wrap      :mod:`connective.wrap`     one Python class for C++ template variants in a .pyi stub

Exit codes: 0 success; 1 a check that did not pass (``version check``); 2 a problem the user
can fix (bad input, missing file, invalid setting), printed as ``connective: error: ...``;
3 a bug in the generator.
"""

from __future__ import annotations

import argparse
import difflib
import functools
import io
import os
import sys

from connective.errors import ConnectiveError

_EPILOG = """\
run `connective COMMAND -h` for the options of a command

exit codes:
  0  success
  1  a check did not pass (connective version check)
  2  a problem you can fix: bad input, missing file, invalid setting
  3  a bug in the generator
"""


def _get_version() -> str:
    try:
        from importlib.metadata import version

        return version("connective")
    except Exception:  # noqa: BLE001 -- running from a source tree that is not installed
        return "0.0.0"


def _cmake_dir(_args: argparse.Namespace) -> int:
    from connective.deps import CMAKE_DIR

    print(CMAKE_DIR)
    return 0


def build_parser() -> argparse.ArgumentParser:
    from connective import (
        build,
        bundle,
        config,
        deps,
        init,
        repair,
        ship,
        sync,
        vendor,
        version,
        wrap,
    )

    parser = argparse.ArgumentParser(
        prog="connective",
        description="Helper for hybrid C++/Python projects: one version for the whole project,\n"
        "native dependencies, and a generator for type-dispatching Python classes.",
        formatter_class=functools.partial(
            argparse.RawDescriptionHelpFormatter, max_help_position=24
        ),
        epilog=_EPILOG,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {_get_version()}")
    subs = parser.add_subparsers(title="commands", dest="command", required=True)
    init.add_parser(subs)
    version.add_parser(subs)
    deps.add_parser(subs)
    config.add_parser(subs)
    bundle.add_parser(subs)
    subs.add_parser(
        "cmake-dir",
        help="print the directory of ConnectiveDeps.cmake",
        description="Print the directory of ConnectiveDeps.cmake, for include() in CMakeLists.txt.",
    ).set_defaults(func=_cmake_dir)
    wrap.add_parser(subs)
    vendor.add_parser(subs)
    sync.add_parser(subs)
    build.add_parser(subs)
    ship.add_parser(subs)
    repair.add_parser(subs)
    return parser


def _unknown_command(parser: argparse.ArgumentParser, argv: list[str]) -> str | None:
    """A hint for a first word that is not a command (``connective x.pyi`` was the old form of ``wrap``)."""
    first = argv[0] if argv else ""
    if not first or first.startswith("-"):
        return None
    subs = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    commands = list(subs.choices)
    if first in commands:
        return None
    if first.endswith(".pyi"):
        return f"unknown command '{first}'; to wrap a stub run: connective wrap {first}"
    close = difflib.get_close_matches(first, commands, n=1)
    hint = f"; did you mean '{close[0]}'?" if close else ""
    return f"unknown command '{first}'{hint} (choose from {', '.join(commands)})"


def _utf8_when_redirected() -> None:
    """A pipe or a file gets the locale encoding on Windows (cp1252), which has no arrows: write UTF-8 there."""
    if os.environ.get("PYTHONIOENCODING"):
        return  # the user chose
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
            stream.reconfigure(encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    _utf8_when_redirected()
    argv = sys.argv[1:] if argv is None else list(argv)
    parser = build_parser()
    if not argv:
        parser.print_help()
        return 0
    problem = _unknown_command(parser, argv)
    if problem:
        parser.print_usage(sys.stderr)
        print(f"connective: error: {problem}", file=sys.stderr)
        return 2
    extra: list[str] = []
    if argv[0] == "test" and "--" in argv:  # the rest goes to ctest or pytest as it is
        cut = argv.index("--")
        argv, extra = argv[:cut], argv[cut + 1:]
    args = parser.parse_args(argv)
    if extra:
        args.extra = extra
    try:
        return int(args.func(args))
    except ConnectiveError as exc:
        print(f"connective: error: {exc}", file=sys.stderr)
        return 2
