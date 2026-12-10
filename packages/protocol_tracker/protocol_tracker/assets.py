# SPDX-License-Identifier: MIT
"""Location of the offline web UI assets (index.html, zeal_*.js/css, fonts).

Installed wheels ship them as ``protocol_tracker/web`` (mapped from the repo's top-level
``web/`` at build time); a source checkout uses ``web/`` directly. The packaged copy is
checked first so an unrelated ``site-packages/web`` can never be picked up.
"""
from __future__ import annotations

from pathlib import Path

_PKG = Path(__file__).resolve().parent


def find_web_dir() -> Path:
    for candidate in (_PKG / "web", _PKG.parent / "web"):
        if (candidate / "index.html").is_file() and (candidate / "zeal_tracker.js").is_file():
            return candidate
    return _PKG.parent / "web"


WEB_DIR = find_web_dir()
