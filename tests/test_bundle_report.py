"""tests/test_bundle_report.py: `connective bundle` reading connective_runtime/bundle.json (hand-written reports: no CMake)."""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import pytest

from connective.bundle import find_reports, format_report, package_directory
from connective.cli import main as cli_main
from connective.errors import ConnectiveError

REPORT = {
    "schema": 1,
    "package": "novasvg",
    "version": "0.11.6",
    "connective": "0.7.0",
    "dependencies": {
        "libstb": {
            "version": "0.11.2",
            "provider": "pip",
            "runtime": False,
            "installed": {
                "runtime": {"destination": "novasvg/sdk/lib", "targets": ["libstb::libstb"], "files": ["stb.dll"]},
                "license": {"destination": "novasvg/licenses", "files": ["LICENSE"]},
            },
        },
        "zlib": {"version": "1.3.1", "provider": "fetch", "runtime": True, "installed": {}},
    },
}


def write_report(root: Path, package: str = "novasvg", report: dict | None = None) -> Path:
    path = root / package / "connective_runtime" / "bundle.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(report or REPORT))
    return path


def test_text_names_every_dependency_and_what_of_it_is_inside() -> None:
    (report,) = [find_reports_from(REPORT)]
    text = format_report(report)
    assert text.splitlines()[0] == "novasvg 0.11.6, built with connective 0.7.0"
    assert "libstb 0.11.2 (pip)" in text
    assert "runtime  novasvg/sdk/lib  [stb.dll]" in text
    assert "license  novasvg/licenses  [LICENSE]" in text
    assert "zlib 1.3.1 (fetch): runtime requirement, not bundled" in text


def find_reports_from(data: dict):  # type: ignore[no-untyped-def]
    from connective.bundle import parse_report

    return parse_report(json.dumps(data), "x")


def test_directory_is_searched_for_every_report(tmp_path: Path) -> None:
    write_report(tmp_path, "novasvg")
    write_report(tmp_path, "other", {**REPORT, "package": "other"})
    assert [r.package for r in find_reports(tmp_path)] == ["novasvg", "other"]


def test_the_report_file_itself(tmp_path: Path) -> None:
    path = write_report(tmp_path)
    (report,) = find_reports(path)
    assert report.dependencies["libstb"]["version"] == "0.11.2"


def test_wheel(tmp_path: Path) -> None:
    wheel = tmp_path / "novasvg-0.11.6-py3-none-any.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("novasvg/connective_runtime/bundle.json", json.dumps(REPORT))
        archive.writestr("novasvg/__init__.py", "")
    (report,) = find_reports(wheel)
    assert report.location == "novasvg-0.11.6-py3-none-any.whl:novasvg/connective_runtime/bundle.json"


def test_nothing_found_is_an_error_that_says_how_it_is_made(tmp_path: Path) -> None:
    with pytest.raises(ConnectiveError, match="connective_package"):
        find_reports(tmp_path)
    with pytest.raises(ConnectiveError, match="no such file"):
        find_reports(tmp_path / "missing")


def test_a_report_of_another_schema_is_refused(tmp_path: Path) -> None:
    path = write_report(tmp_path, report={**REPORT, "schema": 2})
    with pytest.raises(ConnectiveError, match="schema 1"):
        find_reports(path)


def test_invalid_json_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "bundle.json"
    path.write_text("{")
    with pytest.raises(ConnectiveError, match="not valid JSON"):
        find_reports(path)


def test_package_is_found_without_importing_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    package = tmp_path / "bundled_pkg"
    package.mkdir()
    (package / "__init__.py").write_text("raise RuntimeError('imported')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    assert package_directory("bundled_pkg") == package
    with pytest.raises(ConnectiveError, match="not installed"):
        package_directory("no_such_package_for_connective")


def test_cli_path_and_package_are_exclusive(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli_main(["bundle"]) == 2
    assert cli_main(["bundle", "x", "--package", "y"]) == 2
    assert "not both and not neither" in capsys.readouterr().err


def test_cli_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    write_report(tmp_path)
    (tmp_path / "novasvg" / "__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(tmp_path))
    sys.modules.pop("novasvg", None)
    assert cli_main(["bundle", "--package", "novasvg"]) == 0
    assert "libstb 0.11.2 (pip)" in capsys.readouterr().out
