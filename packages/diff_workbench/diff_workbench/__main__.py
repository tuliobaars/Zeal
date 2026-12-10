# SPDX-License-Identifier: MIT
"""Module entrypoint for `python3 -m diff_workbench`."""
from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
