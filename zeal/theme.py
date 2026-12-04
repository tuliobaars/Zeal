# SPDX-License-Identifier: MIT
"""Zeal's palette: the brand mint and its three complements, as full scales
and semantic tokens for light and dark mode, every text pairing checked
against WCAG.

Seeds (the brand, kept exactly in their scales):
    mint     #91E0B7   the brand; output, success, "done"
    teal     #39909B   data, sources, links
    violet   #84579B   settings, derived values, notices
    crimson  #9B3A43   errors and QC failures only

Scales are built in OKLCH (perceptually even lightness): same hue as the
seed, lightness from 0.975 (50) to 0.22 (950), chroma following the seed and
clamped to sRGB. Neutrals take the mint's hue at a whisper of chroma, so
greys read as Zeal's and not as a generic grey.

A pipeline reads left to right, from the SDTM sources to the dataset: its
regions take colours from teal to mint along the palette (``flow``), so the
closer a block is to the output, the closer its colour is to the mint.

``python -m zeal theme`` writes www/zeal_tokens.css and www/zeal_tokens.json;
tests/test_theme.py checks every pairing listed in ``PAIRS``.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

SEEDS = {"mint": "#91E0B7", "teal": "#39909B", "violet": "#84579B", "crimson": "#9B3A43"}
STEPS = [50, 100, 200, 300, 400, 500, 600, 700, 800, 900, 950]
L_TARGET = {50: 0.975, 100: 0.95, 200: 0.905, 300: 0.85, 400: 0.77, 500: 0.68, 600: 0.59, 700: 0.50, 800: 0.41, 900: 0.32, 950: 0.22}

# ---- colour maths (sRGB <-> OKLab / OKLCH) ---------------------------------------------------


def _hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def _rgb_hex(rgb):
    return "#" + "".join(f"{round(max(0, min(1, c)) * 255):02X}" for c in rgb)


def _lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def _gam(c):
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def to_oklch(h):
    r, g, b = (_lin(c) for c in _hex_rgb(h))
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    bb = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return L, math.hypot(a, bb), math.degrees(math.atan2(bb, a)) % 360


def _oklch_rgb(L, C, H):
    a, b = C * math.cos(math.radians(H)), C * math.sin(math.radians(H))
    l_ = (L + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (L - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (L - 0.0894841775 * a - 1.2914855480 * b) ** 3
    r = 4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_
    g = -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_
    bl = -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_
    return r, g, bl


def from_oklch(L, C, H):
    """OKLCH -> hex, reducing chroma until the colour is inside sRGB."""
    for _ in range(60):
        lin = _oklch_rgb(L, C, H)
        if all(-1e-4 <= c <= 1 + 1e-4 for c in lin):
            return _rgb_hex(tuple(_gam(max(0.0, min(1.0, c))) for c in lin))
        C *= 0.95
    return _rgb_hex(tuple(_gam(max(0.0, min(1.0, c))) for c in _oklch_rgb(L, 0, H)))


def luminance(h):
    r, g, b = (_lin(c) for c in _hex_rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def mix(a, b, p):
    """p of a over b (as CSS color-mix in srgb)."""
    ra, rb = _hex_rgb(a), _hex_rgb(b)
    return _rgb_hex(tuple(p * x + (1 - p) * y for x, y in zip(ra, rb)))


# ---- scales ------------------------------------------------------------------------------------


def scale(seed_hex: str) -> dict[int, str]:
    L0, C0, H0 = to_oklch(seed_hex)
    out = {}
    for s in STEPS:
        L = L_TARGET[s]
        # chroma: the seed's, easing off towards white and black
        k = 1 - abs(L - L0) / max(L0, 1 - L0) * 0.55
        out[s] = from_oklch(L, C0 * max(0.2, k), H0)
    # the seed itself replaces the step nearest in lightness
    near = min(STEPS, key=lambda s: abs(L_TARGET[s] - L0))
    out[near] = seed_hex.upper()
    return out


def neutral() -> dict[int, str]:
    _, _, H = to_oklch(SEEDS["mint"])
    return {s: from_oklch(L_TARGET[s] if s != 50 else 0.985, 0.012 if s < 800 else 0.016, H) for s in STEPS}


def palette() -> dict[str, dict[int, str]]:
    p = {name: scale(h) for name, h in SEEDS.items()}
    p["neutral"] = neutral()
    return p


def flow(n: int, mode: str = "light") -> list[str]:
    """n colours from the sources to the output: a teal leaning to blue (hue
    225) to a mint leaning to green (hue 145), lightness and chroma rising a
    little, in OKLCH; dark enough (light mode) or light enough (dark mode) to
    be text on their tint. The brand hues (teal 207, mint 161) sit inside the
    ramp; it is widened so that 8 neighbouring regions stay distinguishable."""
    L0, L1 = (0.44, 0.50) if mode == "light" else (0.78, 0.86)
    C0, C1 = 0.085, 0.115
    H0, H1 = 225.0, 145.0
    out = []
    for i in range(n):
        t = i / max(1, n - 1)
        out.append(from_oklch(L0 + (L1 - L0) * t, C0 + (C1 - C0) * t, H0 + (H1 - H0) * t))
    return out


# ---- semantic tokens -----------------------------------------------------------------------------


def tokens() -> dict[str, dict[str, str]]:
    P = palette()
    m, t, v, c, n = P["mint"], P["teal"], P["violet"], P["crimson"], P["neutral"]
    mh, th = to_oklch(SEEDS["mint"])[2], to_oklch(SEEDS["teal"])[2]
    light = {
        "bg": n[100], "panel": "#FFFFFF", "panel-2": n[50], "panel-3": n[100], "line": n[200], "line-2": n[300],
        "ink": n[950], "ink-2": n[800], "ink-3": n[700], "ink-4": n[500],
        "accent": m[300], "on-accent": m[950], "accent-ink": m[800], "accent-soft": m[100], "accent-line": m[400],
        "data": t[600], "data-ink": t[800], "data-soft": t[100],
        "derive": v[600], "derive-ink": v[700], "derive-soft": v[100],
        "danger": c[700], "danger-ink": c[700], "danger-soft": c[100],
        "notice": v[700], "notice-soft": v[100],
        "focus": t[600],
        # tables: alternate rows, the row under the pointer, the header; buttons: a tint, not white
        "zebra": from_oklch(0.975, 0.014, mh), "row-hover": from_oklch(0.95, 0.035, mh),
        "head": from_oklch(0.965, 0.022, th), "head-ink": t[900],
        "btn": from_oklch(0.977, 0.015, mh), "btn-line": from_oklch(0.86, 0.04, mh),
    }
    dark = {
        "bg": n[950], "panel": from_oklch(0.255, 0.014, to_oklch(SEEDS["mint"])[2]), "panel-2": n[900], "panel-3": n[900],
        "line": from_oklch(0.36, 0.016, to_oklch(SEEDS["mint"])[2]), "line-2": n[700],
        "ink": n[50], "ink-2": n[200], "ink-3": n[300], "ink-4": n[500],
        "accent": m[300], "on-accent": m[950], "accent-ink": m[300], "accent-soft": from_oklch(0.33, 0.05, to_oklch(SEEDS["mint"])[2]), "accent-line": m[500],
        "data": t[400], "data-ink": t[300], "data-soft": from_oklch(0.32, 0.04, to_oklch(SEEDS["teal"])[2]),
        "derive": v[400], "derive-ink": v[300], "derive-soft": from_oklch(0.32, 0.05, to_oklch(SEEDS["violet"])[2]),
        "danger": c[400], "danger-ink": c[300], "danger-soft": from_oklch(0.30, 0.06, to_oklch(SEEDS["crimson"])[2]),
        "notice": v[300], "notice-soft": from_oklch(0.32, 0.05, to_oklch(SEEDS["violet"])[2]),
        "focus": t[400],
        "zebra": from_oklch(0.285, 0.012, mh), "row-hover": from_oklch(0.33, 0.04, mh),
        "head": from_oklch(0.31, 0.03, th), "head-ink": t[200],
        "btn": from_oklch(0.30, 0.02, mh), "btn-line": from_oklch(0.42, 0.03, mh),
    }
    return {"light": light, "dark": dark}


# Zeal canvas categories, re-coloured with Zeal's hues (step in light / dark)
CATEGORIES = {
    "data": ("teal", 700, 300), "prep": ("mint", 800, 300), "layout": ("violet", 700, 300),
    "analyze": ("violet", 800, 200), "output": ("teal", 900, 200), "plot": ("crimson", 800, 300),
    "value": ("mint", 900, 200), "code": ("neutral", 700, 300), "adam": ("mint", 800, 300),
}

# (foreground, background, minimum ratio, what): text 4.5, UI and large text 3.0
PAIRS = [
    ("ink", "panel", 4.5, "body text"), ("ink-2", "panel", 4.5, "secondary text"), ("ink-3", "panel", 4.5, "muted text"),
    ("ink-3", "panel-2", 4.5, "muted text on panel-2"), ("ink", "bg", 4.5, "text on the page"),
    ("ink-4", "panel", 2.5, "decorative text and icons only"),
    ("on-accent", "accent", 4.5, "primary button text"), ("accent-ink", "panel", 4.5, "accent text / links"),
    ("accent-ink", "accent-soft", 4.5, "accent text on its tint"),
    ("data-ink", "panel", 4.5, "data (sources) text"), ("data-ink", "data-soft", 4.5, "data text on its tint"),
    ("derive-ink", "panel", 4.5, "derived-variable text"), ("derive-ink", "derive-soft", 4.5, "derived text on its tint"),
    ("danger-ink", "panel", 4.5, "error text"), ("danger-ink", "danger-soft", 4.5, "error text on its tint"),
    ("notice", "panel", 4.5, "notice text"), ("notice", "notice-soft", 4.5, "notice text on its tint"),
    ("focus", "panel", 3.0, "focus ring"), ("line-2", "panel", 1.3, "borders (visible)"),
    ("data", "panel", 3.0, "data icons / wires"), ("danger", "panel", 3.0, "error icons"),
    ("ink", "zebra", 4.5, "text on an alternate row"), ("ink-3", "zebra", 4.5, "muted text on an alternate row"),
    ("ink", "row-hover", 4.5, "text on the row under the pointer"), ("head-ink", "head", 4.5, "a table's header"),
    ("ink-2", "btn", 4.5, "a button's text"), ("btn-line", "panel", 1.3, "a button's border"),
    ("data-ink", "btn", 4.5, "a teal button's text on the tint"),
]


def check() -> list[dict]:
    """Every pairing in both modes, and every category / flow colour as text on
    its 14 % tint (how the canvas writes them)."""
    T = tokens()
    P = palette()
    out = []
    for mode, tk in T.items():
        for fg, bg, need, what in PAIRS:
            r = contrast(tk[fg], tk[bg])
            out.append({"mode": mode, "pair": f"{fg} on {bg}", "ratio": round(r, 2), "need": need, "ok": r >= need, "what": what})
        for cat, (hue, sl, sd) in CATEGORIES.items():
            col = P[hue][sl if mode == "light" else sd]
            tint = mix(col, tk["panel"], 0.14)
            r = contrast(col, tint)
            out.append({"mode": mode, "pair": f"category {cat} on its tint", "ratio": round(r, 2), "need": 4.5, "ok": r >= 4.5, "what": "block category"})
        for i, col in enumerate(flow(8, mode)):
            tint = mix(col, tk["panel"], 0.12)
            r = contrast(col, tint)
            out.append({"mode": mode, "pair": f"region {i + 1} on its tint", "ratio": round(r, 2), "need": 4.5, "ok": r >= 4.5, "what": "pipeline region"})
    return out


def css() -> str:
    P = palette()
    T = tokens()
    lines = ["/* SPDX-License-Identifier: MIT", " * Zeal tokens: generated by `python -m zeal theme` (zeal/theme.py). Do not edit by hand.",
             " * Brand: mint #91E0B7; complements teal #39909B, violet #84579B, crimson #9B3A43. */",
             "@font-face { font-family: 'Lexend'; font-style: normal; font-display: swap; font-weight: 100 900; src: url('fonts/lexend-latin-wght-normal.woff2') format('woff2-variations'); unicode-range: U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD; }",
             "@font-face { font-family: 'Lexend'; font-style: normal; font-display: swap; font-weight: 100 900; src: url('fonts/lexend-latin-ext-wght-normal.woff2') format('woff2-variations'); unicode-range: U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C0, U+2113, U+2C60-2C7F, U+A720-A7FF; }"]
    for w in (400, 500, 600):
        lines.append(f"@font-face {{ font-family: 'IBM Plex Mono'; font-style: normal; font-display: swap; font-weight: {w}; src: url('fonts/ibm-plex-mono-latin-{w}-normal.woff2') format('woff2'); }}")
    lines.append(":root {")
    lines.append("  --zl-font: 'Lexend', system-ui, -apple-system, 'Segoe UI', sans-serif;")
    lines.append("  --zl-mono: 'IBM Plex Mono', ui-monospace, SFMono-Regular, Menlo, monospace;")
    for name, sc in P.items():
        for s, h in sc.items():
            lines.append(f"  --zl-{name}-{s}: {h};")
    for k, h in T["light"].items():
        lines.append(f"  --zl-{k}: {h};")
    for i, h in enumerate(flow(8, "light")):
        lines.append(f"  --zl-flow-{i + 1}: {h};")
    for cat, (hue, sl, _) in CATEGORIES.items():
        lines.append(f"  --zl-cat-{cat}: {P[hue][sl]};")
    lines.append("}")
    lines.append('html[data-bs-theme="dark"], html[data-zl-theme="dark"] {')
    for k, h in T["dark"].items():
        lines.append(f"  --zl-{k}: {h};")
    for i, h in enumerate(flow(8, "dark")):
        lines.append(f"  --zl-flow-{i + 1}: {h};")
    for cat, (hue, _, sd) in CATEGORIES.items():
        lines.append(f"  --zl-cat-{cat}: {P[hue][sd]};")
    lines.append("}")
    return "\n".join(lines) + "\n"


def write(www: Path) -> dict:
    www = Path(www)
    (www / "zeal_tokens.css").write_text(css())
    data = {"seeds": SEEDS, "palette": {k: {str(s): h for s, h in v.items()} for k, v in palette().items()},
            "tokens": tokens(), "flow": {"light": flow(8, "light"), "dark": flow(8, "dark")},
            "categories": {k: list(v) for k, v in CATEGORIES.items()}, "checks": check()}
    (www / "zeal_tokens.json").write_text(json.dumps(data, indent=1) + "\n")
    return data
