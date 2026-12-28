"""
connective
~~~~~~~~
Helper for hybrid C++/Python projects: one version for the whole project, native
dependencies, and a generator for type-dispatching Python classes. The command line is
``connective -h``; this package is the Python API of the generator (``connective wrap``).

Quickstart::

    from pathlib import Path
    from connective import ConnectiveGenerator

    ConnectiveGenerator(Path("_mymodule.pyi")).run(output_path=Path("mymodule.py"))

The generator is imported on first use, so ``import connective`` stays cheap for the tools
that never need it (``connective version`` and the build-time providers).
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from connective.core import (
        NUMPY_TYPE_MAP,
        CodeGenerator,
        ConnectiveGenerator,
        CppVariant,
        StubParser,
        WrapperGroup,
    )

__all__ = [
    "CodeGenerator",
    "CppVariant",
    "NUMPY_TYPE_MAP",
    "ConnectiveGenerator",
    "StubParser",
    "WrapperGroup",
    "__version__",
]

_LAZY = frozenset(__all__) - {"__version__"}

try:
    # `_pkg_version`, not `version`: that name would hide the submodule connective.version
    from importlib.metadata import version as _pkg_version

    __version__: str = _pkg_version("connective")
except Exception:  # noqa: BLE001 -- running from a source tree that is not installed
    __version__ = "0.0.0"


def __getattr__(name: str) -> Any:
    if name in _LAZY:
        return getattr(importlib.import_module("connective.core"), name)
    raise AttributeError(f"module 'connective' has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted([*globals(), *_LAZY])
