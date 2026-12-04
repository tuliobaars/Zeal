# SPDX-License-Identifier: MIT
"""Where things are: Zeal's own folders."""
from pathlib import Path

ZEAL = Path(__file__).resolve().parent.parent
PACKAGE = ZEAL / "zeal"
LIBRARY = PACKAGE / "library"
WWW = ZEAL / "www"
FIXTURES = ZEAL / "fixtures" / "sdtm"
BUILD = ZEAL / "build"
SCHEMA = ZEAL / "schema"
GOLDEN = ZEAL / "tests" / "golden"
