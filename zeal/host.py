# SPDX-License-Identifier: MIT
"""Zeal's host: the pipeline board and the free canvas, served by Python,
without R or Shiny.

    python -m zeal serve [--port 8765] [--host 127.0.0.1] [--sdtm fixtures/sdtm]

Standard library only (http.server). One process holds the SDTM, the ADSL
built from it (for pipelines that read ADSL as a dataset) and a cache of
block values shared by every page, so an edit re-runs only the blocks it
changes.

Pages
    /              the pipeline board (zeal_board.js)
    /canvas        the free canvas (zeal_editor.js, the block editor)
Static
    /static/zeal/...       zeal/www
API (JSON)
    GET  /api/config       registry (Gen 4's blocks and Zeal's, icons, stages),
                           canvas templates, datasets, study
    POST /api/run          {graph, rev, preview: [node ids], rows}: the canvas
                           status of every block, what each block adds and
                           needs, previews of tables
    POST /api/export       {graph, node}: the node's table as CSV
    POST /api/output       {graph, node}: what the block gives, as HTML (a table,
                           listing, graph as SVG, data preview)
    GET  /api/data         the data source (synthetic study, or the study's
                           files) and its datasets
    POST /api/data/files   {files: [{name, data (base64)}], dry}: the study's
                           own ADaMs (parquet, sas7bdat, xpt, csv, json, xlsx;
                           zeal/tlg/io.py) replace the synthetic ones; dry:
                           the report only
    POST /api/data/path    {path, dry}: the same from a folder or file on this
                           machine
    POST /api/data/reset   back to the synthetic study
    POST /shiny/input      {name, value}: the canvas's Shiny inputs; answers
                           with the messages Shiny would send
                           ([{type, message}]: zeal-data, zeal-graph,
                           zeal-status, zeal-deck, zeal-output (the
                           result pane, the selected block's preview), zeal-code)

Safety: it listens on 127.0.0.1 by default; bodies are JSON, at most 4 MB
(256 MB for the data files); static files are served only from the two
folders. A Zeal block's arguments are read as R literals, never evaluated
(zeal/rlit.py); every other block is R run by Zeal's interpreter
(zeal/tlg/interp.py), which knows only the runtime's pure functions on
data (no files, network, system, eval(parse()) or unbounded loops): nothing
a page sends is executed by Python itself.
"""
from __future__ import annotations

import argparse
import functools
import base64
import hashlib
import html as _html
import json
import logging
import mimetypes
import threading
import time
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pandas as pd

from . import fixtures, graph, inspect, options, pipeline, r_build, registry, templates
from .paths import FIXTURES, WWW

MAX_BODY = 4 << 20
KEEP_DATA = 6  # the data of this many ?data= keys are kept in memory
MAX_UPLOAD = 256 << 20  # the study's ADaM files (base64 in JSON)
VERSION = "0.9.0"


class LRU(OrderedDict):
    """The block cache: at most `size` values, the least recently used go first."""

    def __init__(self, size=400):
        super().__init__()
        self.size = size
        self.lock = threading.Lock()

    def get(self, k, default=None):
        """One locked look-up (a check then a read could race with an eviction)."""
        with self.lock:
            if not OrderedDict.__contains__(self, k):
                return default
            self.move_to_end(k)
            return OrderedDict.__getitem__(self, k)

    def __setitem__(self, k, v):
        with self.lock:
            OrderedDict.__setitem__(self, k, v)
            self.move_to_end(k)
            while len(self) > self.size:
                self.popitem(last=False)


@functools.lru_cache(maxsize=1)
def _registry():
    return registry.registry_client(r_build.registry())


def _sdtm_of(config: dict, sdtm_dir: Path) -> dict:
    """The SDTM behind the data (the ADaM pipelines read them): the committed
    fixtures (bundled), the very draw of a synthetic study, the SDTM files of
    a folder; none for a sample study (its patients are reshaped ADaM data)."""
    if config.get("study"):
        return {}
    src = config["source"]
    if src == "bundled":
        return fixtures.read_sdtm(sdtm_dir)
    if src == "synthetic":
        syn = config["synthetic"]
        args = syn.get("args") or {}
        return fixtures.make_sdtm(syn["seed"], n=syn["N"], **(args.get("ADSL") or {}), **(args.get("ADAE") or {}))
    folder = Path(config.get("data_dir") or config.get("parquet_dir") or "")
    out = {}
    if folder.is_dir():
        from . import ingest
        for f in sorted(folder.iterdir()):
            name = ingest.adam_name_from_data_file(f)
            if f.is_file() and name in SDTM_DOMAINS and f.suffix.lower().lstrip(".") in ingest.adam_data_formats():
                try:
                    out[name] = ingest.read_adam_file(f)
                except Exception:  # noqa: BLE001 - a file that does not read is left out
                    pass
    return out


def _study_info(sdtm: dict, sdtm_dir, adsl, study) -> dict:
    if sdtm_dir is not None and (Path(sdtm_dir) / "manifest.json").exists():
        manifest = json.loads((Path(sdtm_dir) / "manifest.json").read_text())
        return {"id": manifest["study"], "subjects": int((sdtm["DM"]["ARMCD"] != "SCRNFAIL").sum()),
                "screened": int(len(sdtm["DM"])), "cutoff": manifest["cutoff"]}
    sid = (study or {}).get("study_id") or (str(adsl["STUDYID"].iloc[0]) if adsl is not None and len(adsl) and "STUDYID" in adsl else "")
    return {"id": sid, "subjects": int(len(adsl)) if adsl is not None else 0,
            "screened": int(len(sdtm["DM"])) if "DM" in sdtm else None, "cutoff": None,
            "title": (study or {}).get("title")}


SDTM_DOMAINS = {"DM", "SUPPDM", "EX", "DS", "AE", "VS"}


class Zeal:
    """What a page's data hold: datasets (SDTM + ADaM), registry, templates, cache."""

    def deck(self, ns: str) -> dict:
        """The code deck of the canvas's last graph: R v1, R v2.0 ({cards}), SAS, Python."""
        from .codegen import deck as D
        g, res = self.last.get(ns, (None, None))
        if g is None:
            return {"ns": ns, "rev": -1, "cards": []}
        try:
            d = D.deck(g, status=res.status if res else None, python=res.status.get("code_python") if res else None)
        except Exception as e:  # noqa: BLE001
            return {"ns": ns, "rev": g.get("rev", 0), "error": str(e), "cards": []}
        return dict(d, ns=ns, rev=g.get("rev", 0))

    def __init__(self, sdtm_dir: Path = FIXTURES, app_=None, key: str | None = None, sdtm: dict | None = None,
                 warnings: list | None = None):
        """The data of one configuration: the app's own (key None), or the one
        a page chose in the Data dialog (key: its ?data=...)."""
        from . import app as zapp
        t0 = time.perf_counter()
        self.sdtm_dir = Path(sdtm_dir)
        if app_ is None:
            if self.sdtm_dir.resolve() != FIXTURES.resolve():
                options.set(sdtm_dir=str(self.sdtm_dir))
            app_ = zapp.build_app()
        self.app = app_
        self.key = key
        self.sdtm = _sdtm_of(app_.config, self.sdtm_dir) if sdtm is None else sdtm
        self.lock = threading.Lock()
        self.deck_on = {}  # ns -> the code deck is open
        self.last = {}  # ns -> (graph, Result): the canvas's last run (its result pane, previews)
        self.sent = {}  # ns -> the column lists (schemas) the page already has
        self.lang = {}  # ns -> the language of the Code pane (r, ard, sas, python)
        self.adams = dict(app_.data.datasets)
        self.datasets = dict(self.sdtm, **self.adams)
        self.data_version = hashlib.sha1(pipeline.data_signature(app_.config).encode()).hexdigest()[:12]
        self.cache = LRU()
        kind = "study" if app_.config.get("study") else app_.config["source"]
        self.source = {"kind": kind, "label": app_.label, "report": [{"name": "", "file": "", "ok": True, "note": w}
                                                                        for w in (warnings or [])]}
        self.registry = _registry()
        self.templates = templates.templates()
        self.study = _study_info(self.sdtm, self.sdtm_dir if app_.config["source"] == "bundled" and not app_.config.get("study") else None,
                                 self.adams.get("ADSL"), app_.data.meta.get("study"))
        self.ready_s = round(time.perf_counter() - t0, 2)

    def data_info(self):
        from . import data_source
        return {"source": self.source, "datasets": self.dataset_list(), "key": self.key,
                "dialog": data_source.dialog_state(self.app.config, key=self.key)}

    def dataset_list(self):
        out = [{"name": k, "label": self.registry["datasets"].get(k, k), "rows": int(len(v)), "cols": int(v.shape[1])}
               for k, v in self.datasets.items()]
        return out

    # ---- what a block gives, as the page shows it --------------------------------------------------

    def output(self, ns: str, node: str | None, what="result") -> dict:
        from .tlg import run as tlgrun
        g, res = self.last.get(ns, (None, None))
        if res is None:
            return {"ns": ns, "id": what, "html": ""}
        node = node or res.status.get("result")
        st = res.status["nodes"].get(node or "", {})
        if not node or st.get("state") != "ok":
            if st.get("error"):
                return {"ns": ns, "id": what, "node": node,
                        "html": f'<div class="bk-message bk-message-error zl-out-empty" role="alert">{_html.escape(st["error"])}</div>'}
            msg = ("Waiting for the blocks above it: they have a problem." if st.get("state") == "blocked" else
                   "Select a block to see what it gives." if what == "preview" and not node else "Nothing to show yet: run the canvas.")
            return {"ns": ns, "id": what, "html": f'<p class="zl-out-empty">{_html.escape(msg)}</p>', "node": node}
        try:
            body = tlgrun.to_html(res.values[node])
        except Exception as e:  # noqa: BLE001 - shown in the pane
            body = f'<p class="zl-out-empty">This block\'s value could not be shown: {_html.escape(str(e))}</p>'
        from . import export
        return {"ns": ns, "id": what, "html": f'<div class="zl-out zl-out-{st.get("kind")}">{body}</div>', "node": node,
                "kind": st.get("kind"), "formats": export.formats(res.values[node])}

    def ard_output(self, ns: str) -> dict:
        """The Code pane's R v2.0 card, as an ARD: its display table and its
        rows (one per statistic), computed by Zeal's {cards} from the
        canvas's ARD code."""
        from . import ard as zard
        from .codegen import ard as cg
        from .tlg import run as tlgrun
        g, res = self.last.get(ns, (None, None))
        if g is None or not g.get("nodes"):
            return {"ns": ns, "id": "ard", "html": '<p class="zl-out-empty">Nothing to show yet: run the canvas.</p>'}
        try:
            r = zard.ard_run(cg.cards_code(g, status=res.status if res else None), self.datasets)
        except Exception as e:  # noqa: BLE001 - said in the pane
            r = {"error": str(e), "ards": [], "env": {}, "tables": []}
        if r["error"]:
            return {"ns": ns, "id": "ard", "html": f'<div class="bk-message bk-message-error" role="alert">{_html.escape(r["error"])}</div>'}
        a = r["env"].get("ard_result") or (r["env"].get(r["ards"][-1]) if r["ards"] else None)
        if a is None:
            return {"ns": ns, "id": "ard", "html": '<p class="zl-out-empty">This canvas makes no table: no ARD.</p>'}
        tbl = next((r["env"][t] for t in r.get("tables") or [] if t in ("tbl_result", "result")), None)
        flat = zard.ard_flat(a)
        rows = flat.head(500)
        body = "".join("<tr>" + "".join(f"<td>{_html.escape('' if v is None or v != v else str(v))}</td>" for v in rec) + "</tr>"
                       for rec in rows.itertuples(index=False))
        head = "".join(f"<th>{_html.escape(c)}</th>" for c in rows.columns)
        more = f'<p class="zeal-more">{len(flat) - 500} more rows: export the ARD (csv, json, xlsx).</p>' if len(flat) > 500 else ""
        html = (f'<div class="bk-ard-table">{tlgrun.to_html(tbl) if tbl is not None else "<p class=zl-out-empty>No display table for these statistics yet: the ARD holds them all.</p>"}</div>'
                f'<div class="bk-ard-rows"><p class="zeal-more"><b>ard_result</b>: {len(flat)} statistics</p>'
                f'<div class="zeal-df"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>{more}</div>')
        return {"ns": ns, "id": "ard", "html": html, "rows": int(len(flat))}

    # ---- the app's pages (zeal/appframe.py): their data, a table's ARD, a TLG output -------------------
    def app_data(self) -> dict:
        """The data the app's pages are drawn from (the study's data sources, column by column)."""
        if getattr(self, "_app_data", None) is None:
            from . import appframe, templates as tpl
            p = appframe.payload(self.adams, self.app.label, where="the study's data (" + self.app.label + "), all the patients")
            p["canvas"] = {"catalog": [{"id": c["id"], "title": c["title"], "type": c["type"], "topic": c["topic"]} for c in tpl.canvas_catalog()]}
            self._app_data = p
        return self._app_data

    def learn(self, tid: str) -> dict:
        """Learn ARD's inspector: a table's ARD on the study's data."""
        from . import appframe
        key = ("learn", tid)
        hit = self.cache.get(key)
        if hit is None:
            hit = self.cache[key] = dict(appframe.learn_data(tid, self.adams), where="the study's data (" + self.app.label + "), all the patients")
        return hit

    def tlg(self, tid: str) -> dict:
        """A TLG output on the study's data: its code deck and its result (HTML)."""
        from . import offline, templates as tpl
        key = ("tlg", tid)
        hit = self.cache.get(key)
        if hit is None:
            e = next((c for c in tpl.canvas_catalog() if c["id"] == tid), None)
            if e is None:
                raise KeyError(tid)
            entry, out, _ = offline.one_template(e, self.datasets, {}, True)
            hit = self.cache[key] = dict(out, deck=entry["deck"], where=self.app.label)
        return hit

    def config(self):
        return {"version": VERSION, "registry": self.registry, "templates": [
            {k: t[k] for k in ("id", "title", "description", "icon", "lanes", "blocks", "stages", "sources", "graph")}
            | {"featured": bool(t.get("featured"))} for t in self.templates if t.get("board", True)],
            "datasets": self.dataset_list(), "study": self.study}

    def run(self, g: dict, rev: int = 0, preview=(), rows: int = 50):
        _check_graph(g)
        t0 = time.perf_counter()
        res = graph.run(g, self.datasets, rev=rev, cache=self.cache, data_version=self.data_version)
        st = res.status
        st["zeal"]["blocks"] = inspect.describe(g, res)
        st["zeal"]["previews"] = {i: inspect.preview(res.values[i], rows) for i in preview
                                  if isinstance(res.values.get(i), pd.DataFrame)}
        st["zeal"]["seconds"] = round(time.perf_counter() - t0, 3)
        return st, res

    # ---- the canvas's Shiny inputs ---------------------------------------------------------------

    def shiny(self, name: str, value):
        ns, _, what = name.rpartition("-")
        ns = ns + "-" if ns else ""
        if what == "ready":  # a page (re)started: it has no column lists yet
            self.sent[ns] = set()
            return [{"type": "zeal-data", "message": {"ns": ns, "datasets": self.dataset_list()}}]
        if what == "graph":
            from .r.graph import graph_from_json
            g = graph_from_json(value)
            st, res = self.run(g, rev=int(g.get("rev") or 0))
            st.pop("zeal", None)
            self.last[ns] = (g, res)
            out = [{"type": "zeal-status", "message": dict(status_payload(st, self.sent.setdefault(ns, set())), ns=ns)},
                   {"type": "zeal-output", "message": self.output(ns, None)}]
            if self.deck_on.get(ns):
                out.append({"type": "zeal-deck", "message": self.deck(ns)})
            if self.lang.get(ns) == "ard":
                out.append({"type": "zeal-output", "message": self.ard_output(ns)})
            return out
        if what == "lang":
            self.lang[ns] = str(value)
            return [{"type": "zeal-output", "message": self.ard_output(ns)}] if value == "ard" else []
        if what == "selected":
            return [{"type": "zeal-output", "message": self.output(ns, str(value) or None, "preview")}] if value else []
        if what == "deck":
            self.deck_on[ns] = bool(value)
            return [{"type": "zeal-deck", "message": self.deck(ns)}] if value else []
        if what == "template":
            g = templates.graph_of(str(value))
            if g is None:
                return [{"type": "zeal-code-error", "message": {"ns": ns, "error": f"no template {value}"}}]
            return [{"type": "zeal-graph", "message": {"ns": ns, "graph": g, "implicit": {}}}]
        if what == "code":
            # R code pasted into the canvas: its blocks (zeal.r.graph reads R as Gen 4 did)
            from .r.graph import code_graph
            try:
                v = json.loads(value) if isinstance(value, str) else value
                g = code_graph(v["code"], datasets=list(self.datasets))
            except Exception as e:  # noqa: BLE001 - the page shows the message
                return [{"type": "zeal-code-error", "message": {"ns": ns, "error": str(e)}}]
            if g.get("error"):
                return [{"type": "zeal-code-error", "message": {"ns": ns, "error": g["error"]}}]
            if v.get("title"):
                g["title"] = v["title"]
            # source "code": the page closes the dialog or the editor the code came from
            return [{"type": "zeal-graph", "message": {"ns": ns, "graph": g, "implicit": {}, "mode": v.get("mode"), "source": "code"}}]
        if what == "show_code":
            return [{"type": "zeal-code", "message": {"ns": ns}}]
        return []  # deck, lang, selected, ...: nothing to answer


def status_payload(st: dict, sent: set) -> dict:
    """The status for the page: each list of columns (schema) sent once; the
    page keeps those it has (status_payload())."""
    out = dict(st)
    out["schemas"] = {k: v for k, v in (st.get("schemas") or {}).items() if k not in sent}
    sent.update(out["schemas"])
    return out


def _check_graph(g):
    if not isinstance(g, dict) or not isinstance(g.get("nodes"), list):
        raise ValueError("a graph has nodes")
    if len(g["nodes"]) > 500:
        raise ValueError("a graph of more than 500 blocks")


# ---- pages -------------------------------------------------------------------------------------



def color_mode() -> str:
    """The pages' colour mode before the user picks one (option color_mode: light or dark)."""
    m = options.get()["color_mode"]
    if m not in ("light", "dark"):
        raise ValueError(f'Option color_mode must be "light" or "dark", not {m!r}.')
    return m


_TITLES: dict = {}


def _titles() -> dict:
    """Every template's title, by id (the Modules menu's and the Jump bar's)."""
    if not _TITLES:
        _TITLES.update({t["id"]: t["title"] for t in templates.canvas_catalog()})
    return _TITLES


def _page(title: str, body: str, scripts: list[str], styles: list[str], boot: dict, key: str | None = None, tools: str = "") -> str:
    from . import shell
    css = "\n".join(f'<link rel="stylesheet" href="{h}">' for h in styles)
    js = "\n".join(f'<script src="{h}"></script>' for h in scripts)
    cat = [{"id": k, "title": v, "topic": t["topic"]} for t in templates.canvas_catalog() for k, v in [(t["id"], t["title"])]]
    boot = dict(boot, data=key, index=shell.index("host", key, cat))
    boot_json = json.dumps(boot).replace("<", "\\u003c")
    mode = color_mode()
    header = shell.header("host", key, tools=tools, titles=_titles())
    return f"""<!DOCTYPE html>
<html lang="en" data-zl-theme="{mode}" data-bs-theme="{mode}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · Zeal</title>
<link rel="icon" type="image/svg+xml" href="/static/zeal/zeal_mark.svg">
{shell.HEAD_SCRIPT}
<link rel="stylesheet" href="/static/zeal/zeal_tokens.css">
<link rel="stylesheet" href="/static/zeal/zeal_shell.css">
{css}
<link rel="stylesheet" href="/static/zeal/zeal_look.css">
</head>
<body class="zl-body">
{header}
<main class="zl-main" id="zl-main">{body}</main>
<script id="zl-boot" type="application/json">{boot_json}</script>
<script src="/static/zeal/zeal_shell.js"></script>
<script src="/static/zeal/zeal_tools.js"></script>
{js}
</body>
</html>"""


def board_page(z: "Zeal | None" = None) -> str:
    key = z.key if z is not None else None
    return _page("Pipeline board", '<div id="zl-board" class="zl-board-app"></div>',
                 ["/static/zeal/zeal_board.js"], ["/static/zeal/zeal_board.css"], {"page": "board"}, key)


def skeleton(ns: str, cfg: dict) -> str:
    """The canvas skeleton (Gen 4: R's ui_canvas_app(), R/canvas.R), in Python."""
    def pane(name, inner):
        return f'<div class="bk-pane" data-pane="{name}"{"" if name == "result" else " hidden"}>{inner}</div>'

    def out(id_, cls=""):
        return f'<div id="{ns}{id_}" class="shiny-html-output bk-output{cls}"></div>'

    conf = json.dumps(cfg).replace("<", "\\u003c")
    return (f'<div class="bk-app" id="{ns}app" data-ns="{ns}">'
            f'<script type="application/json" class="bk-config">{conf}</script>'
            '<div class="bk-top"></div><div class="bk-body">'
            '<aside class="bk-palette" aria-label="Blocks and templates"></aside>'
            '<div class="bk-stage" tabindex="0" aria-label="Canvas"><div class="bk-boot">Loading the canvas…</div></div>'
            '<section class="bk-panel" aria-label="Result and block settings"><div class="bk-panel-head"></div>'
            + pane("result", out("result"))
            + pane("block", '<div class="bk-inspector"></div>' + out("preview", " bk-preview"))
            + pane("code", '<div class="bk-ard">' + out("ard") + "</div>")
            + "</section></div></div>")


def canvas_config(z: "Zeal") -> dict:
    from . import options as zopt
    ts = templates.canvas_catalog()
    return {"registry": z.registry, "templates": ts, "topics": [templates.TOPIC] + sorted({t["topic"] for t in ts} - {templates.TOPIC}),
            "featured": [t["id"] for t in z.templates if t.get("featured")], "tutorial": False, "flow": True, "height": zopt.canvas_height(),
            "code": {"lang": "Python", "button": "Show Python", "placeholder": "a value, e.g. 45 or c(45, 65)"},
            "regions": templates.regions(), "pipelines": templates.pipeline_cards(), "featured_outputs": templates.FEATURED_OUTPUTS}


TUTORIAL_ICON = ('<svg viewBox="0 0 16 16" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.5" '
                 'stroke-linecap="round" stroke-linejoin="round"><path d="M1.5 6 8 3l6.5 3L8 9z"/>'
                 '<path d="M4 7.3v3.2c0 .9 1.8 2 4 2s4-1.1 4-2V7.3M14.5 6v4"/></svg>')


def canvas_page(z: "Zeal", tutorial: bool = True) -> str:
    """The free canvas; with the Tutorial: a button, and eight lessons on a
    canvas of their own (zeal_tutorial.js), so the user's canvas stays as it is."""
    # the Tutorial button: in the header (it switches the page's view wherever it is)
    btn = ('<button type="button" class="bk-tutorial-btn" data-bk-view="tutorial" data-bk-page="zl-canvas-page" '
           'title="Eight short lessons, on a canvas of their own: your canvas stays as it is">'
           f'<span class="bk-tutorial-ico" aria-hidden="true">{TUTORIAL_ICON}</span><span class="bk-tutorial-label">Tutorial</span>'
           '<span class="bk-tutorial-sub">8 lessons</span></button>') if tutorial else ""
    bar = ""
    tut = ('<div class="bk-view" data-view="tutorial" hidden>' + skeleton("zt-", dict(canvas_config(z), tutorial=True)) + "</div>") if tutorial else ""
    body = ('<div class="bk-page zl-canvas-page" id="zl-canvas-page" data-view="main">' + bar
            + '<div class="bk-view" data-view="main">' + skeleton("zc-", canvas_config(z)) + "</div>" + tut + "</div>")
    return _page("Free canvas", body, ["/static/zeal/zeal_shiny.js", "/static/zeal/zeal_highlight.js", "/static/zeal/zeal_tutorial.js",
                                       "/static/zeal/zeal_editor.js"],
                 ["/static/zeal/zeal_base.css", "/static/zeal/zeal_highlight.css", "/static/zeal/zeal_editor.css", "/static/zeal/zeal_canvas.css"],
                 {"page": "canvas", "ns": "zc-"}, z.key, tools=btn)


def catalog_body(label: str, filters=None, modules=None, key: str | None = None, mode: str = "host") -> str:
    """The TLG Catalog: the classic analyses (each a template, with the population it starts on) and every
    output, by topic; each opens on the canvas (host: /canvas?template=; offline: the page's canvas)."""
    from . import app as zapp
    from . import shell
    from .tlg import library as tlib
    esc = _html.escape
    cat = templates.canvas_catalog()
    by_id = {t["id"]: t for t in cat}
    open_ = lambda tid: shell.link("canvas?template=" + tid, mode, key)  # noqa: E731

    def population(lbl):
        if filters is None:
            return ""
        sl = filters.of(lbl)
        sel = [f"{x.varname} = {', '.join(x.selected)}" for x in sl if x.selected]
        return ('<span class="zl-pop" title="The population this analysis starts on">'
                + esc(" · ".join(sel) if sel else "all subjects") + "</span>")

    def leaf(m):
        if m.kind != "tlg":
            return ""
        t = by_id.get(m.tlg, {})
        return (f'<li class="zl-mod" data-mod="{esc(m.id)}" data-tlg="{esc(m.tlg)}"><a href="{esc(open_(m.tlg))}">'
                f'<b>{esc(m.label)}</b><span class="zl-tid">{esc(m.tlg)}</span></a>'
                f'<small>{esc(t.get("title", ""))}</small>{population(m.label)}</li>')

    def group(g, depth=2):
        kids = "".join(group(c, depth + 1) if isinstance(c, zapp.Group) else leaf(c) for c in g.children)
        return f'<li class="zl-grp"><h{depth}>{esc(g.label)}</h{depth}><ul>{kids}</ul></li>'
    if modules is None:
        modules = zapp.modules()
        filters = zapp.filters(modules) if filters is None else filters
    classic = "".join(group(c) for c in modules.children if isinstance(c, zapp.Group))
    from . import ard as zard
    chips = {t["id"]: zard.chip(zard.coverage(t)) + zard.ready_badge(t) for t in tlib.templates() if t["type"] == "Table"}
    topics: dict = {tp: [] for tp in [templates.TOPIC] + tlib.topics()}  # Zeal's, then the catalog's order
    for t in cat:
        topics.setdefault(t["topic"], []).append(t)
    topics = {k: v for k, v in topics.items() if v}
    tlg = "".join(
        f'<section class="zl-topic"><h3>{esc(tp)} <small>{len(ts)}</small></h3><ul>' + "".join(
            f'<li data-tlg="{esc(t["id"])}" data-search="{esc((t["id"] + " " + t["title"]).lower())}">'
            f'<a href="{esc(open_(t["id"]))}"><span class="zl-tid">{esc(t["id"])}</span> {esc(t["title"])}</a>'
            f'{chips.get(t["id"], "")}</li>'
            for t in ts) + "</ul></section>" for tp, ts in topics.items())
    return (f'<div class="zl-catalog" id="zl-catalog"><div class="zl-catalog-head"><h1>TLG Catalog</h1>'
            f'<p>{len(cat)} outputs on <b>{esc(label)}</b>. Each opens on the canvas as blocks you can change; its code in Python, R and SAS.</p>'
            '<input type="search" class="zl-input" id="zl-catalog-q" placeholder="Find an output: AET02, adverse events, Kaplan\u2026" aria-label="Find an output"></div>'
            f'<div class="zl-catalog-cols"><nav class="zl-classic" aria-label="The classic analyses"><ul>{classic}</ul></nav>'
            f'<div class="zl-tlg" aria-label="Every output, by topic">{tlg}</div></div></div>')


def catalog_page(z: "Zeal") -> str:
    """The app's modules: the TLG Catalog (every template, by topic) and the
    classic safety and efficacy analyses (each a template, with the
    population it starts on); each opens on the canvas."""
    a = z.app
    body = catalog_body(a.label, a.filters, a.modules, z.key, "host")
    return _page("TLG Catalog", body, ["/static/zeal/zeal_catalog.js"], [], {"page": "catalog"}, z.key)


def app_page(z: "Zeal") -> str:
    """The app's pages drawn in the browser (zeal/appframe.py): Learn ARD, Why ARD, the Visualizations, the
    Data Table, the Variable Browser, the exploratory modules, each TLG module's page, the report. Their data:
    /api/app/data; a table's ARD (Learn ARD): /api/app/learn; a TLG output's code and result: /api/app/tlg."""
    from . import appframe
    body = f'<div class="za-app" id="za-app">{appframe.panes("host", datasets=z.adams)}</div>'
    return _page("Zeal", body,
                 ["/static/zeal/zeal_highlight.js", "/static/zeal/zeal_engine.js", "/static/zeal/zeal_pages.js", "/static/zeal/zeal_app.js",
                  "/static/zeal/zeal_apphost.js"],
                 ["/static/zeal/zeal_base.css", "/static/zeal/zeal_highlight.css", "/static/zeal/zeal_canvas.css", "/static/zeal/zeal_app.css"],
                 {"page": "app", "route": "learn-ard"}, z.key)


def plugin_page(name: str, z: "Zeal | None" = None) -> str:
    """Host shell page embedding one of the mounted Zeal Suite plugins (/sdtm, /diff, /protocols)."""
    from urllib.parse import urlencode
    from . import plugins

    meta = plugins.PLUGINS[name]
    key = z.key if z is not None else None
    src = meta["internal"] + "/"
    if key and name == "diff":
        src += "?" + urlencode({"data": key})
    body = f'<div class="zl-plugin-wrap"><iframe class="zl-plugin-frame" src="{src}" title="{meta["title"]}"></iframe></div>'
    return _page(meta["title"], body, [], [], {"page": name}, key)


# ---- the host: the app's own data, and those pages chose ------------------------------------------------


class Host:
    """Every page gets the data of its address: the app's own (no ?data=), or
    those chosen in the Data dialog (?data=<key>, zeal.data_source)."""

    def __init__(self, sdtm_dir: Path = FIXTURES):
        from . import app as zapp
        from . import plugins
        self.sdtm_dir = Path(sdtm_dir)
        self.default = Zeal(self.sdtm_dir)
        self.by_key: dict = {}
        self.lock = threading.Lock()
        self.suite = plugins.SuiteManager(self)
        self.pages = {name: zapp.fast_ui(self._render(name), self._known) for name in ("board", "canvas", "catalog", "app")}

    @property
    def ready_s(self):
        return self.default.ready_s

    def _known(self, key):
        from . import data_source
        return data_source.data_entry(key)

    def _render(self, name):
        def render(request):
            z, _lost = self.zeal(request.get("data"))
            return {"board": board_page, "canvas": canvas_page, "catalog": catalog_page, "app": app_page}[name](z)
        return render

    def zeal(self, key: str | None):
        """(the Zeal of the key, lost): lost when the key is not known (the host restarted)."""
        from . import data_source
        if not key:
            return self.default, False
        with self.lock:
            if key in self.by_key:
                return self.by_key[key], False
        entry = data_source.data_entry(key)

        def build(config):
            a = data_source.data_build(config)
            return Zeal(self.sdtm_dir, app_=a, key=key, warnings=(entry or {}).get("warnings"))
        chosen = data_source.data_app(key, self.default, build)
        if chosen.key:
            with self.lock:
                self.by_key[key] = chosen.app
                while len(self.by_key) > KEEP_DATA:  # the oldest data go (built again if asked for)
                    self.by_key.pop(next(iter(self.by_key)))
        return chosen.app, chosen.lost

    def page(self, name: str, query: str) -> str:
        from urllib.parse import parse_qs
        params = parse_qs(query)
        key = (params.get("data") or [None])[0]
        return self.pages[name]({"QUERY_STRING": query, "data": key})

    def choose(self, kind: str, inp: dict) -> dict:
        """The Data dialog's choice: load, check, pre-process, build; then its key."""
        from . import data_source
        cfg = data_source.config_from_input(kind, inp)
        res = data_source.data_prepare(cfg)
        z, _ = self.zeal(res["key"])
        return dict(z.data_info(), key=res["key"], warnings=res["warnings"])


# ---- HTTP ----------------------------------------------------------------------------------------


def make_handler(H: "Host | Zeal"):
    if isinstance(H, Zeal):  # one data set only (tests, embedding)
        z0 = H
        H = Host.__new__(Host)
        H.default, H.by_key, H.lock, H.sdtm_dir = z0, {}, threading.Lock(), z0.sdtm_dir
        from . import app as zapp
        from . import plugins
        H.suite = plugins.SuiteManager(H)
        H.pages = {name: zapp.fast_ui(H._render(name), H._known) for name in ("board", "canvas", "catalog", "app")}
    elif not hasattr(H, "suite"):
        from . import plugins
        H.suite = plugins.SuiteManager(H)

    class Handler(BaseHTTPRequestHandler):
        server_version = f"Zeal/{VERSION}"

        def log_message(self, fmt, *args):  # quiet: errors only
            if self.command == "POST" and int(getattr(self, "_status", 200)) >= 400:
                super().log_message(fmt, *args)

        def _send(self, status, body: bytes, ctype: str, extra=None):
            self._status = status
            extra = dict(extra or {})
            # large answers (the app's data, pages) compressed when the browser takes it
            if len(body) > 65536 and "gzip" in (self.headers.get("Accept-Encoding") or "") and "Content-Encoding" not in extra:
                import gzip
                body = gzip.compress(body, 5)
                extra["Content-Encoding"] = "gzip"
                extra["Vary"] = "Accept-Encoding"
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            try:
                self.end_headers()
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                # the page went away (a reload, a newer run): nothing to answer to
                self.close_connection = True

        def _json(self, obj, status=200):
            self._send(status, json.dumps(obj, default=str, allow_nan=False).encode(), "application/json; charset=utf-8")

        def _static(self, root: Path, rel: str):
            p = (root / rel).resolve()
            if not str(p).startswith(str(root.resolve()) + "/") or not p.is_file():
                return self._json({"error": "not found"}, 404)
            ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
            if p.suffix == ".woff2":
                ctype = "font/woff2"
            if ctype.startswith("text/") or ctype in ("application/javascript", "image/svg+xml", "application/json"):
                ctype += "; charset=utf-8"
            self._send(200, p.read_bytes(), ctype)

        def _zeal(self):
            from urllib.parse import parse_qs
            key = (parse_qs(urlparse(self.path).query).get("data") or [None])[0]
            return H.zeal(key)[0]

        # ---- the team: sessions, access, roles (zeal/accounts.py, zeal/team.py) ----
        def _store(self):
            from . import accounts
            return accounts.store()

        def _token(self):
            from http.cookies import CookieError, SimpleCookie
            from . import accounts
            c = SimpleCookie()
            try:
                c.load(self.headers.get("Cookie") or "")
            except CookieError:
                return None
            m = c.get(accounts.COOKIE)
            return m.value if m else None

        def _user(self):
            from . import accounts
            if not hasattr(self, "_u"):
                self._u = accounts.session_user(self._store(), self._token())
            return self._u

        def _redirect(self, where: str, extra=None):
            self._send(302, b"", "text/plain; charset=utf-8", dict({"Location": where}, **(extra or {})))

        def _gate(self, path: str) -> bool:
            """Answered already (a redirect to /login, 401) when the page needs a session it does not have."""
            from urllib.parse import quote
            from . import accounts
            s = self._store()
            if not accounts.needs_session(s, path):
                return False
            u = self._user()
            if u is None:
                if path.startswith(("/api/", "/shiny/", "/_plugins/")):
                    self._json({"error": "Log in first.", "login": "/login"}, 401)
                else:
                    self._redirect("/login?next=" + quote(self.path, safe="/?=&"))
                return True
            if u["must_change"] and path.startswith(("/api/tracker", "/api/dashboard", "/api/admin", "/api/data")):
                self._json({"error": "Choose your own password first (a temporary one opens nothing else).", "account": "/account?first=1"}, 403)
                return True
            if u["must_change"] and not path.startswith(("/api/", "/shiny/")) and path not in ("/account", "/logout"):
                self._redirect("/account?first=1")
                return True
            return False

        def _team(self, method: str, path: str, body=None) -> bool:
            """The team's pages and API; True when answered."""
            from urllib.parse import parse_qs
            from . import accounts, team
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            s = self._store()
            if method == "GET" and path in team.PAGES:
                st, html_, hdrs = team.page(path, q, self._user(), s, q.get("data"))
                self._send(st, html_.encode(), "text/html; charset=utf-8", hdrs)
                return True
            if method == "GET" and path == "/logout":
                accounts.logout(s, self._token())
                self._redirect("/login", {"Set-Cookie": team.clear_cookie()})
                return True
            if not team.is_team_api(path):
                return False
            if method == "POST" and self.headers.get("X-Zeal") != "1":
                self._json({"error": "This request needs the header X-Zeal: 1 (Zeal's pages send it)."}, 403)
                return True
            st, ans, hdrs = team.api(method, path, q, body or {}, self._user(), s, self.client_address[0], self._token())
            if isinstance(ans, tuple):
                self._send(st, ans[0], ans[1], hdrs)
            else:
                self._send(st, team.json_body(ans), "application/json; charset=utf-8", hdrs)
            return True

        def _plugin_route(self, path: str):
            """Match /_plugins/<name>[/...] or /<name>/api[/...] -> (name, script_name, path_info)."""
            from . import plugins
            for name in plugins.PLUGINS:
                internal = f"/_plugins/{name}"
                if path == internal or path.startswith(internal + "/"):
                    rest = path[len(internal):] or "/"
                    return name, internal, rest
                api_prefix = f"/{name}/api"
                if path == api_prefix or path.startswith(api_prefix + "/"):
                    rest = path[len(f"/{name}"):]
                    return name, f"/{name}", rest
            return None

        def _dispatch_plugin(self, method: str) -> bool:
            u = urlparse(self.path)
            matched = self._plugin_route(u.path)
            if not matched:
                return False
            name, script_name, path_info = matched
            if self._gate(u.path):
                return True
            if method in ("POST", "PUT", "PATCH", "DELETE"):
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    self._json({"error": "invalid Content-Length"}, 400)
                    return True
                if n < 0 or n > MAX_UPLOAD:
                    self._json({"error": "request too large"}, 413 if n > MAX_UPLOAD else 400)
                    return True
                body = self.rfile.read(n) if n > 0 else b""
            else:
                body = b""
            from . import wsgi_bridge
            extra = {
                "zeal.user": self._user(),
                "zeal.active": self._zeal(),
                "zeal.trusted": True,
            }
            wsgi_bridge.run_wsgi(
                self,
                H.suite.get(name),
                method=method,
                script_name=script_name,
                path_info=path_info,
                body=body,
                extra_environ=extra,
            )
            return True

        def do_HEAD(self):
            if self._dispatch_plugin("HEAD"):
                return
            self._json({"error": "method not allowed"}, 405)

        def do_PUT(self):
            if self._dispatch_plugin("PUT"):
                return
            self._json({"error": "method not allowed"}, 405)

        def do_PATCH(self):
            if self._dispatch_plugin("PATCH"):
                return
            self._json({"error": "method not allowed"}, 405)

        def do_DELETE(self):
            if self._dispatch_plugin("DELETE"):
                return
            self._json({"error": "method not allowed"}, 405)

        def do_GET(self):
            u = urlparse(self.path)
            path = u.path
            if self._dispatch_plugin("GET"):
                return
            if self._gate(path):
                return
            if self._team("GET", path):
                return
            if path in ("/sdtm", "/sdtm/"):
                return self._send(200, plugin_page("sdtm", self._zeal()).encode(), "text/html; charset=utf-8")
            if path in ("/diff", "/diff/"):
                return self._send(200, plugin_page("diff", self._zeal()).encode(), "text/html; charset=utf-8")
            if path in ("/protocols", "/protocols/"):
                return self._send(200, plugin_page("protocols", self._zeal()).encode(), "text/html; charset=utf-8")
            if path in ("/", "/board"):
                return self._send(200, H.page("board", u.query).encode(), "text/html; charset=utf-8")
            if path == "/canvas":
                return self._send(200, H.page("canvas", u.query).encode(), "text/html; charset=utf-8")
            if path == "/catalog":
                return self._send(200, H.page("catalog", u.query).encode(), "text/html; charset=utf-8")
            if path == "/app":
                return self._send(200, H.page("app", u.query).encode(), "text/html; charset=utf-8")
            if path.startswith("/api/app/"):
                from urllib.parse import parse_qs
                q = parse_qs(u.query)
                z = self._zeal()
                try:
                    if path == "/api/app/data":
                        return self._json(z.app_data())
                    if path == "/api/app/learn":
                        return self._json(z.learn((q.get("id") or [""])[0]))
                    if path == "/api/app/tlg":
                        return self._json(z.tlg((q.get("id") or [""])[0]))
                except KeyError as err:
                    return self._json({"error": f"unknown: {err}"}, 404)
                except Exception as err:  # noqa: BLE001 - the page says so
                    logging.getLogger("zeal.host").exception("app data")
                    return self._json({"error": str(err)}, 500)
            if path == "/api/config":
                from urllib.parse import parse_qs
                z, lost = H.zeal((parse_qs(u.query).get("data") or [None])[0])
                return self._json(dict(z.config(), lost=lost, label=z.app.label))
            if path == "/api/data":
                return self._json(self._zeal().data_info())
            if path == "/api/health":
                z = self._zeal()
                return self._json({"ok": True, "version": VERSION, "ready_s": z.ready_s, "cache": len(z.cache)})
            if path.startswith("/static/zeal/"):
                return self._static(WWW, path[len("/static/zeal/"):])
            return self._json({"error": "not found"}, 404)

        def do_POST(self):
            path = urlparse(self.path).path
            if self._dispatch_plugin("POST"):
                return
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = -1
            if n < 0:
                self.close_connection = True
                return self._json({"error": "a request says its length (Content-Length)"}, 400)
            if n > (MAX_UPLOAD if path in ("/api/data/files", "/api/data/source", "/api/tracker/import", "/api/tracker/sync") else MAX_BODY):
                self.close_connection = True
                return self._json({"error": "request too large"}, 413)
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except (ValueError, RecursionError):  # not JSON, not UTF-8, nested beyond reason
                return self._json({"error": "not JSON"}, 400)
            if not isinstance(body, dict):
                return self._json({"error": "a request is a JSON object"}, 400)
            if self._gate(path):
                return
            if self._team("POST", path, body):
                return
            # loading other data (the Data dialog) needs a role that may (not a viewer)
            if path.startswith("/api/data/"):
                from . import accounts
                s = self._store()
                if accounts.count(s) and not accounts.can(self._user(), "data", s):
                    return self._json({"error": "Your role cannot load other data."}, 403)
            try:
                z = self._zeal()
                if path == "/api/run":
                    st, _ = z.run(body.get("graph"), rev=int(body.get("rev", 0)), preview=body.get("preview") or [],
                                  rows=min(int(body.get("rows", 50)), 500))
                    return self._json(st)
                if path == "/api/export":
                    from . import export
                    data, ctype, fname = export.export(z, body)
                    return self._send(200, data, ctype, {"Content-Disposition": f'attachment; filename="{fname}"'})
                if path == "/api/data/source":
                    inp = dict(body.get("input") or {})
                    if inp.get("files"):
                        inp["files"] = [(f["name"], base64.b64decode(f["data"])) for f in inp["files"]]
                    return self._json(H.choose(str(body.get("kind") or ""), inp))
                if path == "/api/data/files":
                    from .tlg import io as tio
                    files = [(f["name"], base64.b64decode(f["data"])) for f in body.get("files") or []]
                    if body.get("dry"):
                        return self._json({"report": tio.read_files(files).report})
                    return self._json(H.choose("upload", {"files": files}))
                if path == "/api/data/path":
                    from .tlg import io as tio
                    if body.get("dry"):
                        try:
                            return self._json({"report": tio.read_adams(str(body.get("path") or "")).report})
                        except tio.ReadError as e:
                            return self._json({"error": str(e)}, 400)
                    return self._json(H.choose("folder", {"dir": str(body.get("path") or "")}))
                if path == "/api/data/reset":
                    return self._json(dict(H.default.data_info(), key=None))
                if path == "/api/sdtm/send-to-zeal":
                    if self.headers.get("X-Zeal") != "1":
                        return self._json({"error": "This request needs the header X-Zeal: 1."}, 403)
                    from . import accounts, plugins
                    s = self._store()
                    if accounts.count(s) and not accounts.can(self._user(), "data", s):
                        return self._json({"error": "Your role cannot load other data."}, 403)
                    return self._json(plugins.load_sdtm_into_host(H, H.suite.sdtm_state(), body.get("domains")))
                if path == "/api/diff/zeal-qc":
                    if self.headers.get("X-Zeal") != "1":
                        return self._json({"error": "This request needs the header X-Zeal: 1."}, 403)
                    from . import plugins
                    return self._json(plugins.compare_zeal_qc(z, body))
                if path == "/api/output":
                    st, res = z.run(body.get("graph"))
                    z.last["api"] = (body.get("graph"), res)
                    return self._json(z.output("api", body.get("node")))
                if path == "/shiny/input":
                    return self._json({"messages": z.shiny(str(body.get("name", "")), body.get("value"))})
            except (ValueError, TypeError, KeyError) as e:
                return self._json({"error": str(e).strip("'\"")}, 400)
            except Exception as e:  # noqa: BLE001 - said to the page, the host goes on
                status = 400 if path.startswith("/api/data/") else 500
                return self._json({"error": f"{type(e).__name__}: {e}"}, status)
            return self._json({"error": "not found"}, 404)

    return Handler


class TLSServer(ThreadingHTTPServer):
    """HTTPS: the TLS handshake of each connection in its own thread (a client that never speaks blocks
    nobody), with a deadline."""

    def __init__(self, addr, handler, context, handshake_timeout=20.0):
        self.tls, self.handshake_timeout = context, handshake_timeout
        super().__init__(addr, handler)

    def finish_request(self, request, client_address):
        import ssl
        request.settimeout(self.handshake_timeout)
        try:
            tls = self.tls.wrap_socket(request, server_side=True)
        except (ssl.SSLError, OSError):
            return
        try:
            tls.settimeout(None)
            self.RequestHandlerClass(tls, client_address, self)
        finally:
            try:
                tls.close()
            except OSError:
                pass


def serve(host="127.0.0.1", port=8765, sdtm=FIXTURES, ready=None, certfile=None, keyfile=None):
    """Zeal's host; with `certfile` (and `keyfile`, if the certificate file has no key): HTTPS, the session
    cookie marked Secure."""
    H = Host(Path(sdtm))
    if certfile:
        import os
        import ssl
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(certfile, keyfile)
        httpd = TLSServer((host, port), make_handler(H), ctx)
        os.environ["ZEAL_COOKIE_SECURE"] = "1"
    else:
        httpd = ThreadingHTTPServer((host, port), make_handler(H))
    httpd.daemon_threads = True
    httpd.zeal_host = H
    if ready:
        ready(httpd)
    return httpd


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m zeal serve", description="Zeal's host: the pipeline board, the canvas and the TLG Catalog, no R")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--sdtm", default=str(FIXTURES), help="folder of SDTM CSV files with a manifest.json (the bundled study)")
    ap.add_argument("--source", choices=["bundled", "synthetic", "parquet", "files"], help="the data the app starts with (option data_source)")
    ap.add_argument("--study", help="a sample study: oncology, cardiology, neurology, immunology, infectious_disease, metabolic")
    ap.add_argument("--data-dir", help="the folder of the files source")
    ap.add_argument("--cert", help="HTTPS: the certificate (PEM; with its key, or give --key)")
    ap.add_argument("--key", help="HTTPS: the private key of --cert (PEM)")
    a = ap.parse_args(argv)
    if a.source:
        options.set(data_source=a.source)
    if a.study:
        options.set(study=a.study)
    if a.data_dir:
        options.set(data_dir=a.data_dir)
    httpd = serve(a.host, a.port, a.sdtm, certfile=a.cert, keyfile=a.key)
    scheme = "https" if a.cert else "http"
    print(f"Zeal {VERSION}: {scheme}://{a.host}:{httpd.server_address[1]}/  (pipeline board)  /canvas  /catalog  /app (Learn ARD, Why ARD, Visualizations, modules)", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
