# SPDX-License-Identifier: MIT
"""test-look.R: the look of the pages (Zeal's: zeal_tokens.css from
zeal.theme, the shell, the editor, the board, the catalog), its options,
its assets, its licence. Where the R app restyled teal / bslib, the test
checks what Zeal has in their place (said in each docstring)."""
import json
import re

import pytest

from zeal import app, host, options, templates, theme
from zeal.paths import WWW, ZEAL

CSS = {f.name: f.read_text() for f in WWW.glob("*.css")}
JS = {f.name: f.read_text() for f in WWW.glob("*.js")}
ALL_CSS = "\n".join(CSS.values())


@pytest.fixture(scope="module")
def z():
    return host.Zeal()


def test_all_static_assets_are_installed():
    """R: test-look.R › all static assets are installed"""
    for f in ("zeal_tokens.css", "zeal_base.css", "zeal_shell.css", "zeal_shell.js", "zeal_editor.js", "zeal_editor.css",
              "zeal_highlight.js", "zeal_highlight.css", "zeal_engine.js", "zeal_standin.js", "zeal_tutorial.js", "zeal_board.js",
              "zeal_board.css", "zeal_canvas.css", "zeal_catalog.js", "zeal_shiny.js", "zeal_icons.json", "zeal_logo.svg", "zeal_mark.svg"):
        assert (WWW / f).is_file() and (WWW / f).stat().st_size > 0, f


def test_fonts_are_real_woff2_files_and_nothing_loads_from_other_servers():
    """R: test-look.R › fonts are real WOFF2 files and nothing loads from other servers"""
    fonts = list((WWW / "fonts").glob("*.woff2"))
    assert len(fonts) == 5 and all(f.read_bytes()[:4] == b"wOF2" for f in fonts)
    assert "Lexend" in (WWW / "fonts" / "OFL.txt").read_text() and "IBM" in (WWW / "fonts" / "OFL.txt").read_text()
    for name, txt in list(CSS.items()) + list(JS.items()):
        assert not re.search(r"https?://(?!www\.w3\.org/2000/svg)", txt), name


def test_light_and_dark_palettes_define_the_tokens():
    """R: test-look.R › light and dark palettes define the instrument tokens and Bootstrap's colours"""
    t = theme.tokens()
    assert set(t["light"]) == set(t["dark"]) and len(t["light"]) > 20
    css = CSS["zeal_tokens.css"]
    assert "html[data-bs-theme=\"dark\"], html[data-zl-theme=\"dark\"]" in css
    for k in ("--zl-accent", "--zl-bg", "--zl-ink", "--zl-danger", "--zl-cat-adam"):
        assert css.count(k + ":") >= 2, k  # in light and in dark
    for name, hexv in theme.SEEDS.items():
        assert hexv.upper() in css.upper(), name  # the brand and its complements, exactly
    assert all(c["ok"] for c in theme.check())  # every text pairing passes WCAG


def test_the_interactive_layer_is_styled_drawing_stays_cheap():
    """R: test-look.R › the interactive layer and the TLG pages are styled; drawing stays cheap"""
    for x in (".zl-dialog", ".zl-tabs", ".zl-study-card", ".zl-catalog", ".zl-topic", ".zl-chip-ard"):
        assert x in CSS["zeal_shell.css"], x
    assert "prefers-reduced-motion" in CSS["zeal_base.css"] and "html.tn-still" in CSS["zeal_base.css"]
    assert "backdrop-filter" not in ALL_CSS and "filter: blur" not in ALL_CSS  # no blur: cheap to draw


def test_the_scripts_are_self_contained_and_wire_every_feature():
    """R: test-look.R › the script is self-contained and wires every feature"""
    shell = JS["zeal_shell.js"]
    for x in ("dataDialog", "switchData", "paintIcons", "theme(", "zeal:data", "zeal:theme", '"/api/data/source"'):
        assert x in shell, x
    for name, txt in JS.items():
        assert not re.search(r"\beval\(|new Function\(", txt), name


def test_the_results_tools_are_in_the_results_pane():
    """R: test-look.R › teal's report, code, snapshot and filter buttons go inside the module's box"""
    # Zeal: the result's tools (export every format, export all) sit in the result pane of the canvas and the board
    assert "bk-result-tools" in JS["zeal_shiny.js"] and "/api/export" in JS["zeal_shiny.js"]
    assert "zb-export" in JS["zeal_board.js"] and "Export all" in JS["zeal_board.js"]


def test_the_favicon_is_zeals_mark_served_by_the_host(z):
    """R: test-look.R › favicon is an inlined PNG (no request to an external server)"""
    page = host.board_page(z)
    assert '<link rel="icon" type="image/svg+xml" href="/static/zeal/zeal_mark.svg">' in page
    assert (WWW / "zeal_mark.svg").read_text().lstrip().startswith("<svg")


def test_look_and_feel_options_are_validated(z):
    """R: test-look.R › look-and-feel options are validated"""
    with options.local(color_mode="neon"):
        with pytest.raises(ValueError, match="color_mode"):
            host.color_mode()
    with pytest.raises(ValueError, match="canvas_height"):
        options.canvas_height(5)
    with pytest.raises(KeyError, match="unknown option"):
        options.set(colour_mode="dark")


def test_the_head_script_carries_the_colour_mode_and_applies_dark_mode_early(z):
    """R: test-look.R › the head script carries the colour mode and applies dark mode early"""
    page = host.board_page(z)
    head = page.split("</head>")[0]
    assert 'localStorage.getItem("zeal:theme")' in head and 'setAttribute("data-zl-theme", t)' in head
    assert head.index("zeal:theme") < head.index("zeal_tokens.css")  # before the styles: no flash


def test_header_brand_views_status_switches(z):
    """R: test-look.R › header: brand, breadcrumb, command button, status, switches and the asset dependency"""
    page = host.canvas_page(z, tutorial=False)
    for x in ('class="zl-brand"', 'class="zl-logo"', 'data-nav="board"', 'data-nav="canvas"', 'data-nav="catalog"', 'id="zl-study"',
              'id="zl-data-btn"', 'id="zl-theme"', "/static/zeal/zeal_shell.js", "/static/zeal/zeal_tokens.css"):
        assert x in page, x


def test_the_module_index_lists_every_module_with_its_path_and_kind_and_every_tlg_output(z):
    """R: test-look.R › the module index lists every module with its path and kind, and every TLG output"""
    mods = app.leaves(z.app.modules)
    assert [m.path for m in mods] == app.module_paths()
    assert {m.kind for m in mods} == {"board", "canvas", "catalog", "tlg"}
    page = host.catalog_page(z)
    for t in templates.canvas_catalog():
        assert f'data-tlg="{t["id"]}"' in page, t["id"]


def test_module_kinds_follow_the_label():
    """R: test-look.R › module kinds follow the label"""
    kinds = {m.label: m.kind for m in app.leaves(app.modules())}
    assert kinds["Pipeline board"] == "board" and kinds["Free canvas"] == "canvas" and kinds["TLG Catalog"] == "catalog"
    assert all(k == "tlg" for l, k in kinds.items() if l in app.classic_tlg())


def test_why_ard_the_code_pane_says_what_each_version_is():
    """R: test-look.R › Why ARD: the story, for the stubborn (R/story.R, pages.js)"""
    # Zeal: the Code pane says why (each card's "what"), and the catalog's chips say how far each output is
    js = JS["zeal_editor.js"]
    assert "every statistic" in js and "CARDS_NATIVE" in js
    from zeal import ard
    assert "Analysis Results Dataset" in ard.chip({"status": "native"}) and "its ARD is complete" in ard.chip({"status": "full"})


def test_the_menu_of_the_app_as_labels_and_the_board_drawn_in_the_browser(z):
    """R: test-look.R › the menu of the app as labels, and the Visualizations module (drawn in the browser)"""
    assert [x if isinstance(x, str) else x["label"] for x in app.module_tree()] == \
        ["Pipeline board", "Free canvas", "TLG Catalog", "Safety Analysis", "Efficacy Analysis"]
    page = host.board_page(z)
    assert 'id="zl-board"' in page and "/static/zeal/zeal_board.js" in page  # drawn in the browser from the run's status


def test_a_page_loads_only_what_it_uses(z):
    """R: test-look.R › the plain header (style = FALSE) has no Gen 4 assets"""
    board = host.board_page(z)
    assert "zeal_editor.js" not in board and "zeal_editor.css" not in board
    catalog = host.catalog_page(z)
    assert "zeal_editor.js" not in catalog and "zeal_board.js" not in catalog


def test_credits_the_fonts_the_tlg_catalog_and_the_templates():
    """R: test-look.R › the footer credits teal, the TLG Catalog and the templates"""
    cr = (ZEAL / "COPYRIGHTS").read_text()
    assert "Lexend" in cr and "IBM Plex Mono" in cr and "SIL Open Font License" in cr
    from zeal.tlg import library
    assert all(t["url"].startswith("https://") for t in library.templates())  # each template links to its source


def test_the_data_status_describes_every_source(tmp_path):
    """R: test-look.R › the data status describes every source"""
    assert app.data_label({"source": "bundled"}, 400) == "Zeal study (bundled) \u00b7 400 subjects"
    assert app.data_label({"source": "synthetic", "synthetic": {"seed": 7}}) == "Synthetic data, seed 7"
    assert app.data_label({"source": "parquet", "parquet_dir": "/x/adam"}) == "Parquet: adam"
    assert app.data_label({"source": "files", "data_dir": str(tmp_path)}) == f"Files: {tmp_path.name}"
    assert app.data_label({"source": "bundled", "study": {"id": "cardiology"}}, 373) == "CARDIA-HF (LUM-CV-302) \u00b7 373 subjects"
    assert app.data_label({"source": "bundled"}, 1234).endswith("1,234 subjects")


def test_plot_themes_render():
    """R: test-look.R › plot theme arguments are valid ggplot2 theme settings and render"""
    from zeal.tlg import run as tlgrun
    d = {"ADSL": __import__("zeal.tlg.data", fromlist=["study"]).study()["ADSL"]}
    for th in ("", " + theme_minimal()", " + theme_bw()", ' + theme(legend.position = "bottom")'):
        _, p = tlgrun.run_code(f"result <- ggplot(ADSL, aes(x = AGE, y = BMRKR1)) + geom_point(){th}", d)
        assert "<svg" in tlgrun.to_html(p), th


def test_plot_labels_are_drawn():
    """R: test-look.R › teal.ggplot2_args: caption always, refinements only with the Gen 4 style"""
    from zeal.tlg import run as tlgrun
    d = {"ADSL": __import__("zeal.tlg.data", fromlist=["study"]).study()["ADSL"]}
    _, p = tlgrun.run_code('result <- ggplot(ADSL, aes(x = AGE, y = BMRKR1)) + geom_point() + labs(title = "Age and biomarker")', d)
    assert "Age and biomarker" in tlgrun.to_html(p)


def test_options_defaults_come_from_the_environment_never_override_the_users(monkeypatch):
    """R: test-look.R › app options: set when unset or ours, never override the user's"""
    monkeypatch.setenv("ZEAL_COLOR_MODE", "dark")
    assert options._defaults()["color_mode"] == "dark"  # a default, from the environment
    with options.local(color_mode="light"):
        assert options.get()["color_mode"] == "light"  # the user's choice wins
    old = options.set(canvas_height=0.7)
    assert old == {"canvas_height": options.get()["canvas_height"]} or old["canvas_height"] is None
    options.set(**old)


def test_block_arguments_are_only_those_the_function_has():
    """R: test-look.R › module theme arguments are only added where the module supports them"""
    # Zeal: a block's settings are only the arguments its function takes (the ADaM blocks, in Python)
    from zeal import graph, registry
    blocks = graph.zeal_blocks()
    for b in registry.registry_client(None)["blocks"]:
        if b["fn"] in blocks:
            assert {a["name"] for a in b.get("args") or []} <= set(blocks[b["fn"]].params), b["fn"]


def test_an_unset_option_falls_back_to_its_default_silently():
    """R: test-look.R › a deprecated theme argument falls back to the module default, silently"""
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with options.local(canvas_height=None):
            assert options.canvas_height() == options.CANVAS_HEIGHT


def test_icons_16_px_line_icons_drawn_in_the_text_colour():
    """R: test-look.R › icons: 16 px line icons drawn in the text colour"""
    ic = json.loads((WWW / "zeal_icons.json").read_text())
    assert ic["viewBox"] == "0 0 16 16" and len(ic["icons"]) > 40
    shell = JS["zeal_shell.js"]
    assert 'viewBox="0 0 16 16"' in shell and 'stroke="currentColor"' in shell and 'aria-hidden="true"' in shell


def test_the_toolbars_tools_are_icons_with_names():
    """R: test-look.R › the module's title row joins teal's Module / Report bar (the menus never go into a module); the tools are icons"""
    js = JS["zeal_editor.js"]
    assert re.search(r'btn\("expand", "Full screen', js)  # a tool: an icon and its name (title, aria-label)
    assert "aria-label" in js and "bk-tbtn" in js


def test_the_package_mit_license_no_r_no_junk():
    """R: test-look.R › the kit: junk out, the MIT license, teal modules, the look, the web pages; a dry run writes nothing"""
    lic = (ZEAL / "LICENSE").read_text()
    assert lic.startswith("MIT License") and "Zeal authors" in lic
    assert 'license = {text = "MIT"}' in (ZEAL / "pyproject.toml").read_text()
    assert json.loads((ZEAL / "package.json").read_text())["license"] == "MIT"
    ign = (ZEAL / ".gitignore").read_text()
    for x in ("build/", "node_modules/", "__pycache__/", "test-results/"):
        assert x in ign, x
    # no R left: not a file of R code in the project (exempt zeal_sdtm's static R codegen template library alongside zeal_lib.sas)
    r_files = [
        p for p in ZEAL.rglob("*")
        if p.suffix in (".R", ".r", ".Rmd", ".Rproj")
        and "node_modules" not in p.parts
        and ".venv" not in p.parts
        and not p.as_posix().endswith("zeal_sdtm/codegen/zeal_lib.R")
    ]
    assert r_files == []
