# SPDX-License-Identifier: MIT
"""Zeal in one HTML file, for use offline: no server, no R, no Python.

    python -m zeal offline [index.html] [--templates AET02,DMT01,...] [--no-results] [--studies all]

The page is the app (the R package's html_app.R and its offline app, in
Python): the same header as the host's pages (the Modules menu, the views,
Learn, the Jump bar, the study and its Data dialog, the Report, light and
dark), and its views, switched in the page (#/canvas, #/catalog, ...):

  Canvas          every template as blocks (Zeal's ADaM pipelines in lanes,
                  the TLG Catalog's, the cardinal ones), each block with what
                  it gave when the page was built (rows, columns, tables,
                  listings, graphs as SVG) and its code deck (R v1, R v2.0,
                  SAS, Python); the Canvas templates gallery; the Tutorial
                  (eight lessons on a canvas of their own). A stand-in for
                  the host (zeal_standin.js) answers the canvas from these
                  data: blocks can be moved, edited and added, the code
                  follows; running changed blocks needs Zeal's host
  TLG Catalog     every output, each opening on the canvas
  Learn ARD, Why ARD, Visualizations, the Data Table, the Variable Browser,
  the exploratory modules, each TLG module's page, the Report
                  drawn in the page (zeal_app.js, zeal_pages.js) on its data
                  sources (the study's, the sample studies', your CSV files),
                  with the filters of the sidebar; the four outputs written
                  with {cards} computed in the page (zeal_engine.js)

Styles, scripts and data are JSON, compressed (deflate) and base64-encoded in
the page, unpacked with the browser's DecompressionStream; ``read_data()``
reads them back. The default file is index.html at the project's root.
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
VERSION = "0.8.0"

TEMPLATE = """<!DOCTYPE html>
<!-- SPDX-License-Identifier: MIT -->
<html lang="en" data-zl-theme="light" data-bs-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="generator" content="Zeal {{VERSION}}: python -m zeal offline">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; font-src data:; img-src data: blob:; connect-src data: blob:; form-action 'none'">
<title>{{TITLE}}</title>
{{HEAD}}
<link rel="icon" type="image/svg+xml" href="{{FAVICON}}">
<style>
{{FONTS}}
html { background: #E8F1EC; }
body.zl-opening > *:not(.zl-opening-note) { visibility: hidden; }
.zl-opening-note { position: fixed; inset: 0; display: grid; place-items: center; font: 500 14px/1.4 "Lexend", system-ui, sans-serif; color: #434D47; }
</style>
</head>
<body class="zl-body zl-offline zl-opening">
<div class="zl-opening-note" id="zl-opening" role="status">Opening Zeal&hellip;</div>
<div id="zl-frame" class="zl-frame"></div>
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
    window.ZealOfflineBoot = a.boot;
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

BOOT = r"""/* Zeal's offline page: its views (zeal_shell.js), its pages (zeal_app.js) and the canvas,
   answered by the stand-in for the host (zeal_standin.js, started by zeal_app.js) from the page's data */
(function () {
  "use strict";
  window.ZealOffline = {
    start: function (data) {
      window.ZealOffline.data = data;
      var t = document.getElementById("zl-built");
      if (t) t.textContent = data.generated;
      window.ZealApp.start(data, { mode: "offline", route: "canvas", study: (window.ZealOfflineBoot.config.study || {}).title });
      // a template asked for (#/canvas?template=AET02: the Modules menu, the catalog), the Tutorial (#/tutorial)
      function canvasRoute(e) {
        var d = e.detail || {};
        if (d.base !== "canvas") return;
        var c = window.zealCanvas;
        if (!c) return;
        if (d.query && d.query.view === "tutorial") { c.showTutorial(true); return; }
        c.showTutorial(false);
        var id = d.query && d.query.template;
        if (!id) return;
        var app = c.apps["canvas-main-"];
        if (app && (app.g.template !== id || !app.g.nodes.length)) app.loadTemplate(id);
        if (window.history && window.history.replaceState) window.history.replaceState(null, "", "#/canvas");
      }
      document.addEventListener("zeal:shown", canvasRoute);
      if (location.hash.indexOf("#/canvas?") === 0 || location.hash === "#/tutorial") window.Zeal.show(location.hash.slice(2));
    }
  };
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
def one_template(e: dict, datasets: dict, cache: dict | None = None, results: bool = True):
    """One template run on the data: (its canvas entry: graph, status, code deck; its result: header, ok,
    output as HTML; the column lists of its blocks)."""
    from .codegen import deck as D
    from .tlg import run as tlgrun
    g = dict(templates.graph_of(e["id"]))
    g.setdefault("template", e["id"])
    g.setdefault("title", e["title"])
    res = G.run(g, datasets, cache=cache if cache is not None else {})
    st = res.status
    nodes = {i: {k2: v for k2, v in s_.items() if k2 != "ms"} for i, s_ in st["nodes"].items()}
    code = st.get("code") or ""
    try:
        deck = D.deck(g, status=st, python=st.get("code_python"))
        cards = [{k2: c[k2] for k2 in ("id", "sub", "note", "code")} for c in deck["cards"]]
    except Exception as err:  # noqa: BLE001 - the card says so
        cards = [{"id": "r1", "sub": "", "note": "", "code": f"# The code could not be written: {err}"}]
    tpl = {"graph": g, "implicit": {}, "status": {"nodes": nodes, "result": st.get("result"), "code": code,
                                                  "native": bool(st.get("native"))}, "deck": cards}
    out, ok = None, False
    if results:
        r = st.get("result")
        if r and st["nodes"].get(r, {}).get("state") == "ok":
            try:
                out = tlgrun.to_html(res.values[r])
                ok = True
            except Exception as err:  # noqa: BLE001
                out = f"<p>The result could not be shown: {html.escape(str(err))}</p>"
    return tpl, {"header": f'<h3 class="zl-tlg-title">{html.escape(e["title"])}</h3>', "ok": ok, "output": out}, (st.get("schemas") or {})


def canvas_data(datasets: dict, ids=None, results=True, progress=None) -> dict:
    """html_canvas(): every template as blocks, what each block gives
    on the data, its code deck, its result (HTML)."""
    cat = templates.canvas_catalog()
    if ids:
        pos = {t: k for k, t in enumerate(ids)}
        cat = sorted([c for c in cat if c["id"] in pos], key=lambda c: pos[c["id"]])  # in the order asked for
    cache: dict = {}
    schemas: dict = {}
    tpls, tlg = {}, {}
    for k, e in enumerate(cat):
        t0 = time.perf_counter()
        tpl, out, sch = one_template(e, datasets, cache, results)
        schemas.update(sch)
        tpls[e["id"]] = tpl
        tlg[e["id"]] = out
        if progress:
            progress(k + 1, len(cat), e["id"], time.perf_counter() - t0)
    labels = registry.registry_client(None)["datasets"] if hasattr(registry, "registry_client") else {}
    return _clean({
        "tlg": tlg, "codes": {},
        "datasets": [{"name": n, "label": labels.get(n, n), "rows": int(len(d)), "cols": int(d.shape[1])} for n, d in datasets.items()],
        "schemas": schemas, "templates": tpls,
        "catalog": [{"id": c["id"], "title": c["title"], "type": c["type"], "topic": c["topic"], "note": "", "legacy": None,
                     "url": None, "packages": []} for c in cat],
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
        s = x.map(lambda v: None if v is None or v is pd.NA or (isinstance(v, float) and math.isnan(v)) else
                  (("TRUE" if v else "FALSE") if isinstance(v, bool) else str(v)))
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
    """Zeal's fonts, in the page (data: URLs): Lexend (variable weight) and IBM Plex Mono (400, 500, 600)."""
    out = []
    for f in sorted((WWW / "fonts").glob("*.woff2")):
        if f.name.startswith("lexend"):
            fam, weight, fmt = "Lexend", "100 900", "woff2-variations"
        else:
            fam, weight, fmt = "IBM Plex Mono", (re.search(r"-(\d00)-", f.name) or [None, "400"])[1], "woff2"
        b64 = base64.b64encode(f.read_bytes()).decode()
        out.append(f'@font-face{{font-family:"{fam}";font-style:normal;font-weight:{weight};font-display:swap;'
                   f'src:url(data:font/woff2;base64,{b64}) format("{fmt}");}}')
    return "\n".join(out)


TUTORIAL_CODE = re.compile(r"start: \{ code: '((?:[^'\\]|\\.)*)'")


def tutorial_codes(datasets) -> dict:
    """The code the Tutorial's lessons start from, already as blocks (reading code into blocks needs the host)."""
    from .r.graph import code_graph
    text = _read(WWW / "zeal_tutorial.js")
    out = {}
    for code in dict.fromkeys(re.sub(r"\\(.)", r"\1", c) for c in TUTORIAL_CODE.findall(text)):
        g = code_graph(code, list(datasets))
        if g and not g.get("error"):
            out[code] = {"graph": g, "implicit": templates.implicit_deps(g)}
    return out


def canvas_config(cd: dict) -> dict:
    """The canvas's configuration (the host's, zeal/host.py canvas_config(), for the page)."""
    reg = registry.registry_client(_td_registry())
    return {"registry": reg, "templates": cd["catalog"], "topics": [templates.TOPIC] + sorted({c["topic"] for c in cd["catalog"]} - {templates.TOPIC}),
            "featured": [t["id"] for t in templates.templates() if t.get("featured")],
            "tutorial": False, "flow": True, "height": 0.86, "regions": templates.regions(),
            "pipelines": templates.pipeline_cards(), "featured_outputs": templates.FEATURED_OUTPUTS,
            "code": {"lang": "Python", "button": "Show code", "placeholder": "a value, e.g. 45 or c(45, 65)"}}


def tracker_snapshot(source=None) -> dict:
    """The tracker the page carries: `source` a zeal.db (the team's database) or a zeal-tracker.json (the host's
    Export › For the offline page); by default the state directory's database (instance/ or ZEAL_STATE_DIR) if
    there is one, else an empty tracker with the default columns (rows added offline go to a host by Sync)."""
    import os
    from . import accounts as A
    from . import tracker as T
    if source is not None and str(source).lower().endswith(".json"):
        snap = json.loads(Path(source).read_text(encoding="utf-8"))
        if snap.get("format") != T.SNAPSHOT_FORMAT:
            raise ValueError(f"{source} is not the host's tracker for the offline page ({T.SNAPSHOT_FORMAT})")
        return snap
    if source is None:
        from . import options
        d = options.get().get("state_dir") or os.environ.get("ZEAL_STATE_DIR") or str(Path(__file__).resolve().parent.parent / "instance")
        db = Path(d).expanduser() / "zeal.db"
        source = db if db.exists() else ":memory:"
    s = A.Store(str(source))
    try:
        return T.offline_snapshot(s)
    finally:
        s.close()


def frame(cfg: dict, title: str, label: str = "Zeal study (bundled)", datasets: dict | None = None, generated: str = "",
          tracker: dict | None = None) -> str:
    """The page: the header (zeal/shell.py, as the host's), the canvas (and its Tutorial), the TLG Catalog and
    the app's pages (zeal/appframe.py), one view at a time."""
    from . import appframe, shell
    from .host import TUTORIAL_ICON, catalog_body, skeleton
    tut_btn = ('<button type="button" class="bk-tutorial-btn" data-bk-view="tutorial" data-bk-page="zl-canvas-page" '
               'title="Eight short lessons, on a canvas of their own: your canvas stays as it is">'
               f'<span class="bk-tutorial-ico" aria-hidden="true">{TUTORIAL_ICON}</span><span class="bk-tutorial-label">Tutorial</span>'
               '<span class="bk-tutorial-sub">8 lessons</span></button>')
    badge = (f'<span class="zl-offline-badge" title="This page needs no server: what every block gave when it was built ({html.escape(generated)}); '
             f'Zeal\'s host (python -m zeal serve) runs changed blocks">offline</span>')
    titles = {t["id"]: t["title"] for t in cfg["templates"]}
    header = shell.header("offline", None, tools=badge + tut_btn, titles=titles, board=False, tracker=tracker is not None)
    canvas = ('<section class="zl-view zl-view-canvas" data-route="canvas" data-value="Canvas">'
              '<div class="bk-page zl-canvas-page" id="zl-canvas-page" data-view="main">'
              f'<div class="bk-view" data-view="main">{skeleton(NS, cfg)}</div>'
              f'<div class="bk-view" data-view="tutorial" hidden>{skeleton("canvas-tutorial-", dict(cfg, tutorial=True))}</div>'
              "</div></section>")
    catalog = f'<section class="zl-view zl-view-catalog" data-route="catalog" data-value="TLG Catalog" hidden>{catalog_body(label, mode="offline")}</section>'
    team = ""
    if tracker is not None:
        snap = json.dumps(tracker, default=str, ensure_ascii=False).replace("</", "<\\/")
        team = ('<section class="zl-view" data-route="tracker" data-value="Tracker" hidden>'
                '<div class="zt-page zt-tracker-page" id="zt-tracker"><div class="zt-boot">Opening the tracker\u2026</div></div></section>'
                '<section class="zl-view" data-route="dashboard" data-value="Dashboard" hidden>'
                '<div class="zt-page" id="zt-dashboard"><div class="zt-boot">Opening the dashboard\u2026</div></div></section>'
                f'<script type="application/json" id="zl-tracker-snapshot">{snap}</script>')
    return (f'{header}<main class="zl-main" id="zl-main"><div class="za-app" id="za-app">{canvas}{catalog}{team}'
            f'{appframe.panes("offline", datasets=datasets)}</div></main>')


JS = ["zeal_highlight.js", "zeal_engine.js", "zeal_shell.js", "zeal_local.js", "zeal_tools.js", "zeal_pages.js", "zeal_standin.js",
      "zeal_tutorial.js", "zeal_editor.js", "zeal_app.js", "zeal_catalog.js", "zeal_tracker.js", "zeal_dashboard.js"]
CSS = ["zeal_tokens.css", "zeal_shell.css", "zeal_base.css", "zeal_highlight.css", "zeal_editor.css", "zeal_canvas.css", "zeal_app.css",
       "zeal_team.css", "zeal_look.css"]


def assets(cfg: dict, title: str, label: str = "Zeal study (bundled)", datasets: dict | None = None, generated: str = "", index=None,
           study: dict | None = None, tracker: dict | None = None) -> dict:
    css = "\n".join(_read(WWW / f) for f in CSS)
    # the page's styles: no web fonts to fetch (they are in the page, as data: URLs)
    css = re.sub(r"@import url\([^)]*\);?", "", css)
    css = re.sub(r"@font-face\s*\{[^}]*url\('fonts/[^}]*\}", "", css)
    boot = {"icons": json.loads(_read(WWW / "zeal_icons.json"))["icons"], "config": {"study": study}, "index": index or [],
            "page": None, "route": "canvas", "offline": True}
    js = [_read(WWW / f) for f in JS] + [BOOT]
    return {"frame": frame(cfg, title, label, datasets, generated, tracker), "css": css, "js": js, "boot": boot}


def study_sources(datasets: dict, ids) -> list:
    """A source per sample study (zeal.studies): the page's data reshaped into
    it; ADSL, ADAE and ADTTE only (the engine's), with what the study is."""
    from . import studies
    out = []
    for sid in ids or []:
        st = studies.study_settings(sid)  # an unknown study is said here
        r = studies.study_apply({"datasets": {k: v for k, v in datasets.items() if k.startswith("AD")}, "meta": {}}, st)
        d = {k: r["datasets"][k] for k in ("ADSL", "ADAE", "ADTTE") if k in r["datasets"]}
        src = html_source(d, sid, r["meta"]["study"]["title"], r["meta"]["study"]["disease"], extra=False)
        src["study"] = {k: r["meta"]["study"][k] for k in ("id", "title", "study_id", "area", "disease", "phase", "design",
                                                            "drug", "arms", "reference_arm", "focus_arm", "n", "showcase")}
        out.append(src)
    return out


def build(file=None, datasets=None, ids=None, results=True, title="Zeal", progress=None, studies="all", learn=True,
          tracker="default") -> Path:
    """Write the page (default: index.html at the project's root); returns its path. studies: the sample
    studies it carries as data sources too ("all", or ids); learn: every table's ARD for Learn ARD; tracker:
    the team's tracker it carries ("default": tracker_snapshot(); a path; None: none)."""
    from . import appframe, shell
    from . import studies as zst
    if datasets is None:
        from .tlg import data
        from . import fixtures
        from .paths import FIXTURES
        datasets = dict(fixtures.read_sdtm(FIXTURES), **data.study())
    if studies == "all":
        studies = list(zst.studies())
    label = "Zeal study (bundled)"
    generated = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    cd = canvas_data(datasets, ids, results, progress)
    cd["codes"] = tutorial_codes(datasets)
    cfg = canvas_config(cd)
    adams = {k: v for k, v in datasets.items() if k.startswith("AD")}
    ards = appframe.learn_all(adams) if learn else {}
    app = appframe.payload(adams, label, studies, ards, where="the study's data (" + label + "), all the patients, when this page was built")
    payload = dict(app, version=VERSION, generated=generated, canvas=cd)
    adsl = adams.get("ADSL")
    study = {"title": str(adsl["STUDYID"].iloc[0]) if adsl is not None and "STUDYID" in adsl else "Zeal", "subjects": int(len(adsl)) if adsl is not None else 0}
    index = shell.index("offline", None, cd["catalog"])
    fav = "data:image/svg+xml;base64," + base64.b64encode((WWW / "zeal_mark.svg").read_bytes()).decode()
    fill = {"VERSION": VERSION, "TITLE": html.escape(title), "FONTS": _fonts(), "FAVICON": fav, "HEAD": shell.HEAD_SCRIPT,
            "ASSETS": pack(assets(cfg, title, label, adams, generated, index, study,
                                  None if tracker is None else tracker_snapshot(None if tracker == "default" else tracker))),
            "DATA": pack(payload)}
    out = TEMPLATE
    for k, v in fill.items():
        out = out.replace("{{" + k + "}}", v)
    p = Path(file) if file else ZEAL / "index.html"
    p.write_text(out, encoding="utf-8")
    return p


def _td_registry():
    from . import r_build
    return r_build.registry()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m zeal offline", description="Zeal in one HTML file, for use offline")
    ap.add_argument("file", nargs="?", default=None, help="the page (default: index.html at the project's root)")
    ap.add_argument("--templates", default="", help="comma-separated template ids (default: all)")
    ap.add_argument("--no-results", action="store_true", help="without the templates' tables and graphs")
    ap.add_argument("--title", default="Zeal")
    ap.add_argument("--studies", default="all", help="sample studies to carry as data sources too (default all; e.g. oncology,cardiology; none)")
    ap.add_argument("--no-learn", action="store_true", help="without every table's ARD (Learn ARD computes the four {cards} outputs only)")
    ap.add_argument("--tracker", default="default",
                    help="the team's tracker to carry: a zeal.db or the host's zeal-tracker.json (default: the state directory's database, "
                         "else an empty tracker); none: no tracker")
    a = ap.parse_args(argv)
    ids = [x.strip() for x in a.templates.split(",") if x.strip()] or None
    t0 = time.perf_counter()

    def prog(k, n, tid, s):
        print(f"\r{k}/{n} {tid:<24} {s:5.2f}s", end="", flush=True)

    sts = "all" if a.studies.strip() == "all" else [] if a.studies.strip() in ("", "none") else [x.strip() for x in a.studies.split(",") if x.strip()]
    trk = None if a.tracker.strip().lower() == "none" else a.tracker.strip()
    p = build(a.file, ids=ids, results=not a.no_results, title=a.title, progress=prog, studies=sts, learn=not a.no_learn, tracker=trk)
    print(f"\n{p} ({p.stat().st_size / 1e6:.1f} MB) in {time.perf_counter() - t0:.0f} s")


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
