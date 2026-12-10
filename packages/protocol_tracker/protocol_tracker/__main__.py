# SPDX-License-Identifier: MIT
"""Module entry point: ``python3 -m protocol_tracker``."""
from __future__ import annotations

import sys

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
