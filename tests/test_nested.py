"""A fetched dependency that vendors its own copy of the resolver does not change the project's."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RESOLVER = Path(__file__).parents[1] / "connective" / "cmake" / "ConnectiveDeps.cmake"
pytestmark = pytest.mark.skipif(not (shutil.which("cmake") and shutil.which("git")), reason="needs cmake and git")


def project(root: Path, name: str, lines: str, deps: tuple[str, ...] = ()) -> Path:
    source = root / name
    (source / "cmake").mkdir(parents=True)
    (source / "CMakeLists.txt").write_text(
        f"cmake_minimum_required(VERSION 3.20)\nproject({name} NONE)\n{lines}add_library({name} INTERFACE)\n", encoding="utf-8")
    tables = "".join(f'[deps.{dep}]\nversion-spec = ">=1"\ntargets = ["{dep}"]\nfetch.url = "{(root / dep).as_uri()}"\n'
                     for dep in deps)
    (source / "connective.toml").write_text(f"schema = 1\n{tables}", encoding="utf-8")
    shutil.copy(RESOLVER, source / "cmake")
    return source


def commit(source: Path) -> None:
    git = ["git", "-C", str(source), "-c", "user.name=t", "-c", "user.email=t@t"]
    for args in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "x"], ["tag", "v1.0.0"]):
        subprocess.run([*git, *args], check=True)


@pytest.mark.parametrize("older", [False, True], ids=["current", "without-the-check"])
def test_nested_projects_do_not_interfere(tmp_path: Path, older: bool) -> None:
    load = "include(cmake/ConnectiveDeps.cmake)\nconnective_deps_load()\n"
    for name in ("leaf", "other"):
        commit(project(tmp_path, name, ""))
    child = project(tmp_path, "child", load + "connective_resolve_dep(leaf)\n", ("leaf",))
    resolver = child / "cmake" / "ConnectiveDeps.cmake"  # a different version; an older one has no "loaded once" check
    text = resolver.read_text(encoding="utf-8")
    if older:
        check = "if(COMMAND connective_deps_load AND NOT _connective_reload)\n    return()\nendif()\n"
        assert check in text
        text = text.replace(check, "include_guard(GLOBAL)\n")
    resolver.write_text(text + '\nfunction(connective_deps_names out)\n    set(${out} "from-the-child" PARENT_SCOPE)\nendfunction()\n',
                        encoding="utf-8")
    commit(child)
    parent = project(tmp_path, "parent", load + "connective_resolve_dep(child)\nconnective_deps_names(names)\n"
                     'message(STATUS "NAMES=${names}")\nconnective_resolve_dep(other)\n', ("child", "other"))

    result = subprocess.run(
        ["cmake", "-S", str(parent), "-B", str(tmp_path / "build"), "-DCONNECTIVE_DEPS_PROVIDER=fetch",
         "-DCONNECTIVE_DEPS_PIN=OFF", f"-DCONNECTIVE_DEPS_PYTHON={sys.executable}"],
        capture_output=True, text=True, check=False)

    assert result.returncode == 0, result.stdout + result.stderr
    assert "NAMES=child;other" in result.stdout
