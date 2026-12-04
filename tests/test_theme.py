# SPDX-License-Identifier: MIT
"""The palette: the brand hexes exactly, every text pairing at WCAG AA in
both modes, the generated CSS up to date."""
import json

from zeal import theme
from zeal.paths import ZEAL


def test_every_pairing_passes():
    checks = theme.check()
    assert len(checks) == 90  # 76, and 14 of round 7: alternate rows, the row under the pointer, table headers, buttons
    bad = [c for c in checks if not c["ok"]]
    assert bad == []


def test_brand_hexes_are_in_their_scales():
    p = theme.palette()
    for name, hexa in theme.SEEDS.items():
        assert hexa.upper() in p[name].values(), name
    assert p["mint"][300] == "#91E0B7" and p["teal"][600] == "#39909B"
    assert p["violet"][700] == "#84579B" and p["crimson"][700] == "#9B3A43"


def test_scales_run_light_to_dark():
    for name, sc in theme.palette().items():
        lum = [theme.luminance(sc[s]) for s in theme.STEPS]
        assert lum == sorted(lum, reverse=True), name


def test_flow_goes_from_teal_to_mint():
    f = theme.flow(8)
    hues = [theme.to_oklch(c)[2] for c in f]
    assert hues == sorted(hues, reverse=True)  # 225 (teal, blue side) down to 145 (mint, green side)
    assert abs(hues[0] - 225) < 3 and abs(hues[-1] - 145) < 3


def test_generated_files_are_current():
    assert (ZEAL / "www" / "zeal_tokens.css").read_text() == theme.css()
    data = json.loads((ZEAL / "www" / "zeal_tokens.json").read_text())
    assert data["tokens"] == theme.tokens()


def test_mint_is_never_light_mode_text():
    t = theme.tokens()["light"]
    assert t["accent"] == "#91E0B7"
    assert theme.contrast(t["accent"], t["panel"]) < 2  # why: the mint is a fill
    assert theme.contrast(t["on-accent"], t["accent"]) >= 7  # its text is dark ink


def test_every_colour_of_the_styles_is_zeals():
    """No colour of another look is left: every hex colour in the styles is one of Zeal's tokens
    (the editor and the highlighting use the tokens by name: no colour of their own)."""
    import json
    import re
    from zeal.paths import WWW
    tokens = set()

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str) and o.startswith("#"):
            tokens.add(o.upper())
    walk(json.loads((WWW / "zeal_tokens.json").read_text()))
    for f in WWW.glob("*.css"):
        if f.name == "zeal_tokens.css":
            continue
        stray = {h.upper() for h in re.findall(r"#[0-9a-fA-F]{6}\b", f.read_text())} - tokens
        assert stray == set(), (f.name, stray)
    for f in ("zeal_editor.css", "zeal_highlight.css", "zeal_base.css"):
        css = re.sub(r"/\*.*?\*/", "", (WWW / f).read_text(), flags=re.S)
        assert not re.search(r"#[0-9a-fA-F]{3,6}\b(?<!#fff)", css.replace("#fff", "")), f
        assert "Inter" not in css and "JetBrains" not in css, f
