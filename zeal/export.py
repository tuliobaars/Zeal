# SPDX-License-Identifier: MIT
"""Every output, exported: what a block gives, in the formats it can take,
and the whole canvas as one zip.

    tables, listings   txt (the layout, as the console prints it), html, csv,
                       xlsx, json, rtf (a Word-ready table)
    data, ARDs         csv, xlsx, json, html, txt, parquet
    graphs             svg, png, pdf
    code               py, R, sas (the canvas as a script), json (the graph)
    everything         zip: every block that gives a table, listing, graph or
                       data in its main formats, the code, the graph and an
                       index.html that shows it all

``formats(value)`` says which formats a value takes; ``export(zeal, body)``
is the host's POST /api/export: {graph, node, format, name, all}.
"""
from __future__ import annotations

import html as _html
import io
import json
import re
import zipfile

import pandas as pd

TABLE_FORMATS = ["txt", "html", "csv", "xlsx", "json", "rtf"]
DATA_FORMATS = ["csv", "xlsx", "json", "html", "txt", "parquet"]
PLOT_FORMATS = ["svg", "png", "pdf"]
CODE_FORMATS = {"py": "code_python", "R": "code", "sas": "code_sas"}
CTYPES = {"txt": "text/plain; charset=utf-8", "html": "text/html; charset=utf-8", "csv": "text/csv; charset=utf-8",
          "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "json": "application/json; charset=utf-8",
          "rtf": "application/rtf", "svg": "image/svg+xml", "png": "image/png", "pdf": "application/pdf",
          "parquet": "application/vnd.apache.parquet", "py": "text/x-python; charset=utf-8", "R": "text/plain; charset=utf-8",
          "sas": "text/plain; charset=utf-8", "zip": "application/zip"}


class ExportError(ValueError):
    pass


def _mods():
    from .tlg import listings as L
    from .tlg import plots as P
    from .tlg import rtables as RT
    from .tlg.frame import DF
    from .tlg.lib import gtsummary as GT
    from .tlg.lib.cards import ARD
    return RT, GT, L, P, DF, ARD


def kind(v) -> str:
    RT, GT, L, P, DF, ARD = _mods()
    if isinstance(v, (RT.Table, GT.GTable)):
        return "table"
    if isinstance(v, L.Listing):
        return "listing"
    if isinstance(v, P.Plot):
        return "plot"
    if isinstance(v, (pd.DataFrame, DF, ARD)):
        return "data"
    return "value"


def formats(v) -> list[str]:
    return {"table": TABLE_FORMATS, "listing": TABLE_FORMATS, "plot": PLOT_FORMATS, "data": DATA_FORMATS}.get(kind(v), [])


def _pandas(v) -> pd.DataFrame:
    RT, GT, L, P, DF, ARD = _mods()
    if isinstance(v, pd.DataFrame):
        return v
    if isinstance(v, ARD):
        d = v.as_data_frame().to_pandas()
        return d.drop(columns=[c for c in d.columns if c == "..ard_row.."])
    return v.to_pandas()


# ---- tables and listings as a grid: title, header rows, body rows, footers -----------------------------

def grid(v) -> dict:
    """{title, subtitles, header: [[text]], rows: [{label, indent, cells}], footers}."""
    RT, GT, L, P, DF, ARD = _mods()
    if isinstance(v, RT.Table):
        head = []
        rows_, counts = v.header()
        for row in rows_:
            cells = []
            for lab, span in row:
                cells += [lab] + [""] * (int(span) - 1)
            head.append([""] + cells)
        if not head:
            head = [[""] + [" ".join(c.labels) for c in v.cols]]
        if counts:
            head.append([""] + list(counts))
        if v.topleft:
            head[-1][0] = "\n".join(v.topleft)
        rows = [{"label": r["label"], "indent": r["indent"], "cells": list(r["cells"]), "kind": r["kind"]} for r in v.to_rows()]
        return {"title": v.title, "subtitles": list(v.subtitles), "header": head, "rows": rows,
                "footers": list(v.main_footer) + list(v.prov_footer)}
    if isinstance(v, GT.GTable):
        head = [[GT.md(lab) for _, lab in v.columns]]
        rows = [{"label": r["label"], "indent": r["indent"], "cells": r["cells"], "kind": r["kind"]} for r in v.to_rows()]
        return {"title": "", "subtitles": [], "header": head, "rows": rows, "footers": [GT.md(f) for f in v.footnotes]}
    if isinstance(v, L.Listing):
        heads = v.headers()
        rows = [{"label": r[0] if r else "", "indent": 0, "cells": list(r[1:]), "kind": "data"} for r in v.rows(blank_keys=False)]
        return {"title": v.title, "subtitles": list(v.subtitles), "header": [heads], "rows": rows, "footers": list(v.main_footer)}
    raise ExportError(f"not a table: {type(v).__name__}")


def _flat(g: dict) -> pd.DataFrame:
    """The grid as a data frame: the first header row's labels (made unique) as columns."""
    head = g["header"][0] if g["header"] else []
    n = max([len(r["cells"]) + 1 for r in g["rows"]] + [len(head)])
    names, seen = [], {}
    for j in range(n):
        lab = (head[j] if j < len(head) else "") or ("" if j else "label")
        if j and len(g["header"]) > 1:
            lab = " ".join(x for x in (lab, g["header"][-1][j] if j < len(g["header"][-1]) else "") if x).strip()
        lab = lab or f"col{j}"
        seen[lab] = seen.get(lab, 0) + 1
        names.append(lab if seen[lab] == 1 else f"{lab} ({seen[lab]})")
    body = [["  " * r["indent"] + r["label"]] + list(r["cells"]) + [""] * (n - 1 - len(r["cells"])) for r in g["rows"]]
    return pd.DataFrame(body, columns=names)


def _rtf_escape(s: str) -> str:
    out = []
    for ch in str(s):
        if ch in "\\{}":
            out.append("\\" + ch)
        elif ch == "\n":
            out.append("\\line ")
        elif ord(ch) > 127:
            out.append(f"\\u{ord(ch) if ord(ch) < 32768 else ord(ch) - 65536}?")
        else:
            out.append(ch)
    return "".join(out)


def rtf(g: dict) -> bytes:
    """The table as RTF: a title, a header and body as table rows (label
    column left, the others centred), the footers; opens in Word."""
    ncol = max([len(r) for r in g["header"]] + [len(r["cells"]) + 1 for r in g["rows"]] + [1])
    first, other = 3600, max(900, int((9360 - 3600) / max(1, ncol - 1)))
    edges = [first + other * j for j in range(ncol)]

    def row(cells, bold=False, bottom=False):
        defs = "".join((r"\clbrdrb\brdrs\brdrw10" if bottom else "") + rf"\cellx{e}" for e in edges)
        body = "".join(("\\ql " if j == 0 else "\\qc ") + (r"{\b " if bold else "{") + _rtf_escape(c) + r"}\cell " for j, c in enumerate(cells))
        return r"\trowd\trgaph80" + defs + r"\pard\intbl " + body + r"\row" + "\n"
    parts = [r"{\rtf1\ansi\ansicpg1252\deff0{\fonttbl{\f0\fmodern Courier New;}}\f0\fs18" + "\n"]
    for t in [g.get("title")] + list(g.get("subtitles") or []):
        if t:
            parts.append(r"\pard\qc{\b " + _rtf_escape(t) + r"}\par" + "\n")
    for i, h in enumerate(g["header"]):
        parts.append(row(list(h) + [""] * (ncol - len(h)), bold=True, bottom=i == len(g["header"]) - 1))
    for r in g["rows"]:
        cells = ["   " * r["indent"] + r["label"]] + list(r["cells"])
        parts.append(row(cells + [""] * (ncol - len(cells)), bold=r.get("kind") == "label"))
    for f in g.get("footers") or []:
        parts.append(r"\pard\ql{\fs16 " + _rtf_escape(f) + r"}\par" + "\n")
    parts.append("}")
    return "".join(parts).encode("latin-1", "replace")


def _xlsx(df: pd.DataFrame, sheet="output", title_lines=()) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        out = df.copy()
        for c in out.columns:
            if isinstance(out[c].dtype, pd.CategoricalDtype):
                out[c] = out[c].astype(object)
            if pd.api.types.is_datetime64_any_dtype(out[c]) and getattr(out[c].dt, "tz", None) is not None:
                out[c] = out[c].dt.tz_localize(None)
        start = len(title_lines) + (1 if title_lines else 0)
        out.to_excel(w, sheet_name=sheet[:31], index=False, startrow=start)
        if title_lines:
            ws = w.sheets[sheet[:31]]
            for i, t in enumerate(title_lines):
                ws.cell(row=i + 1, column=1, value=t)
    return buf.getvalue()


def _page(title: str, body: str) -> str:
    return ("<!DOCTYPE html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>" + _html.escape(title) + "</title>"
            "<style>body{font:14px/1.45 Lexend,system-ui,sans-serif;color:#141D18;margin:24px}"
            "table{border-collapse:collapse;font:12.5px/1.45 'IBM Plex Mono',monospace}th,td{padding:.15rem .6rem}"
            "thead th{border-bottom:1px solid #AEB7B2}td:first-child{text-align:left;white-space:pre}"
            "caption{text-align:left;font-weight:600}h2{color:#22563E}</style></head><body>" + body + "</body></html>")


def render(v, fmt: str) -> bytes:
    """One value in one format."""
    from .tlg import plots as P
    from .tlg import run as tlgrun
    k = kind(v)
    if fmt not in formats(v):
        raise ExportError(f"a {k} cannot be exported as {fmt} (it can be: {', '.join(formats(v)) or 'nothing'})")
    if k == "plot":
        if fmt == "svg":
            return P.render(v).encode("utf-8")
        if fmt == "png":
            return P.render_png(v)
        import unittest.mock as _m

        def fig_pdf(fig):
            buf = io.BytesIO()
            fig.savefig(buf, format="pdf", bbox_inches="tight")
            P._mpl().close(fig)
            return buf.getvalue()
        with _m.patch.object(P, "fig_svg", fig_pdf):
            return v.render_svg(8.0, 5.0)
    if k == "data":
        df = _pandas(v)
        if fmt == "csv":
            return df.to_csv(index=False, date_format="%Y-%m-%dT%H:%M:%S").encode("utf-8")
        if fmt == "xlsx":
            return _xlsx(df, "data")
        if fmt == "json":
            labels = dict(getattr(df, "attrs", {}).get("labels") or {})
            return json.dumps({"labels": labels, "data": json.loads(df.to_json(orient="records", date_format="iso"))},
                              ensure_ascii=False).encode("utf-8")
        if fmt == "html":
            return _page("data", tlgrun.to_html(v, rows=len(df))).encode("utf-8")
        if fmt == "txt":
            return df.to_string(index=False).encode("utf-8")
        buf = io.BytesIO()
        from .tlg import io as zio
        zio.write_parquet(df, buf)
        return buf.getvalue()
    g = grid(v)
    if fmt == "txt":
        return tlgrun.to_text(v).encode("utf-8")
    if fmt == "html":
        return _page(g.get("title") or "output", tlgrun.to_html(v, rows=100000)).encode("utf-8")
    if fmt == "rtf":
        return rtf(g)
    df = _flat(g)
    if fmt == "csv":
        return df.to_csv(index=False).encode("utf-8")
    if fmt == "xlsx":
        return _xlsx(df, "table", [t for t in [g.get("title")] + list(g.get("subtitles") or []) if t])
    return json.dumps(g, ensure_ascii=False, default=str).encode("utf-8")


def _safe(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name or "output").strip("_") or "output"


def export(z, body: dict):
    """POST /api/export: (bytes, content type, file name)."""
    g = body.get("graph")
    fmt = str(body.get("format") or "csv")
    name = _safe(str(body.get("name") or (g or {}).get("template") or "output"))
    st, res = z.run(g)
    if body.get("all") or fmt == "zip":
        return zip_all(g, st, res, name), CTYPES["zip"], f"{name}.zip"
    if fmt in CODE_FORMATS:
        code = st.get(CODE_FORMATS[fmt]) or ""
        if not code:
            raise ExportError(f"no {fmt} code for this canvas")
        return code.encode("utf-8"), CTYPES[fmt], f"{name}.{fmt}"
    if fmt == "graph":
        return json.dumps(g, indent=1).encode("utf-8"), CTYPES["json"], f"{name}.zeal.json"
    node = body.get("node") or st.get("result")
    if node not in res.values:
        raise ExportError("that block gives nothing (yet): run the canvas first")
    v = res.values[node]
    return render(v, fmt), CTYPES[fmt], f"{name}.{fmt}"


MAIN = {"table": ["txt", "html", "rtf", "csv", "xlsx"], "listing": ["txt", "html", "rtf", "csv", "xlsx"],
        "plot": ["svg", "png"], "data": ["csv"]}


def zip_all(g: dict, st: dict, res, name: str) -> bytes:
    """Every block that gives something, in its main formats; the code; the
    graph; index.html (everything on one page)."""
    from .tlg import plots as P
    from .tlg import run as tlgrun
    buf = io.BytesIO()
    nodes = {n["id"]: n for n in (g or {}).get("nodes", [])}
    order = sorted(nodes, key=lambda i: (nodes[i].get("order", 0), i))
    listed, sections = [], []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for i, nid in enumerate(order):
            v = res.values.get(nid)
            k = kind(v)
            if k not in MAIN or (k == "data" and nid != st.get("result") and nodes[nid].get("type") == "dataset"):
                continue
            s = st["nodes"].get(nid, {})
            stem = f"{i + 1:02d}_{_safe(s.get('var') or nodes[nid].get('fn') or nodes[nid].get('dataset') or nid)}"
            for fmt in MAIN[k]:
                try:
                    zf.writestr(f"{stem}.{fmt}", render(v, fmt))
                    listed.append(f"{stem}.{fmt}")
                except Exception as e:  # noqa: BLE001 - said in the index, the rest goes on
                    listed.append(f"{stem}.{fmt}: not written ({e})")
            body = f'<figure>{P.render(v)}</figure>' if k == "plot" else tlgrun.to_html(v, rows=200)
            star = " (the result)" if nid == st.get("result") else ""
            sections.append(f"<h2>{_html.escape(stem)}{star}</h2>{body}")
        for fmt, key in CODE_FORMATS.items():
            if st.get(key):
                zf.writestr(f"code.{fmt}", st[key])
                listed.append(f"code.{fmt}")
        zf.writestr("graph.zeal.json", json.dumps(g, indent=1))
        listed.append("graph.zeal.json")
        title = (g or {}).get("title") or name
        code = "".join(f"<h2>code.{fmt}</h2><pre>{_html.escape(st[key])}</pre>" for fmt, key in CODE_FORMATS.items() if st.get(key))
        zf.writestr("index.html", _page(title, f"<h1>{_html.escape(title)}</h1><p>Exported by Zeal: {len(sections)} outputs.</p>"
                                        + "".join(sections) + code))
        zf.writestr("README.txt", "Exported by Zeal.\n\n" + "\n".join(listed) + "\nindex.html\n")
    return buf.getvalue()
