from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from connective.lock import read_lock
from connective.update import satisfies


def run(*args: object, cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "connective", *map(str, args)], cwd=cwd, capture_output=True, text=True)


def git(cwd: Path, *args: str) -> str:
    base = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "tag.gpgsign=false", "-c", "commit.gpgsign=false"]
    return subprocess.run([*base, *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


def project(tmp_path: Path, spec: str = ">=1,<2") -> tuple[Path, str]:
    repo, proj = tmp_path / "repo", tmp_path / "proj"
    repo.mkdir()
    proj.mkdir()
    git(repo, "init", "-q")
    git(repo, "commit", "-q", "--allow-empty", "-m", "a")
    for tag in ("v1.0.0", "v2.0.0", "v1.9.0rc1"):
        git(repo, "tag", tag)
    git(repo, "tag", "-a", "v1.10.0", "-m", "annotated")
    (proj / "connective.toml").write_text(
        f'schema = 1\n[deps.x]\nversion-spec = "{spec}"\ntargets = ["x::x"]\nfetch.url = "{repo.as_posix()}"\n'
    )
    return proj, git(repo, "rev-parse", "HEAD")


@pytest.mark.parametrize(("version", "spec", "ok"), [
    ("2.2", "==2.2.0", True), ("2.2.5", "~=2.2.1", True), ("2.3", "~=2.2.1", False),
    ("1.10", ">1.9", True), ("2.0.0", "<2", False), ("1.0", "!=1", False), ("3", "", True),
])
def test_satisfies(version: str, spec: str, ok: bool) -> None:
    assert satisfies(version, spec) is ok


def test_update_locks_the_newest_allowed_tag(tmp_path: Path) -> None:
    proj, commit = project(tmp_path)
    assert run("deps", "update", "--dry-run", cwd=proj).returncode == 0
    assert not (proj / "connective.lock").exists()
    out = run("deps", "update", cwd=proj)
    assert out.returncode == 0, out.stderr
    lock = read_lock(proj / "connective.lock")
    entry = lock.entries["x"]
    assert (entry.tag, entry.provider, entry.commit) == ("v1.10.0", "fetch", commit)
    assert lock.owner == "connective.toml"
    assert "already the newest" in run("deps", "update", "x", cwd=proj).stdout


def test_update_refuses(tmp_path: Path) -> None:
    proj, _ = project(tmp_path, ">=9")
    assert run("deps", "update", cwd=proj).returncode != 0
    assert run("deps", "update", "nope", cwd=proj).returncode != 0
    assert not (proj / "connective.lock").exists()
