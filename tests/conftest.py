"""Settings of the whole test run."""

from __future__ import annotations

import os

# Tests read the text of the output. Python 3.14 colors argparse help when FORCE_COLOR is set (as in CI); PYTHON_COLORS
# wins over it, and the subprocesses the tests start inherit it.
os.environ["PYTHON_COLORS"] = "0"
