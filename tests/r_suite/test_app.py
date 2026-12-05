# SPDX-License-Identifier: MIT
"""test-app.R: the app (zeal.app, zeal.host): built once for this file,
without launching a browser."""
import re
import warnings
from http.server import ThreadingHTTPServer

import pytest

from zeal import app, host, options, templates
from zeal.paths import WWW


@pytest.fixture(scope="module")
def parts(tmp_path_factory):
    with options.local(cache_dir=str(tmp_path_factory.mktemp("cache"))):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            a = app.build_app(cache_global=False)
            z = host.Zeal(app_=a)
    return {"app": a, "zeal": z, "data": a.data, "modules": a.modules, "filters": a.filters,
            "warnings": [str(w.message) for w in caught]}


def test_the_app_builds_without_warnings(parts):
    """R: test-app.R › the teal app builds without warnings"""
    assert parts["app"].data is not None and parts["app"].modules is not None
    assert callable(host.make_handler(parts["zeal"]))
    assert parts["warnings"] == []


def test_serve_returns_the_apps_server():
    """R: test-app.R › run_app() returns a Shiny app object"""
    httpd = host.serve("127.0.0.1", 0)
    try:
        assert isinstance(httpd, ThreadingHTTPServer)
        assert isinstance(httpd.zeal_host, host.Host)
    finally:
        httpd.server_close()


def test_the_pages_render(parts):
    """R: test-app.R › the UI renders (regression: an unlabeled module group broke ui_teal)"""
    z = parts["zeal"]
    for html in (host.board_page(z), host.canvas_page(z), host.catalog_page(z)):
        assert 'class="zl-header"' in html and 'id="zl-theme"' in html  # the header, its dark-mode switch
        assert "block by block" in html
        assert 'id="zl-data-btn"' in html and 'id="zl-study"' in html  # the data badge
        # none of the teal.gallery templates' branding
        assert not re.search("NEST @ Roche|NEST Team at Roche|brought to you by the NEST", html)
    assert 'class="bk-app"' in host.canvas_page(z)  # the canvas


def test_the_pages_ship_zeals_assets_and_make_no_third_party_requests(parts):
    """R: test-app.R › the UI ships the Gen 4 assets and makes no third-party requests"""
    html = host.canvas_page(parts["zeal"])
    refs = re.findall(r'(?:src|href)="([^"]+)"', html)
    assert refs and all(r.startswith("/") for r in refs), refs
    assert "/static/zeal/zeal_editor.js" in refs and "/static/zeal/zeal_mark.svg" in refs
    for f in WWW.glob("*.css"):
        css = f.read_text()
        assert not re.search(r"fonts\.googleapis\.com|fonts\.gstatic\.com|raw\.githubusercontent\.com|@import", css), f.name
    assert "url('fonts/lexend" in (WWW / "zeal_tokens.css").read_text()  # the fonts are served by the host


def test_option_color_mode_starts_the_pages_dark(parts):
    """R: test-app.R › option style = FALSE gives the plain teal header"""
    # Zeal has one look; what the R app's look options set, here: the colour mode
    with options.local(color_mode="dark"):
        html = host.board_page(parts["zeal"])
    assert '<html lang="en" data-zl-theme="dark"' in html
    assert 'data-zl-theme="light"' in host.board_page(parts["zeal"])
    with options.local(color_mode="sepia"):
        with pytest.raises(ValueError, match="color_mode"):
            host.board_page(parts["zeal"])


def test_every_module_group_has_a_label_and_all_module_labels_are_unique(parts):
    """R: test-app.R › every module group has a label and all module labels are unique"""
    m = parts["modules"]

    def groups(x):
        out = []
        for c in x.children:
            if isinstance(c, app.Group):
                out += [c] + groups(c)
        return out
    for g in groups(m):
        assert isinstance(g.label, str) and g.label
    labels = app.leaf_labels(m)
    assert len(labels) == len(set(labels))
    assert [c.label for c in m.children] == ["Pipeline board", "Free canvas", "TLG Catalog", "Safety Analysis", "Efficacy Analysis"]
    # the board, the canvas and the TLG Catalog are pages (not groups)
    assert not any(isinstance(c, app.Group) for c in m.children[:3])
    # the offline page has the same menu: the same groups and modules, in the same order
    assert app.module_tree_of(m) == app.module_tree()
    assert [m_.path for m_ in app.leaves(m)] == app.module_paths()


def test_every_module_only_refers_to_datasets_that_exist(parts):
    """R: test-app.R › every module only refers to datasets that exist"""
    used = {d for m in app.leaves(parts["modules"]) for d in m.datanames}
    assert used - ({"all"} | set(parts["data"].names())) == set()


def test_module_specific_filters_mapping_refers_to_real_modules_and_filter_ids(parts):
    """R: test-app.R › module-specific filters: mapping refers to real modules and filter ids"""
    f, m = parts["filters"], parts["modules"]
    ids, labels = f.ids(), app.leaf_labels(m)
    assert all(i in ids for v in f.mapping.values() for i in v)
    assert set(f.mapping) <= set(labels) | {"global_filters"}
    assert set(f.mapping["global_filters"]) == {"ADSL SEX", "ADSL AGE"}
    safety = app.leaf_labels(app.child_group(m, "Safety Analysis"))
    for l in safety:
        assert "ADSL SAFFL" in f.mapping[l], l
    efficacy = app.leaf_labels(app.child_group(m, "Efficacy Analysis"))
    assert len(efficacy) == 9
    for l in efficacy:
        assert "ADSL ITTFL" in f.mapping[l], l
    # everything else (the board, the canvas, the TLG Catalog) starts from all subjects
    for l in set(labels) - set(safety):
        assert "ADSL SAFFL" not in f.mapping.get(l, []), l
    for l in set(labels) - set(efficacy):
        assert "ADSL ITTFL" not in f.mapping.get(l, []), l


def test_the_classic_modules_the_new_way(parts):
    """R: test-app.R › the classic modules, the new way: safety modules with their bridge, the efficacy modules back"""
    mp = app.classic_tlg()
    ids = {t["id"] for t in templates.canvas_catalog()}
    assert set(mp.values()) <= ids
    assert set(mp) <= set(app.leaf_labels(parts["modules"]))
    page = host.catalog_page(parts["zeal"])
    # every classic analysis: its TLG Catalog output, opened on the canvas as blocks
    for group in ("Safety Analysis", "Efficacy Analysis"):
        for m in app.leaves(app.child_group(parts["modules"], group)):
            assert m.tlg == mp[m.label] and m.kind == "tlg"
            assert f'data-tlg="{m.tlg}"' in page, m.label
            assert f'href="/canvas?template={m.tlg}"' in page, m.label


def test_the_file_viewer_points_at_files_that_exist(parts):
    """R: test-app.R › the File viewer points at files that exist

    Gen 4's File viewer listed folders of the server (teal's file viewer module). Zeal's is a page of the
    app: the study's datasets, each one as the file it would download (drawn in the browser from the app's
    data). It must be in the Modules menu, have its page, and every dataset it lists must be in the data."""
    from zeal import appframe, shell
    pages = {m["slug"]: m for m in shell.module_pages()}
    assert "file-viewer" in pages and pages["file-viewer"]["label"] == "File viewer"
    assert 'data-route="m/file-viewer"' in appframe.panes("host")
    src = parts["zeal"].app_data()["sources"][0]  # the study's data, as the page receives them
    names = {k for k, v in src.items() if isinstance(v, dict) and "n" in v}
    assert {"ADSL", "ADAE", "ADTTE", "ADLB"} <= names and all(src[k]["n"] > 0 for k in names)


def test_plots_get_the_apps_default_theme_where_none_is_set(parts):
    """R: test-app.R › exploratory plot modules get the app's default ggplot2 theme where supported"""
    from zeal.tlg import run as tlgrun
    _, p = tlgrun.run_code("library(ggplot2)\nresult <- ggplot(ADSL, aes(x = AGE, y = BMRKR1)) + geom_point()", parts["data"].datasets)
    svg = tlgrun.to_html(p)
    assert "#d9e2dd" in svg.lower()  # Zeal's grid (minimal theme, Zeal's neutrals)
    _, p2 = tlgrun.run_code("library(ggplot2)\nresult <- ggplot(ADSL, aes(x = AGE, y = BMRKR1)) + geom_point() + theme_bw()", parts["data"].datasets)
    assert tlgrun.to_html(p2) != svg  # a theme the code sets wins
