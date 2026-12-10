# SPDX-License-Identifier: MIT
"""Where things are: Zeal's own folders."""
import sys
from pathlib import Path

ZEAL = Path(__file__).resolve().parent.parent
PACKAGE = ZEAL / "zeal"
PACKAGES = ZEAL / "packages"
LIBRARY = PACKAGE / "library"
WWW = ZEAL / "www"
FIXTURES = ZEAL / "fixtures" / "sdtm"
BUILD = ZEAL / "build"
SCHEMA = ZEAL / "schema"
GOLDEN = ZEAL / "tests" / "golden"

SUITE_PACKAGES = (
    PACKAGES / "zeal_sdtm",
    PACKAGES / "diff_workbench",
    PACKAGES / "protocol_tracker",
)


def ensure_suite_paths() -> None:
    """Make the bundled Zeal companion packages importable from a checkout without pip install."""
    for root in SUITE_PACKAGES:
        s = str(root)
        if root.is_dir() and s not in sys.path:
            sys.path.append(s)
