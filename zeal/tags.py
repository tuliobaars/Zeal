# SPDX-License-Identifier: MIT
"""HTML as Python calls (what htmltools::tags was to the R app): the app
frame and its pages (zeal.frame, zeal.pages) are written with these.

    t.div({"class": "x"}, "text", t.b(None, "bold"))  ->  <div class="x">text<b>bold</b></div>
    Raw("<svg ...>")                                   ->  kept as it is

Attributes: None and False leave the attribute out, True writes it alone
(``hidden``); children: strings are escaped, Raw is not, lists are flattened,
None is skipped.
"""
from __future__ import annotations

import html as _html

VOID = {"br", "hr", "img", "input", "meta", "link", "source", "wbr", "col"}


class Raw(str):
    """HTML kept as it is."""


def esc(x) -> str:
    return _html.escape(str(x), quote=True)


def _kids(children) -> str:
    out = []
    for c in children:
        if c is None or c is False:
            continue
        if isinstance(c, (list, tuple)):
            out.append(_kids(c))
        elif isinstance(c, Raw):
            out.append(str(c))
        else:
            out.append(esc(c))
    return "".join(out)


def tag(name: str, attrs: dict | None = None, *children) -> Raw:
    parts = [name]
    for k, v in (attrs or {}).items():
        if v is None or v is False:
            continue
        k = k.rstrip("_").replace("__", "-")
        parts.append(k if v is True else f'{k}="{esc(v)}"')
    head = "<" + " ".join(parts) + ">"
    if name in VOID:
        return Raw(head)
    return Raw(head + _kids(children) + f"</{name}>")


class _Tags:
    def __getattr__(self, name):
        def f(attrs=None, *children):
            return tag(name, attrs, *children)
        f.__name__ = name
        return f


t = _Tags()


def join(*parts) -> Raw:
    return Raw(_kids(parts))


def svg_icon(paths: str, size: int = 16, cls: str = "tn-icon", width: float = 1.4) -> Raw:
    """A line icon (16 px grid, stroked with the text colour)."""
    return Raw(f'<svg class="{cls}" viewBox="0 0 16 16" width="{size}" height="{size}" fill="none" stroke="currentColor" '
               f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">{paths}</svg>')


ICONS = {
    "Table": '<rect x="2" y="3" width="12" height="10" rx="2"/><path d="M2 6.5h12M6.5 6.5V13"/>',
    "Listing": '<path d="M6 4.5h8M6 8h8M6 11.5h8"/><circle cx="2.8" cy="4.5" r=".6"/><circle cx="2.8" cy="8" r=".6"/><circle cx="2.8" cy="11.5" r=".6"/>',
    "Graph": '<path d="M2.5 13.5h11"/><path d="M4.5 11V8M8 11V4.5M11.5 11V6.5"/>',
    "Dataset": '<ellipse cx="8" cy="4" rx="5" ry="2"/><path d="M3 4v8c0 1.1 2.2 2 5 2s5-.9 5-2V4M3 8c0 1.1 2.2 2 5 2s5-.9 5-2"/>',
    "code": '<path d="M5.5 4.5 2 8l3.5 3.5M10.5 4.5 14 8l-3.5 3.5"/>',
    "external": '<path d="M6 3.5H3.5v9h9V10"/><path d="M9 2.5h4.5V7M13.5 2.5 7.5 8.5"/>',
    "search": '<circle cx="7" cy="7" r="4.5"/><path d="m10.5 10.5 3 3"/>',
    "warning": '<path d="M8 2.5 14 13H2L8 2.5Z"/><path d="M8 6.5v3"/><circle cx="8" cy="11.2" r=".5"/>',
    "data": '<ellipse cx="8" cy="4" rx="5" ry="2"/><path d="M3 4v8c0 1.1 2.2 2 5 2s5-.9 5-2V4M3 8c0 1.1 2.2 2 5 2s5-.9 5-2"/>',
    "density": '<path d="M2.5 4h11M2.5 8h11M2.5 12h11"/><path d="M5 2.5v3M11 6.5v3M7 10.5v3"/>',
    "blocks": '<rect x="2.5" y="2.5" width="11" height="3.5" rx="1"/><rect x="2.5" y="7" width="11" height="3" rx="1"/><rect x="2.5" y="11" width="7" height="2.5" rx="1"/>',
    "ard": '<rect x="2" y="2.5" width="12" height="11" rx="1.5"/><path d="M2 6h12M2 9.5h12M6 6v7.5"/><path d="M9 11.5h3" stroke-width="1.8"/>',
    "sitemap": '<rect x="6" y="1.5" width="4" height="3.5" rx=".8"/><rect x="1.5" y="11" width="4" height="3.5" rx=".8"/><rect x="6" y="11" width="4" height="3.5" rx=".8"/><rect x="10.5" y="11" width="4" height="3.5" rx=".8"/><path d="M8 5v3M3.5 11V8h9v3M8 8v3"/>',
    "report": '<path d="M4 1.5h5.5L12.5 4.5V14a.5.5 0 0 1-.5.5H4a.5.5 0 0 1-.5-.5V2a.5.5 0 0 1 .5-.5z"/><path d="M6 8h4.5M6 10.5h4.5M6 5.5h2"/>',
    "camera": '<path d="M2 5.5a1 1 0 0 1 1-1h2l1-1.5h4l1 1.5h2a1 1 0 0 1 1 1V12a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1z"/><circle cx="8" cy="8.5" r="2.3"/>',
    "funnel": '<path d="M2.5 3h11L9.5 8v4.5l-3 1.5V8z"/>',
    "board": '<rect x="1.5" y="2.5" width="3.5" height="11" rx="1"/><rect x="6.25" y="2.5" width="3.5" height="11" rx="1"/><rect x="11" y="2.5" width="3.5" height="11" rx="1"/>',
    "canvas": '<circle cx="4" cy="4" r="1.8"/><circle cx="12" cy="12" r="1.8"/><path d="M5.5 5.5 10.5 10.5"/><rect x="10" y="2.5" width="4" height="3" rx=".8"/><rect x="2" y="10.5" width="4" height="3" rx=".8"/>',
    "learn": '<path d="M1.5 6 8 3l6.5 3L8 9z"/><path d="M4 7.3v3.2c0 .9 1.8 2 4 2s4-1.1 4-2V7.3M14.5 6v4"/>',
    "modules": '<rect x="2" y="2" width="5" height="5" rx="1.2"/><rect x="9" y="2" width="5" height="5" rx="1.2"/><rect x="2" y="9" width="5" height="5" rx="1.2"/><rect x="9" y="9" width="5" height="5" rx="1.2"/>',
    "sun": '<circle cx="8" cy="8" r="3"/><path d="M8 1.5v1.5M8 13v1.5M1.5 8H3M13 8h1.5M3.4 3.4l1.1 1.1M11.5 11.5l1.1 1.1M3.4 12.6l1.1-1.1M11.5 4.5l1.1-1.1"/>',
    "moon": '<path d="M13.5 9.5A5.5 5.5 0 1 1 6.5 2.5a4.5 4.5 0 0 0 7 7z"/>',
    "chevron": '<path d="m6 4 4 4-4 4"/>',
    "caret": '<path d="m4.5 6.5 3.5 3.5 3.5-3.5"/>',
    "viz": '<path d="M2.5 13.5h11"/><path d="M3.5 11 6.5 7l2.5 2.5 4-5.5"/>',
    "home": '<path d="M2.5 7.5 8 3l5.5 4.5V13a.5.5 0 0 1-.5.5H3a.5.5 0 0 1-.5-.5z"/><path d="M6.5 13.5v-3.5h3v3.5"/>',
    "grad": '<path d="M1.5 6 8 3l6.5 3L8 9z"/><path d="M4 7.3v3.2c0 .9 1.8 2 4 2s4-1.1 4-2V7.3M14.5 6v4"/>',
    "download": '<path d="M8 2.5v8M4.5 7 8 10.5 11.5 7M3 13.5h10"/>',
    "trash": '<path d="M2.5 4.5h11M6 4.5V3h4v1.5M4 4.5l.7 9h6.6l.7-9"/>',
    "story": '<path d="M2.5 3h4.5a1.5 1.5 0 0 1 1 .5 1.5 1.5 0 0 1 1-.5h4.5v10H9a1 1 0 0 0-1 1 1 1 0 0 0-1-1H2.5z"/><path d="M8 3.5V14"/>',
}


def icon(name: str, size: int = 16, cls: str = "tn-icon") -> Raw:
    return svg_icon(ICONS.get(name, ""), size, cls)
