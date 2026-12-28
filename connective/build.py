"""
connective.build
~~~~~~~~~~~~~~
``connective build cpp`` runs cmake (configure, build) and ctest; ``connective build python`` builds the wheel and repairs it.
Both only run the usual tools and print each command; nothing is generated.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from connective.config import read_toml
from connective.errors import ConnectiveError

PROVIDERS = ("auto", "lock", "python", "uv", "pip", "fetch", "system")


def installed(distribution: str) -> bool:
    """Whether the distribution is installed. Importability is not enough: a ``build/`` directory imports as ``build``."""
    try:
        importlib.metadata.distribution(distribution)
    except importlib.metadata.PackageNotFoundError:
        return False
    return True


def _run(command: list[str], dry_run: bool, cwd: Path | None = None) -> int:
    print("+ " + shlex.join(command), flush=True)
    return 0 if dry_run else subprocess.run(command, check=False, cwd=cwd).returncode


def _defines(args: argparse.Namespace) -> list[str]:
    provider = [f"CONNECTIVE_DEPS_PROVIDER={args.provider}"] if args.provider else []
    return provider + args.define


def cmd_cpp(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    if not (root / "CMakeLists.txt").is_file():
        raise ConnectiveError(f"{root}: no CMakeLists.txt")
    for tool in ("cmake",) if args.no_test else ("cmake", "ctest"):
        if not args.dry_run and shutil.which(tool) is None:
            raise ConnectiveError(f"'{tool}' is not on PATH: install CMake")
    build = str((root / args.build_dir).resolve())
    steps = [
        ["cmake", "-S", str(root), "-B", build, f"-DCMAKE_BUILD_TYPE={args.config}",
         *(f"-D{d}" for d in _defines(args))],
        ["cmake", "--build", build, "--config", args.config, "--parallel"],
    ]
    if not args.no_test:
        steps.append(["ctest", "--test-dir", build, "-C", args.config, "--output-on-failure"])
    for step in steps:
        if _run(step, args.dry_run):
            return 1
    return 0


def cmd_python(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    pyproject = root / "pyproject.toml"
    if not pyproject.is_file():
        raise ConnectiveError(f"{root}: no pyproject.toml")
    backend = read_toml(pyproject).get("build-system", {}).get("build-backend", "")
    defines = _defines(args)
    if defines and not backend.startswith("scikit_build_core"):
        raise ConnectiveError(f"--provider and -D need the scikit-build-core backend, not '{backend or 'none'}'")
    needed = ["build"]
    if not args.no_repair:
        needed.append({"linux": "auditwheel", "darwin": "delocate", "win32": "delvewheel"}.get(sys.platform, "auditwheel"))
    missing = [name for name in needed if not installed(name)]
    if missing and not args.dry_run:
        raise ConnectiveError(f"{', '.join(missing)} not installed: pip install \"connective[build]\"")
    outdir = (root / args.outdir).resolve()
    with tempfile.TemporaryDirectory() as temporary:
        command = [sys.executable, "-m", "build", "--wheel", "--outdir", temporary]
        command += [f"-Ccmake.define.{d}" for d in defines]
        command += ["--no-isolation"] if args.no_isolation else []
        if _run([*command, str(root)], args.dry_run):
            return 1
        if args.dry_run:
            if not args.no_repair:
                print(f"+ connective repair -w {shlex.quote(str(outdir))} <wheel>  (platform wheels only)")
            return 0
        outdir.mkdir(parents=True, exist_ok=True)
        for wheel in sorted(Path(temporary).glob("*.whl")):
            if args.no_repair or wheel.name.endswith("-none-any.whl"):  # a pure wheel has nothing to repair
                shutil.move(str(wheel), outdir / wheel.name)
                print(f"built {outdir / wheel.name}")
            elif _run([sys.executable, "-m", "connective", "repair", "-w", str(outdir), str(wheel)], False, cwd=root):  # repair reads cwd
                return 1
    return 0


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``connective build``."""
    parser = subs.add_parser("build", help="build the C++ project or the wheel", description="Build the project.")
    targets = parser.add_subparsers(dest="target", metavar="TARGET", required=True)
    for name, func, text in (
        ("cpp", cmd_cpp, "cmake configure and build, then ctest"),
        ("python", cmd_python, "build the wheel, then repair it"),
    ):
        p = targets.add_parser(name, help=text, description=text)
        p.add_argument("--root", type=Path, default=Path.cwd(), help="project directory (default: cwd)")
        p.add_argument("--provider", choices=PROVIDERS, help="CONNECTIVE_DEPS_PROVIDER for this build")
        p.add_argument("-D", dest="define", action="append", default=[], metavar="VAR=VALUE", help="a CMake definition")
        p.add_argument("--dry-run", action="store_true", help="print the commands, run nothing")
        p.set_defaults(func=func)
        if name == "cpp":
            p.add_argument("--build-dir", type=Path, default=Path("build"), help="default: build")
            p.add_argument("--config", default="Release", help="build type (default: Release)")
            p.add_argument("--no-test", action="store_true", help="do not run ctest")
        else:
            p.add_argument("--outdir", type=Path, default=Path("dist"), help="default: dist")
            p.add_argument("--no-repair", action="store_true", help="keep the wheel as built")
            p.add_argument("--no-isolation", action="store_true", help="passed to python -m build")
