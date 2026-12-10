# SPDX-License-Identifier: MIT
"""Module entry point: ``python3 -m zeal_sdtm ...``."""
from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
