# SPDX-License-Identifier: MIT
"""Zeal in one HTML file, for use offline: no server, no Python, no R
(Gen 4's R/html_app.R, in Python).

    python -m zeal offline [index.html] [--templates AET02,DMT01,...] [--studies all] [--no-results]

The page is the app (zeal/frame.py): the top bar (the Pipeline board, the
Canvas, the TLG Catalog; Modules, the outputs by class; Learn; Report; the
command bar, the Tutorial, the data, light / dark) and every page behind it:

    Pipeline board    the ADaM pipelines in their regions (zeal_board.js),
                      each template run when the page was built
                      (zeal_offline.js answers the board)
    Canvas            every template (Zeal's ADaM pipelines, the 139 TLG
                      Catalog templates, the 33 cardinal ones) as blocks, each
                      block with what it gave (rows, columns, tables,
                      listings, graphs as SVG) and its code deck (Python, R
                      v1, R v2.0, SAS); the Tutorial (eight lessons); Gen 4's
                      Shiny stand-in (zeal_standin.js) answers the canvas
    TLG Catalog       every output, its result, its code, its ARD
    Learn ARD         the ARD inspector (the ARDs computed when the page was
                      built, by zeal.ard), lessons, cheat sheet, cardinal
    Why ARD           the story
    Visualizations, Data Table, Variable Browser, the exploratory, safety and
    efficacy modules: drawn in the page (zeal_app.js, zeal_pages.js) on the
                      page's data, with the filters of the sidebar
    Report            Add to Report, preview, download

Blocks changed on the canvas or the board are not run (that needs Zeal's
host: python -m zeal serve); their code is written at once.

As html_app.R: styles, scripts and data are JSON, compressed (deflate) and
base64-encoded in the page, unpacked with the browser's DecompressionStream;
``read_data()`` reads them back (html_read_data()). The data of the page's
engine (ADSL, ADAE, ADTTE and the other datasets encoded column by column:
html_source() / html_column()) are there too, for the app's data and each
sample study.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import html
import json
import re
import time
import zlib
from pathlib import Path

from . import graph as G
from . import registry, templates
from .paths import WWW, ZEAL

NS = "canvas-main-"
from . import __version__ as VERSION

TEMPLATE = """<!DOCTYPE html>
<!-- SPDX-License-Identifier: MIT -->
<html lang="en" data-zl-theme="light" data-bs-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="Zeal {{VERSION}}: python -m zeal offline">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; font-src data:; img-src data: blob:; connect-src data: blob:; form-action 'none'">
<title>{{TITLE}}</title>
<style>
{{FONTS}}
html { background: #E8F1EC; }
body.zl-opening > *:not(.zl-opening-note) { visibility: hidden; }
.zl-opening-note { position: fixed; inset: 0; display: grid; place-items: center; font: 500 14px/1.4 "Lexend", system-ui, sans-serif; color: #434D47; }
</style>
</head>
<body class="zl-body zl-offline zl-opening">
<div class="zl-opening-note" id="zl-opening" role="status">Opening Zeal&hellip;</div>
<div id="zl-frame"></div>
<script type="application/octet-stream" id="zl-assets" data-encoding="deflate-base64">{{ASSETS}}</script>
<script type="application/octet-stream" id="zl-data" data-encoding="deflate-base64">{{DATA}}</script>
<script>
/* Zeal, offline: unpack the styles and scripts (compressed in the page), then the data */
(function () {
  "use strict";
  var note = document.getElementById("zl-opening");
  function fail(err) { note.textContent = "This page could not open: " + (err && err.message || err); }
  function unpack(id) {
    var b64 = document.getElementById(id).textContent.trim();
    if (!window.DecompressionStream) return Promise.reject(new Error("this browser is too old (it needs DecompressionStream)"));
    var bin = atob(b64);
    var bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new Response(new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate"))).text().then(JSON.parse);
  }
  unpack("zl-assets").then(function (a) {
    document.getElementById("zl-frame").innerHTML = a.frame;
    var style = document.createElement("style");
    style.textContent = a.css;
    document.head.appendChild(style);
    a.js.forEach(function (code) {
      var el = document.createElement("script");
      el.textContent = code;
      document.body.appendChild(el);
    });
    return unpack("zl-data");
  }).then(function (data) {
    window.ZealOffline.start(data);
    document.body.classList.remove("zl-opening");
    note.remove();
  }).catch(fail);
})();
</script>
</body>
</html>
"""

BOOT = r"""/* Zeal's offline page: the board's answers, then the app's pages (zeal_offline.js, zeal_app.js) */
(function () {
  "use strict";
  window.ZealOffline.startPage = function (data) { window.ZealOffline.start(data); };
})();
"""


def pack(obj) -> str:
    """JSON, deflate-compressed, base64 (R: memCompress(json, "gzip") + base64)."""
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=_json_default, allow_nan=False).encode("utf-8")
    return base64.b64encode(zlib.compress(raw, 9)).decode("ascii")


def _json_default(x):
    import numpy as np
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, (np.floating,)):
        return None if x != x else float(x)
    return str(x)


def read_data(file, what="data") -> dict:
    """The data (or the assets) of a page, as written: html_read_data()."""
    text = Path(file).read_text(encoding="utf-8")
    for prefix in ("zl",):
        m = re.search(r'<script type="application/octet-stream" id="%s-%s"[^>]*>([A-Za-z0-9+/=\s]*)</script>' % (prefix, what), text, re.S)
        if m:
            return json.loads(zlib.decompress(base64.b64decode(m.group(1).strip())))
    raise ValueError(f"no page {what} in {file}")


def _clean(o):
    """NaN / infinities as null (JSON)."""
    if isinstance(o, float):
        return None if o != o or o in (float("inf"), float("-inf")) else o
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


# -- the canvas's data -------------------------------------------------------------------------------
def canvas_data(datasets: dict, ids=None, results=True, progress=None) -> dict:
    """html_canvas(): every template as blocks, what each block gives
    on the data, its code deck, its result (HTML)."""
    from .codegen import deck as D
    from .tlg import run as tlgrun

    cat = templates.canvas_catalog()
    if ids:
        pos = {t: k for k, t in enumerate(ids)}
        cat = sorted([c for c in cat if c["id"] in pos], key=lambda c: pos[c["id"]])  # in the order asked for
    cache: dict = {}
    schemas: dict = {}
    tpls, tlg = {}, {}
    for k, e in enumerate(cat):
        g = dict(templates.graph_of(e["id"]))
        g.setdefault("template", e["id"])
        g.setdefault("title", e["title"])
        t0 = time.perf_counter()
        res = G.run(g, datasets, cache=cache)
        st = res.status
        schemas.update(st.get("schemas") or {})
        nodes = {i: {k2: v for k2, v in s.items() if k2 != "ms"} for i, s in st["nodes"].items()}
        code = st.get("code") or ""
        try:
            deck = D.deck(g, status=st, python=st.get("code_python"))
            cards = [{k2: c[k2] for k2 in ("id", "sub", "note", "code")} for c in deck["cards"]]
        except Exception as err:  # noqa: BLE001 - the card says so
            cards = [{"id": "r1", "sub": "", "note": "", "code": f"# The code could not be written: {err}"}]
        tpls[e["id"]] = {"graph": g, "implicit": {}, "status": {"nodes": nodes, "result": st.get("result"), "code": code,
                                                                 "native": bool(st.get("native"))}, "deck": cards}
        out = None
        ok = False
        if results:
            r = st.get("result")
            if r and st["nodes"].get(r, {}).get("state") == "ok":
                try:
                    out = tlgrun.to_html(res.values[r])
                    ok = True
                except Exception as err:  # noqa: BLE001
                    out = f"<p>The result could not be shown: {html.escape(str(err))}</p>"
        tlg[e["id"]] = {"header": tlg_header(e["id"], e["title"]), "ok": ok, "output": _output(ok, out, st, results)}
        if progress:
            progress(k + 1, len(cat), e["id"], time.perf_counter() - t0)
    labels = registry.registry_client(None)["datasets"] if hasattr(registry, "registry_client") else {}
    return _clean({
        "tlg": tlg, "codes": lesson_graphs(list(datasets)),
        "datasets": [{"name": n, "label": labels.get(n, n), "rows": int(len(d)), "cols": int(d.shape[1])} for n, d in datasets.items()],
        "schemas": schemas, "templates": tpls,
        "catalog": [{"id": c["id"], "title": c["title"], "type": c["type"], "topic": c["topic"], "note": "", "legacy": None,
                     "url": None, "packages": [], **({"icon": c["icon"]} if c.get("icon") else {})} for c in cat],
    })


# html_columns(): the columns of ADSL, ADAE and ADTTE the page's
# engine and visualisations read (every source); html_extra_columns():
# the other datasets (the app's data only). Zeal's contract with
# zeal_engine.js (tests/test_offline.py checks the engine reads
# no other column).
COLUMNS = {
    "ADSL": ["USUBJID", "ARM", "ARMCD", "ACTARM", "ACTARMCD", "SAFFL", "ITTFL", "AGE", "AGEGR1", "SEX", "ETHNIC", "RACE",
             "COUNTRY", "REGION1", "STRATA1", "STRATA2", "BMRKR1", "BMRKR2", "EOSSTT", "EOTSTT", "DCSREAS", "DTHFL"],
    "ADAE": ["ACTARM", "SAFFL", "ANL01FL", "AEBODSYS", "AEDECOD", "AESDTH", "AESER", "AEACN", "AEREL", "AESEV", "AETOXGR"],
    "ADTTE": ["PARAMCD", "PARAM", "AVAL", "AVALU", "CNSR"],
}
_BDS = ["PARAMCD", "PARAM", "AVISIT", "AVISITN", "AVAL", "BASE", "AVALU", "ANRIND", "BNRIND"]
EXTRA_COLUMNS = {
    "ADLB": _BDS + ["ATOXGR", "BTOXGR"], "ADVS": _BDS, "ADEG": _BDS, "ADCM": ["CMDECOD", "ATC2", "CMSEQ"],
    "ADEX": ["PARAMCD", "PARAM", "PARCAT2", "AVAL", "AVALU"], "ADRS": ["PARAMCD", "PARAM", "AVISIT", "AVALC"],
}


def html_column(x, digits=None, label=None) -> dict:
    """html_column(): numbers as they are (or to `digits` significant
    digits); factors ("f", every level) and text ("c", the levels seen, sorted
    as R sorts them) as 0-based codes (-1: NA)."""
    import math

    import pandas as pd

    from .tlg.vec import sort_key_str
    if isinstance(x.dtype, pd.CategoricalDtype):
        lev = [str(c) for c in x.cat.categories]
        codes = [int(c) for c in x.cat.codes]
        out = {"t": "f", "l": lev, "v": codes}
    elif pd.api.types.is_numeric_dtype(x.dtype) and not pd.api.types.is_bool_dtype(x.dtype):
        is_int = pd.api.types.is_integer_dtype(x.dtype)
        vals = []
        for v in x.tolist():
            if v is None or v is pd.NA or (isinstance(v, float) and math.isnan(v)):
                vals.append(None)
            else:
                f = float(v)
                if digits and not is_int and f != 0:
                    f = float(f"{f:.{digits}g}")
                vals.append(f)
        out = {"t": "n", "v": vals}
        if is_int:
            out["i"] = True
    else:
        # (a list, not Series.map: pandas 3's string columns turn a None back into NaN)
        s = [None if v is None or v is pd.NA or (isinstance(v, float) and math.isnan(v)) else
             (("TRUE" if v else "FALSE") if isinstance(v, bool) else str(v)) for v in x.tolist()]
        lev = sorted({v for v in s if v is not None}, key=sort_key_str)
        pos = {l: i for i, l in enumerate(lev)}
        out = {"t": "c", "l": lev, "v": [pos[v] if v is not None else -1 for v in s]}
    if label:
        out["label"] = str(label)
    return out


def html_source(datasets: dict, key="data", label="Zeal study", sub="", study=None, extra=False) -> dict:
    """html_source(): one source of data for the page: ADSL, ADAE and
    ADTTE, column by column (the subjects of the other datasets as rows of
    ADSL); with `extra`, the other datasets too."""
    if "ADAE" not in datasets:
        raise ValueError("The page needs ADAE (and ADSL): its engine counts adverse events.")
    adsl = datasets["ADSL"]
    row = {str(u): i for i, u in enumerate(adsl["USUBJID"])}

    def enc(df, vars_, digits=None):
        labels = df.attrs.get("labels") or {}
        return {v: html_column(df[v], digits, labels.get(v)) for v in vars_ if v in df.columns}

    def child(df, vars_, digits=None):
        if df is None or "USUBJID" not in df.columns:
            return None
        return {"n": int(len(df)), "subject": [row.get(str(u), -1) for u in df["USUBJID"]], "cols": enc(df, vars_, digits)}

    out = {"key": key, "label": label, "sub": sub, "n": int(len(adsl)), "study": study,
           "ADSL": {"n": int(len(adsl)), "cols": enc(adsl, COLUMNS["ADSL"])},
           "ADAE": child(datasets.get("ADAE"), COLUMNS["ADAE"])}
    adtte = datasets.get("ADTTE")
    if adtte is not None and all(c in adtte.columns for c in ("USUBJID", "PARAMCD", "AVAL", "CNSR")):
        out["ADTTE"] = child(adtte, COLUMNS["ADTTE"])
    if extra:
        for n, cols in EXTRA_COLUMNS.items():
            x = child(datasets.get(n), cols, digits=6)
            if x is not None and x["cols"]:
                out[n] = x
    return out


def source(datasets: dict, key="data", label="Zeal study") -> dict:
    return html_source(datasets, key, label, "The study's ADaMs", extra=True)


# -- the page -----------------------------------------------------------------------------------------
def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _fonts() -> str:
    out = []
    fdir = WWW / "fonts"
    for f in sorted(fdir.glob("*.woff2")):
        fam = "IBM Plex Mono" if "Plex" in f.name else "Lexend"
        weight = "100 900" if "Lexend" in f.name else ("700" if "Bold" in f.name else "400")
        b64 = base64.b64encode(f.read_bytes()).decode()
        out.append(f'@font-face{{font-family:"{fam}";font-style:normal;font-weight:{weight};font-display:swap;'
                   f'src:url(data:font/woff2;base64,{b64}) format("woff2");}}')
    return "\n".join(out)


def tlg_header(tid: str, title: str) -> str:
    """An output's header in the TLG Catalog (zeal.pages.tlg_header()); Zeal's own templates: their title."""
    from . import pages
    e = pages.entry(tid)
    if e is not None:
        return str(pages.tlg_header(e))
    return f'<header class="tn-tlg-toolbar"><div class="tn-tlg-title-block"><div class="tn-tlg-meta"><span class="tn-tlg-chip tn-tlg-chip-id">{html.escape(tid)}</span></div><h3 class="tn-tlg-title zl-tlg-title">{html.escape(title)}</h3></div><div class="tn-tlg-actions"><button type="button" class="btn btn-primary tn-tlg-action tn-tlg-open" data-bk-open="{html.escape(tid)}">Open in Canvas</button></div></header>'


def _output(ok: bool, out, st: dict, results: bool):
    """An output's result as the TLG Catalog shows it (zeal.pages.tlg_output())."""
    if not results:
        return None
    from . import pages
    if ok:
        return str(pages.tlg_output(True, out))
    r = st.get("result")
    err = (st["nodes"].get(r) or {}).get("error") if r else None
    return str(pages.tlg_output(False, None, err or (out and re.sub("<[^>]+>", "", out)) or "The output could not be made when this page was built."))


LESSON_CODE = re.compile(r"start: \{ code: '((?:[^'\\]|\\.)*)'")


def lesson_graphs(names) -> dict:
    """The R code the tutorial's lessons start from, already as blocks (the
    page cannot read code into blocks): {code: {graph, implicit}}."""
    from . import templates
    from .r.graph import code_graph
    src = _read(WWW / "zeal_tutorial.js")
    out = {}
    for m in LESSON_CODE.finditer(src):
        code = re.sub(r"\\(.)", r"\1", m.group(1))
        if code in out:
            continue
        try:
            g = code_graph(code, datasets=list(names))
        except Exception:  # noqa: BLE001 - a lesson the page starts empty
            continue
        if not g.get("error"):
            out[code] = {"graph": g, "implicit": templates.implicit_deps(g)}
    return out


def learn_payload(datasets: dict, ids=None, max_rows: int = 1500) -> dict:
    """Learn ARD's inspector, for the tables of the TLG Catalog (not the
    native ones: the page computes those): each output's ARD on the data,
    computed by zeal.ard (html_learn())."""
    from . import ard
    from .tlg import library
    out = {}
    for e in library.templates():
        if e["type"] != "Table" or list(e.get("packages") or []) == ["cards", "gtsummary"]:
            continue
        if ids and e["id"] not in ids:
            continue
        try:
            out[e["id"]] = ard.learn_data(e, datasets, max_rows=max_rows, code=False)
        except Exception as err:  # noqa: BLE001 - said in the inspector
            out[e["id"]] = {"id": e["id"], "error": str(err)}
    return _clean({"ards": out, "where": "the study's data, all the patients, when this page was built"})


def outputs_payload() -> list:
    """The outputs written with {cards} (ARD Ready: their tern version)."""
    from .tlg import library
    by = {t["id"]: t for t in library.templates()}
    return [{"id": t["id"], "title": t["title"], "note": t.get("note"), "legacy": t.get("legacy"),
             "legacy_title": by[t["legacy"]]["title"] if t.get("legacy") in by else None}
            for t in library.templates() if list(t.get("packages") or []) == ["cards", "gtsummary"]]


def board_payload(datasets: dict, rows: int = 30) -> dict:
    """The pipeline board's configuration (the host's /api/config) and each
    pipeline template run on the data: every block's status, what it adds
    and needs, the previews of its tables (the host's /api/run)."""
    from . import inspect, templates
    reg = registry.registry_client(_td_registry())
    tpls = templates.templates()
    runs = {}
    cache: dict = {}
    for t in tpls:
        g = t["graph"]
        res = G.run(g, datasets, cache=cache)
        st = res.status
        previews = {i: inspect.preview(v, rows) for i, v in res.values.items() if hasattr(v, "columns") and hasattr(v, "iloc")}
        runs[t["id"]] = {"graph": g, "status": {"nodes": {i: {k: v for k, v in x.items() if k != "ms"} for i, x in st["nodes"].items()},
                                                "result": st.get("result")},
                         "blocks": inspect.describe(g, res), "previews": previews}
    adsl = datasets.get("ADSL")
    return _clean({
        "registry": reg, "label": "Zeal study (bundled)",
        "templates": [dict({k: t[k] for k in ("id", "title", "description", "icon", "lanes", "blocks", "stages", "sources", "graph")},
                           featured=bool(t.get("featured"))) for t in tpls],
        "datasets": [{"name": k, "label": reg["datasets"].get(k, k), "rows": int(len(v)), "cols": int(v.shape[1])} for k, v in datasets.items()],
        "study": {"id": "ZEAL-001", "title": "ZEAL-001", "subjects": int(len(adsl)) if adsl is not None else 0, "offline": True},
        "runs": runs,
    })


def canvas_config(catalog: list) -> dict:
    reg = registry.registry_client(_td_registry())
    from . import templates
    return {"registry": reg, "templates": catalog, "topics": [templates.TOPIC] + sorted({c["topic"] for c in catalog} - {templates.TOPIC}),
            "featured": [c["id"] for c in catalog if c["id"] in FEATURED], "tutorial": False, "height": 0.86,
            "code": {"lang": "Python", "button": "Show Python", "placeholder": "a value, e.g. 45 or c(45, 65)"},
            "regions": templates.regions()}


# the canvas's first templates: Zeal's pipelines, then the old app's eight
FEATURED = ("ZEAL_STUDY", "ZEAL_ADSL", "ZEAL_ADAE", "AET01", "AET02", "DMT01", "DMT01_ARD", "AET02_ARD", "AEL02", "LBT01", "KMG01")


def canvas_html(cfg: dict) -> str:
    """The canvas page: the canvas, and the Tutorial's canvas (its eight lessons)."""
    from .host import skeleton
    return ('<div class="bk-page zl-canvas-page" id="zl-canvas-page" data-view="main">'
            f'<div class="bk-view" data-view="main">{skeleton(NS, cfg)}</div>'
            f'<div class="bk-view" data-view="tutorial" hidden>{skeleton("zt-", dict(cfg, tutorial=True))}</div></div>')


def frame(cfg: dict, title: str, data_label: str = "") -> str:
    from . import frame as F
    logo = _read(WWW / "zeal_logo.svg").replace("<svg ", '<svg class="zl-logo" ', 1)
    return F.frame("offline", data_label=data_label, logo=logo, canvas_html=canvas_html(cfg),
                   board_html='<div id="zl-board" class="zl-board-app"></div>')


STYLES = ["zeal_tokens.css", "zeal_shell.css", "zeal_base.css", "zeal_highlight.css", "zeal_editor.css", "zeal_canvas.css",
          "zeal_board.css", "zeal_app.css"]
SCRIPTS = ["zeal_highlight.js", "zeal_engine.js", "zeal_standin.js", "zeal_nav.js", "zeal_offline.js", "zeal_tutorial.js",
           "zeal_editor.js", "zeal_board.js", "zeal_pages.js", "zeal_app.js", "zeal_tlg.js", "zeal_ui.js"]


def assets(cfg: dict, title: str, data_label: str = "") -> dict:
    css = "\n".join(_read(WWW / f) for f in STYLES)
    # the page's styles: no web fonts to fetch (they are in the page, as data: URLs)
    css = re.sub(r"@import url\([^)]*\);?", "", css)
    css = re.sub(r"@font-face\s*\{[^}]*url\('fonts/[^}]*\}", "", css)
    js = [_read(WWW / f) for f in SCRIPTS] + [BOOT]
    return {"frame": frame(cfg, title, data_label), "css": css, "js": js}


def study_sources(datasets: dict, ids) -> list:
    """A source per sample study (zeal.studies): the page's data reshaped into
    it; ADSL, ADAE and ADTTE only (the engine's), with what the study is."""
    from . import studies
    out = []
    for sid in ids or []:
        st = studies.study_settings(sid)  # an unknown study is said here
        r = studies.study_apply({"datasets": {k: v for k, v in datasets.items() if k.startswith("AD")}, "meta": {}}, st)
        d = {k: r["datasets"][k] for k in ("ADSL", "ADAE", "ADTTE") if k in r["datasets"]}
        src = html_source(d, sid, f'{r["meta"]["study"]["title"]} ({r["meta"]["study"]["study_id"]})',
                          f'{r["meta"]["study"]["area"]} \u00b7 {r["meta"]["study"]["phase"]}', extra=False)
        src["study"] = {k: r["meta"]["study"][k] for k in ("id", "title", "study_id", "area", "disease", "phase", "design",
                                                            "drug", "arms", "reference_arm", "focus_arm", "n", "showcase")}
        out.append(src)
    return out


def build(file="index.html", datasets=None, ids=None, results=True, title="Zeal", progress=None, studies=(), learn=True) -> Path:
    """Write the page; returns its path."""
    if datasets is None:
        from .tlg import data
        from . import fixtures
        from .paths import FIXTURES
        datasets = dict(fixtures.read_sdtm(FIXTURES), **data.study())
    cd = canvas_data(datasets, ids, results, progress)
    cfg = canvas_config(cd["catalog"])
    from . import frame as F
    main = source(datasets)
    payload = {"version": VERSION, "generated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
               "sources": [main] + study_sources(datasets, studies), "outputs": outputs_payload(),
               "modules": F.app_tree("offline"), "filters": {"global": ["SEX", "AGE"], "safety": {"SAFFL": "Y"}},
               "canvas": cd, "learn": learn_payload(datasets, ids) if learn else {"ards": {}, "where": ""},
               "board": board_payload(datasets), "icons": json.loads(_read(WWW / "zeal_icons.json"))}
    label = f'{main["label"]} \u00b7 {main["n"]:,} subjects'
    fill = {"VERSION": VERSION, "TITLE": html.escape(title), "FONTS": _fonts(),
            "ASSETS": pack(assets(cfg, title, label)), "DATA": pack(payload)}
    out = TEMPLATE
    for k, v in fill.items():
        out = out.replace("{{" + k + "}}", v)
    p = Path(file)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(out, encoding="utf-8")
    return p


def _td_registry():
    from .registry import registry_base
    return registry_base()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m zeal offline", description="Zeal in one HTML file, for use offline")
    ap.add_argument("file", nargs="?", default="index.html", help="the page to write (default: index.html)")
    ap.add_argument("--templates", default="", help="comma-separated template ids (default: all)")
    ap.add_argument("--no-results", action="store_true", help="without the templates' tables and graphs")
    ap.add_argument("--title", default="Zeal")
    ap.add_argument("--studies", default="all", help="the sample studies carried as data sources too: 'all' (default), 'none', or ids (oncology,cardiology)")
    a = ap.parse_args(argv)
    ids = [x.strip() for x in a.templates.split(",") if x.strip()] or None
    t0 = time.perf_counter()

    def prog(k, n, tid, s):
        print(f"\r{k}/{n} {tid:<24} {s:5.2f}s", end="", flush=True)

    p = build(a.file, ids=ids, results=not a.no_results, title=a.title, progress=prog, studies=_studies(a.studies))
    print(f"\n{p} ({p.stat().st_size / 1e6:.1f} MB) in {time.perf_counter() - t0:.0f} s")


def _studies(arg: str) -> list:
    from . import studies as zst
    arg = (arg or "").strip()
    if arg == "all":
        return list(zst.studies())
    if arg in ("", "none"):
        return []
    return [x.strip() for x in arg.split(",") if x.strip()]


def sources_hash() -> str:
    """What the page is made of: Zeal's code, its scripts and styles, its
    library, the fixtures. The page is written again when any of them changes."""
    import hashlib
    from .paths import FIXTURES, LIBRARY, PACKAGE
    h = hashlib.sha256()
    files = sorted([*PACKAGE.rglob("*.py"), *WWW.glob("*.js"), *WWW.glob("*.css"), *WWW.glob("*.json"), *WWW.glob("*.svg"),
                    *LIBRARY.glob("*.json"), *FIXTURES.glob("*")])
    for f in files:
        if "__pycache__" in f.parts or not f.is_file():
            continue
        h.update(str(f.relative_to(ZEAL)).encode())
        h.update(f.read_bytes())
    return h.hexdigest()[:16]


def build_if_needed(file, progress=None) -> tuple:
    """(path, written): the whole app in one file (every template, the six
    studies), written only when its sources changed since it was last written."""
    p = Path(file)
    mark = p.with_name(p.name + ".sources")
    now = sources_hash()
    if p.is_file() and mark.is_file() and mark.read_text().strip() == now:
        return p, False
    build(p, progress=progress, studies=_studies("all"))
    mark.write_text(now + "\n")
    return p, True


def offline_state(st: dict) -> dict:
    """A block the build could not run (a package the page does not have) is
    said so, not as an error (html_offline_state())."""
    import re as _re
    if st.get("state") == "missing":
        return dict(st, state="offline")
    m = _re.search(r'could not find function "([^"]+)"', st.get("error") or "")
    if st.get("state") == "error" and m:
        return dict(st, state="offline", error=f"not run in this page ({m.group(1)}() needs its package)")
    return st
