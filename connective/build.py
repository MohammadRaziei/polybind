"""
connective.build
~~~~~~~~~~~~~~
``connective build cpp`` runs cmake (configure, build); ``connective build python`` builds the wheel and repairs it.
Both only run the usual tools and print each command; nothing is generated.
"""

from __future__ import annotations

import argparse
import importlib.metadata
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from connective.config import load_config, read_toml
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


def settings(root: Path, section: str, target: str = "") -> dict:
    """[<section>] or [<section>.<target>] of the project's settings."""
    body = load_config(root).data.get(section, {})
    return body.get(target, {}) if target else body


def shell(command: str | list[str], root: Path, dry_run: bool, cwd: Path | None = None) -> None:
    """A hook from the settings, run by the shell in the project directory, like cibuildwheel does."""
    command = command if isinstance(command, str) else " && ".join(command)  # cibuildwheel allows a list
    command = command.replace("{project}", str(root)).replace("{package}", str(root))
    print("+ " + command, flush=True)
    if not dry_run and subprocess.run(command, shell=True, check=False, cwd=cwd or root).returncode:
        raise ConnectiveError(f"command failed: {command}")


def prepare(root: Path, section: str, target: str, dry_run: bool) -> None:
    """Set the environment of the step and run its before-<section> hook."""
    os.environ.update(settings(root, section).get("environment", {}))
    hook = settings(root, section, target).get(f"before-{section}")
    if hook:
        shell(hook, root, dry_run)


def _defines(args: argparse.Namespace) -> list[str]:
    provider = [f"CONNECTIVE_DEPS_PROVIDER={args.provider}"] if args.provider else []
    return provider + args.define


def job_count(text: str) -> int:
    """The value of -j: a number of jobs, or 0 for the number of CPUs."""
    if not text.isdigit():
        raise argparse.ArgumentTypeError(f"not a number of jobs: {text}")
    return int(text) or os.cpu_count() or 1


def cmd_cpp(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    if not (root / "CMakeLists.txt").is_file():
        raise ConnectiveError(f"{root}: no CMakeLists.txt")
    if not args.dry_run and shutil.which("cmake") is None:
        raise ConnectiveError("'cmake' is not on PATH: install CMake")
    prepare(root, "build", "cpp", args.dry_run)
    own = settings(root, "build", "cpp")
    args.config = args.config or own.get("config", "Release")
    build = str((root / (args.build_dir or own.get("build-dir", "build"))).resolve())
    steps = [
        ["cmake", "-S", str(root), "-B", build, f"-DCMAKE_BUILD_TYPE={args.config}",
         *own.get("cmake-args", []), *(f"-D{d}" for d in _defines(args))],
        ["cmake", "--build", build, "--config", args.config, *(["--parallel", str(args.jobs)] if args.jobs else [])],
    ]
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
    prepare(root, "build", "python", args.dry_run)
    if args.jobs:  # the backend's CMake build reads it
        os.environ["CMAKE_BUILD_PARALLEL_LEVEL"] = str(args.jobs)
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
        ("cpp", cmd_cpp, "cmake configure and build"),
        ("python", cmd_python, "build the wheel, then repair it"),
    ):
        p = targets.add_parser(name, help=text, description=text)
        p.add_argument("--root", type=Path, default=Path.cwd(), help="project directory (default: cwd)")
        p.add_argument("-j", "--jobs", type=job_count, help="parallel jobs; 0: the number of CPUs (default: not set)")
        p.add_argument("--provider", choices=PROVIDERS, help="CONNECTIVE_DEPS_PROVIDER for this build")
        p.add_argument("-D", dest="define", action="append", default=[], metavar="VAR=VALUE", help="a CMake definition")
        p.add_argument("--dry-run", action="store_true", help="print the commands, run nothing")
        p.set_defaults(func=func)
        if name == "cpp":
            p.add_argument("--build-dir", type=Path, default=None, help="default: build")
            p.add_argument("--config", default=None, help="build type (default: Release)")
            p.add_argument("--no-test", action="store_true", help="deprecated, no effect: build does not test")
        else:
            p.add_argument("--outdir", type=Path, default=Path("dist"), help="default: dist")
            p.add_argument("--no-repair", action="store_true", help="keep the wheel as built")
            p.add_argument("--no-isolation", action="store_true", help="passed to python -m build")
