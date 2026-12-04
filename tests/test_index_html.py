# SPDX-License-Identifier: MIT
"""index.html, at the root of the project: the whole app in one file (as Gen
4's index.html was), made by `python -m zeal offline`; build/index.html is
made by `python -m zeal build` (when its sources change)."""
from __future__ import annotations

import re

import pytest

from zeal import __version__, offline
from zeal.paths import BUILD, ZEAL

OLD_NAME = "teal" + "deck"  # Gen 4's name: none of it is left

ROOT_PAGE = ZEAL / "index.html"


def test_the_root_page_is_zeals_app():
    assert ROOT_PAGE.is_file(), "python -m zeal offline (in the project's folder) writes it"
    html = ROOT_PAGE.read_text(encoding="utf-8")
    assert html.startswith("<!DOCTYPE html>") and "<title>Zeal</title>" in html
    assert f'content="Zeal {__version__}: python -m zeal offline"' in html
    assert OLD_NAME not in html.lower()
    d = offline.read_data(ROOT_PAGE)
    a = offline.read_data(ROOT_PAGE, "assets")
    import json
    assert OLD_NAME not in json.dumps(a).lower() and OLD_NAME not in json.dumps(d["canvas"]["catalog"]).lower()
    assert len(d["sources"]) == 7  # the study's data and the six sample studies
    assert {s["key"] for s in d["sources"][1:]} == {"oncology", "cardiology", "neurology", "immunology", "infectious_disease", "metabolic"}
    assert len(d["canvas"]["templates"]) == 178
    assert len(d["board"]["runs"]) == 6 and len(d["learn"]["ards"]) >= 80
    assert 'data-zl-menu="modules"' in a["frame"] and 'id="za-m-learn-ard"' in a["frame"] and 'id="zl-board"' in a["frame"]
    assert len(re.findall(r'class="tab-pane', a["frame"])) == 45


@pytest.mark.skipif(not (BUILD / "index.html").is_file(), reason="python -m zeal build writes build/index.html")
def test_build_index_html_is_zeals_app_too():
    html = (BUILD / "index.html").read_text(encoding="utf-8")
    assert "<title>Zeal</title>" in html and OLD_NAME not in html.lower()
    assert (BUILD / "index.html.sources").is_file()
