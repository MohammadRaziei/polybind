"""A hatch version source: ``[tool.hatch.version] source = "connective"`` reads the version from the project's header (or from a ``__version__`` in a Python module).

Imported only by hatch (entry point group ``hatch``), so connective itself does not depend on hatchling.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from hatchling.plugin import hookimpl
from hatchling.version.source.plugin.interface import VersionSourceInterface

from connective.version import Version, VersionError, project_source


class ConnectiveVersionSource(VersionSourceInterface):
    PLUGIN_NAME = "connective"

    def get_version_data(self) -> dict[str, Any]:
        try:
            return {"version": str(project_source(Path(self.root)).read())}
        except VersionError as exc:
            raise ValueError(f"connective: {exc}") from exc

    def set_version(self, version: str, version_data: dict[str, Any]) -> None:  # `hatch version 1.2.3`
        try:
            project_source(Path(self.root)).write(Version.parse(version))
        except VersionError as exc:
            raise ValueError(f"connective: {exc}") from exc


@hookimpl
def hatch_register_version_source() -> type[VersionSourceInterface]:
    return ConnectiveVersionSource
