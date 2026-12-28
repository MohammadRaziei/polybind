"""
connective.ship
~~~~~~~~~~~~~
``connective test`` builds and tests; ``connective dist`` builds, tests and packs what was tested into ``dist/``.
Both only run the usual tools (cmake, ctest, python -m build, pip, pytest) and print each command.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
from pathlib import Path

from connective import build
from connective.config import load_config
from connective.errors import ConnectiveError

TARGETS = ("cpp", "python")


def _has_ctest(root: Path) -> bool:
    """Whether some CMakeLists.txt adds tests: a CMake file that only drives the wheel build has none."""
    for directory, folders, files in os.walk(root):
        folders[:] = [f for f in folders if not (f.startswith((".", "build", "_")) or f in ("dist", "vendor", "node_modules"))]
        if "CMakeLists.txt" in files:
            text = Path(directory, "CMakeLists.txt").read_text(encoding="utf-8", errors="replace")
            if re.search(r"^\s*(add_test|enable_testing)\s*\(|include\(\s*CTest", text, re.MULTILINE | re.IGNORECASE):
                return True
    return False


def _targets(root: Path, chosen: str | None) -> list[str]:
    if chosen:
        return [chosen]
    if listed := build.settings(root, "test").get("targets"):
        return listed
    markers = {"cpp": "CMakeLists.txt", "python": "pyproject.toml"}
    found = [name for name in TARGETS if (root / markers[name]).is_file()]
    if not found:
        raise ConnectiveError(f"{root}: no CMakeLists.txt and no pyproject.toml")
    return found


def _python_tests(root: Path) -> Path | None:
    tests = root / "tests"
    return tests if tests.is_dir() and any([*tests.rglob("test_*.py"), *tests.rglob("*_test.py")]) else None


def _build_args(root: Path, args: argparse.Namespace, **extra: object) -> argparse.Namespace:
    return argparse.Namespace(root=root, provider=args.provider, define=args.define, dry_run=args.dry_run, jobs=args.jobs,
                              **extra)


def _test_cpp(root: Path, args: argparse.Namespace, strict: bool) -> None:
    own = build.settings(root, "test", "cpp")
    if build.cmd_cpp(_build_args(root, args, build_dir=args.build_dir, config=args.config, no_test=True)):
        raise ConnectiveError("cpp: build failed")
    args.config = args.config or build.settings(root, "build", "cpp").get("config", "Release")
    directory = _build_dir(root, args)
    build.prepare(root, "test", "cpp", args.dry_run)
    if "test-command" in own:
        if args.filter or args.extra:
            raise ConnectiveError("cpp: -k and -- cannot be added to test-command")
        build.shell(own["test-command"], root, args.dry_run)
        if not args.dry_run:
            print("cpp: passed")
        return
    command = ["ctest", "--test-dir", str(directory), "-C", args.config]
    parallel = ["-j", str(args.jobs)] if args.jobs else []  # tests run in parallel only when asked: they may share files
    if args.dry_run:
        build._run([*command, *parallel, "--output-on-failure", *own.get("test-args", [])], True)
        return
    if shutil.which("ctest") is None:
        raise ConnectiveError("'ctest' is not on PATH: install CMake")
    listing = subprocess.run([*command, "-N"], check=False, capture_output=True, text=True).stdout
    total = re.search(r"Total Tests:\s*(\d+)", listing)
    if not total or total.group(1) == "0":
        if strict:
            raise ConnectiveError("cpp: no tests found (enable_testing() and add_test() in CMakeLists.txt)")
        print("cpp: skipped (no tests found)")
        return
    command += ["-R", args.filter] if args.filter else []
    if args.filter and re.search(r"Total Tests:\s*0\b", subprocess.run(
            [*command, "-N"], check=False, capture_output=True, text=True).stdout):
        args.unmatched.append("cpp")
        print(f"cpp: skipped (nothing matches -k {args.filter})")
        return
    command += [*parallel, "--output-on-failure", "--no-tests=error", *own.get("test-args", [])]
    if build._run([*command, *args.extra], False):
        raise ConnectiveError("cpp: tests failed")
    print("cpp: passed")


def _build_dir(root: Path, args: argparse.Namespace) -> Path:
    return (root / (args.build_dir or build.settings(root, "build", "cpp").get("build-dir", "build"))).resolve()


def _python_settings(root: Path) -> dict:
    """[test.python], with what [tool.cibuildwheel] already says about testing as the fallback."""
    pyproject = root / "pyproject.toml"
    wheels = build.read_toml(pyproject).get("tool", {}).get("cibuildwheel", {}) if pyproject.is_file() else {}
    own = build.settings(root, "test", "python")
    inherited = {k: wheels[k] for k in ("test-command", "test-requires", "test-extras") if k in wheels}
    if "test-args" in own:
        inherited.pop("test-command", None)
    return {**inherited, **own}


def _wheel(root: Path, args: argparse.Namespace, outdir: Path) -> Path | None:
    """Build (and repair) the wheel into ``outdir``."""
    if build.cmd_python(_build_args(root, args, outdir=outdir, no_repair=args.no_repair, no_isolation=args.no_isolation)):
        raise ConnectiveError("python: build failed")
    if args.dry_run:
        return None
    wheels = list(outdir.glob("*.whl"))
    if len(wheels) != 1:
        raise ConnectiveError(f"python: expected one wheel, got {len(wheels)}")
    return wheels[0]


def _test_python(root: Path, args: argparse.Namespace, wheel: Path | None, work: Path, strict: bool) -> None:
    """Install the wheel in a fresh environment and run the project's tests against it, not against the sources."""
    own = _python_settings(root)
    tests = _python_tests(root)
    if tests is None and "test-command" not in own:
        if strict:
            raise ConnectiveError("python: no tests found (tests/test_*.py)")
        print("python: skipped (no tests found)")
        return
    venv = work / "venv"
    scripts = venv / ("Scripts" if os.name == "nt" else "bin")
    python = str(scripts / ("python.exe" if os.name == "nt" else "python"))
    package = str(wheel or "<wheel>")
    if extras := own.get("test-extras"):
        package += f"[{extras if isinstance(extras, str) else ','.join(extras)}]"
    requires = own.get("test-requires", [])
    requires = requires.split() if isinstance(requires, str) else requires
    for step in ([sys.executable, "-m", "venv", str(venv)],
                 [python, "-m", "pip", "install", "-q", package, "pytest", *requires]):
        if build._run(step, args.dry_run):
            raise ConnectiveError("python: could not prepare the test environment")
    os.environ["PATH"] = f"{scripts}{os.pathsep}{os.environ['PATH']}"  # hooks use the test environment
    build.prepare(root, "test", "python", args.dry_run)
    if command := own.get("test-command"):
        if args.filter or args.extra:
            raise ConnectiveError("python: -k and -- cannot be added to test-command")
        build.shell(command, root, args.dry_run, cwd=work)  # not in the sources, which would shadow the wheel
        if not args.dry_run:
            print("python: passed")
        return
    pytest = [python, "-m", "pytest", str(tests), "--import-mode=importlib", "-p", "no:cacheprovider"]
    pytest += ["-k", args.filter] if args.filter else []
    code = build._run([*pytest, *own.get("test-args", []), *args.extra], args.dry_run, cwd=work)
    if code == 5 and args.filter:
        args.unmatched.append("python")
        print(f"python: skipped (nothing matches -k {args.filter})")
    elif code == 5 and not strict:
        print("python: skipped (pytest collected nothing)")
    elif code:
        raise ConnectiveError(f"python: tests failed (pytest exit code {code})")
    elif not args.dry_run:
        print("python: passed")


def cmd_test(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    if args.extra and not args.target:
        raise ConnectiveError("arguments after -- need a target: connective test cpp|python -- ...")
    failed, args.unmatched = [], []
    targets = _targets(root, args.target)
    listed = build.settings(root, "test").get("targets", [])
    for target in targets:
        try:
            strict = bool(args.target) or target in listed
            if target == "cpp" and not strict and not _has_ctest(root):
                print("cpp: skipped (no add_test() in CMakeLists.txt)")
            elif target == "cpp":
                _test_cpp(root, args, strict)
            elif _python_tests(root) is None and "test-command" not in _python_settings(root) and not strict:
                print("python: skipped (no tests found)")  # do not build a wheel for nothing
            else:
                with tempfile.TemporaryDirectory() as temporary:
                    work = Path(temporary)
                    _test_python(root, args, _wheel(root, args, work / "wheel"), work, strict)
        except ConnectiveError as exc:  # one target's failure does not hide the other's result
            print(f"connective: {exc}", file=sys.stderr)
            failed.append(target)
    if args.filter and len(args.unmatched) == len(targets):
        print(f"connective: no test matches -k {args.filter}", file=sys.stderr)
        return 1
    return 1 if failed else 0


def _pack_cpp(root: Path, args: argparse.Namespace, work: Path, stage: Path, fmt: str) -> None:
    args.config = args.config or build.settings(root, "build", "cpp").get("config", "Release")
    directory = _build_dir(root, args)
    if args.dry_run:
        build._run(["cmake", "--install", str(directory), "--config", args.config, "--prefix", "<staging>"], True)
        return
    cache = (directory / "CMakeCache.txt").read_text(encoding="utf-8", errors="replace")
    found = dict(re.findall(r"^CMAKE_PROJECT_(NAME|VERSION):\w+=(.+)$", cache, re.MULTILINE))
    base = "-".join(filter(None, (found.get("NAME", root.name), found.get("VERSION"))))
    prefix = work / "install" / base
    if build._run(["cmake", "--install", str(directory), "--config", args.config, "--prefix", str(prefix)], False):
        raise ConnectiveError("cpp: install failed")
    if not prefix.is_dir() or not any(p.is_file() for p in prefix.rglob("*")):
        raise ConnectiveError("cpp: nothing was installed: add install() rules to CMakeLists.txt")
    platform = sysconfig.get_platform().replace("_", "-")
    stage.mkdir(parents=True, exist_ok=True)
    archive = stage / f"{base}-{platform}-{args.config.lower()}.{fmt}"
    flags = ["cfz", str(archive)] if fmt == "tar.gz" else ["cf", str(archive), "--format=zip"]
    if build._run(["cmake", "-E", "tar", *flags, base], False, cwd=prefix.parent):
        raise ConnectiveError("cpp: could not pack the archive")


def cmd_dist(args: argparse.Namespace) -> int:
    root = args.root.resolve()
    settings = load_config(root).data.get("dist", {})
    needs = settings.get("needs")
    test = not args.skip_test and (needs is None or "test" in needs)
    strict = needs is not None and "test" in needs
    args.filter, args.extra, args.unmatched = None, [], []
    out = (root / (args.outdir or settings.get("dir", "dist"))).resolve()
    with tempfile.TemporaryDirectory() as temporary:
        work = Path(temporary)
        stage = work / "stage"  # nothing reaches the output directory until every target succeeded
        for target in _targets(root, args.target):
            if target == "cpp":
                if test:
                    _test_cpp(root, args, strict)
                elif build.cmd_cpp(_build_args(root, args, build_dir=args.build_dir, config=args.config, no_test=True)):
                    raise ConnectiveError("cpp: build failed")
                default = "zip" if sys.platform == "win32" else "tar.gz"
                fmt = args.dist_format or settings.get("cpp", {}).get("dist-format", default)
                _pack_cpp(root, args, work, stage, fmt)
            else:
                wheel = _wheel(root, args, stage)
                if test:
                    _test_python(root, args, wheel, work, strict)  # the very file that is shipped
                if settings.get("python", {}).get("sdist", False):
                    command = [sys.executable, "-m", "build", "--sdist", "--outdir", str(stage), str(root)]
                    if build._run(command, args.dry_run):
                        raise ConnectiveError("python: sdist failed")
        if not args.dry_run:
            out.mkdir(parents=True, exist_ok=True)
            for file in sorted(stage.iterdir()):
                shutil.move(str(file), out / file.name)
                print(f"dist: {out / file.name}")
    return 0


def add_parser(subs: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    """Register ``connective test`` and ``connective dist``."""
    for name, func, text in (("test", cmd_test, "build, then test"), ("dist", cmd_dist, "build, test and pack")):
        p = subs.add_parser(name, help=text, description=text.capitalize() + ".")
        p.add_argument("target", nargs="?", choices=TARGETS, help="default: what the project has")
        p.add_argument("--root", type=Path, default=Path.cwd(), help="project directory (default: cwd)")
        p.add_argument("-j", "--jobs", type=build.job_count, help="parallel jobs for the build and ctest; 0: the number of CPUs")
        p.add_argument("--provider", choices=build.PROVIDERS, help="CONNECTIVE_DEPS_PROVIDER for this build")
        p.add_argument("-D", dest="define", action="append", default=[], metavar="VAR=VALUE", help="a CMake definition")
        p.add_argument("--build-dir", type=Path, help="cpp; default: build")
        p.add_argument("--config", help="cpp build type (default: Release)")
        p.add_argument("--no-repair", action="store_true", help="python: keep the wheel as built")
        p.add_argument("--no-isolation", action="store_true", help="passed to python -m build")
        p.add_argument("--dry-run", action="store_true", help="print the commands, run nothing")
        if name == "test":
            p.add_argument("-k", dest="filter", help="ctest -R (a regex) and pytest -k (an expression)")
            p.set_defaults(func=func, extra=[])
        else:
            p.add_argument("--skip-test", action="store_true", help="pack without testing")
            p.add_argument("--dist-format", choices=("tar.gz", "zip"), help="cpp; default: zip on Windows, else tar.gz")
            p.add_argument("--outdir", type=Path, help="default: dist")
            p.set_defaults(func=func)
