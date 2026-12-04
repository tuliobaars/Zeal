# SPDX-License-Identifier: MIT
"""Zeal's options (the R app's options(), R/options.R): the data
source and its settings, the caches, the look, the data dialog.

    from zeal import options
    options.get()["data_source"]             # "bundled"
    options.set(data_source="synthetic", synthetic={"N": 50, "seed": 1})
    with options.local(use_cache=False): ...  # for a block of code (tests)

Environment variables ZEAL_<NAME> set the defaults (ZEAL_CACHE_DIR, ...).
"""
from __future__ import annotations

import contextlib
import copy
import os
import tempfile
from pathlib import Path

CANVAS_HEIGHT = 0.86
DIALOG_KINDS = ["study", "bundled", "synthetic", "folder", "upload"]


def _defaults() -> dict:
    env = os.environ.get
    return {
        "data_source": env("ZEAL_DATA_SOURCE", "bundled"),
        "sdtm_dir": env("ZEAL_SDTM_DIR") or None,  # the bundled study's SDTM (None: fixtures/sdtm)
        "synthetic": {},
        "parquet_dir": env("ZEAL_PARQUET_DIR", "cache"),
        "data_dir": env("ZEAL_DATA_DIR") or None,
        "study": env("ZEAL_STUDY") or None,
        "use_cache": True,
        "refresh_cache": False,
        "cache_global": False,
        "cache_dir": env("ZEAL_CACHE_DIR", str(Path.home() / ".cache" / "zeal")),
        "cache_disk": True,
        "app_cache": True,
        "color_mode": env("ZEAL_COLOR_MODE", "light"),
        "data_dialog": True,
        "upload_dir": env("ZEAL_UPLOAD_DIR", str(Path(tempfile.gettempdir()) / "zeal-uploads")),
        "canvas_height": None,
        "state_dir": env("ZEAL_STATE_DIR") or None,  # the team's database (zeal/accounts.py); None: instance/ in the project
    }


_OPTS = _defaults()


def get() -> dict:
    """The options now (a copy)."""
    return copy.deepcopy(_OPTS)


def set(**kw) -> dict:  # noqa: A001 - the options' own name
    """Change options; returns the old values of those changed."""
    unknown = [k for k in kw if k not in _OPTS]
    if unknown:
        raise KeyError(f"unknown option(s): {', '.join(unknown)} (have {', '.join(_OPTS)})")
    old = {k: copy.deepcopy(_OPTS[k]) for k in kw}
    _OPTS.update(copy.deepcopy(kw))
    return old


def reset() -> None:
    _OPTS.clear()
    _OPTS.update(_defaults())


@contextlib.contextmanager
def local(**kw):
    """Options for a block of code, restored after it."""
    before = get()
    set(**kw)
    try:
        yield get()
    finally:
        _OPTS.clear()
        _OPTS.update(before)


def canvas_height(x=None) -> float:
    """The canvas's height, a share of the window (0.3 to 1; option canvas_height)."""
    if x is None:
        x = _OPTS.get("canvas_height")
        if x is None:
            return CANVAS_HEIGHT
    ok = isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and 0.3 <= float(x) <= 1
    if not ok:
        raise ValueError(f"Option canvas_height must be one number between 0.3 and 1, not {x!r}.")
    return float(x)


def dialog_kinds(x=None) -> list[str]:
    """The ways to get data the dialog offers (option data_dialog): True (all),
    False (no dialog) or some of "study", "bundled", "synthetic", "folder", "upload"."""
    x = _OPTS["data_dialog"] if x is None else x
    if x is True:
        return list(DIALOG_KINDS)
    if x is False or x is None or (isinstance(x, (list, tuple)) and not x):
        return []
    xs = [x] if isinstance(x, str) else list(x)
    if all(k in DIALOG_KINDS for k in xs):
        return [k for k in DIALOG_KINDS if k in xs]
    raise ValueError("Option data_dialog must be True, False or some of: " + ", ".join(f'"{k}"' for k in DIALOG_KINDS))
