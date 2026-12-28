"""``python -m connective`` and the ``connective`` console script: see :mod:`connective.cli`."""

from __future__ import annotations

import sys

from connective.cli import main

if __name__ == "__main__":
    sys.exit(main())
