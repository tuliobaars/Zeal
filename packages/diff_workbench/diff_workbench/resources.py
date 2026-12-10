# SPDX-License-Identifier: MIT
"""Where the workbench finds its non-Python assets (web app, rule packs, fixtures).

In a source checkout the assets live next to the package (``web/``, ``fixtures/``). An
installed wheel ships the same folders inside the package as ``diff_workbench/_web`` and
``diff_workbench/_fixtures`` (see ``[tool.setuptools.package-dir]`` in ``pyproject.toml``).
Every module resolves asset paths through this module, so both layouts behave the same.
"""
from __future__ import annotations

import os
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
_CHECKOUT = PACKAGE_DIR.parent


def _is_checkout(root: Path) -> bool:
    return (root / "pyproject.toml").is_file() and (root / "web" / "diff_viewer.js").is_file()


#: True when running from a source checkout (tests, README commands), False for an installed wheel.
IS_CHECKOUT = _is_checkout(_CHECKOUT)

#: Project root of a checkout, or the package folder of an installed wheel.
PROJECT_ROOT = _CHECKOUT if IS_CHECKOUT else PACKAGE_DIR

#: Offline web app assets (index.html, diff_viewer.js, css, samples/).
WEB_DIR = Path(os.environ["ZDW_WEB_DIR"]) if os.environ.get("ZDW_WEB_DIR") else (
    _CHECKOUT / "web" if IS_CHECKOUT else PACKAGE_DIR / "_web")

#: Fixtures: synthetic rule packs, drift thresholds, bundled SDTM and demo studies.
FIXTURES_DIR = _CHECKOUT / "fixtures" if IS_CHECKOUT else PACKAGE_DIR / "_fixtures"

RULES_DIR = FIXTURES_DIR / "rules"
LUMEN_RULES_DIR = FIXTURES_DIR / "rules_lumen"
DRIFT_THRESHOLDS = FIXTURES_DIR / "drift" / "cut_thresholds.yaml"
SDTM_DIR = FIXTURES_DIR / "sdtm"
LUMEN_STUDIES_DIR = FIXTURES_DIR / "studies" / "lumen"

#: Folder served as the app root: the checkout root (root ``index.html`` + ``web/``) or the
#: packaged web folder (its ``index.html`` uses same-folder asset paths).
APP_DIR = _CHECKOUT if (IS_CHECKOUT and (_CHECKOUT / "index.html").is_file()) else WEB_DIR

#: Named rule packs usable as ``--rules NAME`` (and in the API / study manifests).
BUILTIN_RULE_PACKS: dict[str, Path] = {
    "synthetic": RULES_DIR,
    "zeal": RULES_DIR,
    "lumen": LUMEN_RULES_DIR,
}


def resolve_rule_path(value: str | Path) -> Path:
    """A rule pack path, or the folder of a built-in pack name (``synthetic``, ``lumen``)."""
    text = str(value)
    if text.lower() in BUILTIN_RULE_PACKS and not Path(text).exists():
        return BUILTIN_RULE_PACKS[text.lower()]
    return Path(text)


def asset(*parts: str) -> Path:
    """Path of a web asset, e.g. ``asset("diff_viewer.js")``."""
    return WEB_DIR.joinpath(*parts)


def root_index_html(web_index_text: str) -> str:
    """The project-root ``index.html``: ``web/index.html`` with ``web/``-prefixed asset paths."""
    import re

    text = re.sub(r'(\b(?:src|href)=")(?!https?:|/|#|data:|\.\./)', r"\1web/", web_index_text)
    return text.replace('window.__ZDW_ASSET_BASE__ = "";', 'window.__ZDW_ASSET_BASE__ = "web/";')
