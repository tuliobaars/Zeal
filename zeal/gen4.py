# SPDX-License-Identifier: MIT
"""Gen 4's contracts (the R/Shiny app Zeal replaces), held as data: what
Zeal must still fit, read without R.

Zeal must fit what the R app had: its canvas, its offline page, its ARD
engine, its templates. What the R build produced was kept when its sources
were removed, and is read from there, so a change on Zeal's side shows up as
a failing test rather than a surprise:

    registry()          the canvas's block registry, as Gen 4's page received
                        it (zeal/library/blocks.json, Zeal's own now:
                        zeal.registry.registry_base(), 68 blocks)
    payload()           the R-built offline page's data (sources, templates
                        with their graphs, statuses and code; the R-computed
                        ARDs): tests/golden/gen4_page.json.gz
    adam_contract()     adam_contract() (R/ingest.R), the columns the app needs
    app_defaults()      adam_app_defaults() (R/ingest.R), values the app's
                        modules select by default (both held in
                        zeal/library/contracts.json)
    engine_adsl_columns()  www/zeal_engine.js: the ADSL columns its
                        prepare() reads
    template_adsl_columns()  the ADSL columns the 139 TLG templates read
                        (graphs rooted at ADSL; names a template creates
                        itself are left out)
    encode_source()     a data set in the page's source format
                        (R: html_source() / html_column())
"""
from __future__ import annotations

import functools
import gzip
import json
import re
from pathlib import Path

import pandas as pd

from . import rlit
from .paths import GOLDEN, LIBRARY, WWW


@functools.lru_cache(maxsize=1)
def registry() -> dict:
    """The canvas's block registry (blocks, categories, datasets): zeal.registry.registry_base()."""
    from .registry import registry_base
    return registry_base()


@functools.lru_cache(maxsize=1)
def payload() -> dict:
    """The data of the offline page the R app built (html_app.R): tests/golden/gen4_page.json.gz."""
    with gzip.open(GOLDEN / "gen4_page.json.gz", "rt", encoding="utf-8") as f:
        return json.load(f)


def _r_strings(code: str) -> list[str]:
    return re.findall(r'"((?:[^"\\]|\\.)*)"', code)


@functools.lru_cache(maxsize=1)
def contracts() -> dict:
    """The R app's contracts with the app's data, held by Zeal
    (zeal/library/contracts.json: taken from R/ingest.R and R/html_app.R
    before the R sources were removed)."""
    return json.loads((LIBRARY / "contracts.json").read_text())


def adam_contract() -> dict[str, list[str]]:
    """adam_contract() (R/ingest.R): the columns the app needs of each dataset."""
    return contracts()["adam_contract"]


def app_defaults() -> list[tuple[str, str, list[str]]]:
    """adam_app_defaults() (R/ingest.R): (dataset, column, values the app selects by default)."""
    return [tuple(x) for x in contracts()["app_defaults"]]


def engine_adsl_columns() -> list[str]:
    js = (WWW / "zeal_engine.js").read_text()
    m = re.search(r"frame\(src\.ADSL,\s*\[([^\]]*)\]", js)
    cols = _r_strings(m.group(1))
    return [c for c in cols if not c.endswith("_")]  # USUBJID_ is the engine's own row index


def html_source_columns() -> dict[str, list[str]]:
    """html_columns() (R/html_app.R): zeal.offline.COLUMNS."""
    return contracts()["html_columns"]


def app_adsl_schema() -> list[dict]:
    """The ADSL columns of the app's data, as the canvas saw them when the page was built."""
    return app_schema("ADSL")


def app_schema(dataset: str) -> list[dict]:
    p = payload()
    for t in p["canvas"]["templates"].values():
        for nid, st in t["status"]["nodes"].items():
            node = next(n for n in t["graph"]["nodes"] if n["id"] == nid)
            if node.get("type") == "dataset" and node.get("dataset") == dataset and st.get("schema"):
                return p["canvas"]["schemas"][st["schema"]]
    raise LookupError(f"no {dataset} schema in the page")


def engine_columns(dataset: str) -> list[str]:
    js = (WWW / "zeal_engine.js").read_text()
    m = re.search(r"frame\(src\.%s,\s*\[([^\]]*)\]" % dataset, js)
    return [c for c in _r_strings(m.group(1)) if not c.endswith("_")]


_TOKEN = re.compile(r'(?<![A-Za-z0-9_."$])([A-Z][A-Z0-9]{1,7})(?![A-Za-z0-9_(])')
_STR = re.compile(r'"(?:[^"\\]|\\.)*"')
_NOT_COLUMNS = {"TRUE", "FALSE", "NA", "NULL", "Inf", "NaN"}
_CREATING = {"mutate", "transmute", "summarise", "summarize", "rename"}


def template_adsl_columns() -> dict[str, list[str]]:
    return template_columns("ADSL")


def template_columns(dataset: str) -> dict[str, list[str]]:
    """Columns of `dataset` the templates read: {column: [templates]}, from the
    stacks rooted at the dataset. A name a template assigns itself
    (mutate(X = ...), anywhere in the template) counts only if it also reads
    it (mutate(X = factor(X)))."""
    p = payload()
    use: dict[str, set] = {}
    for tid, t in p["canvas"]["templates"].items():
        nodes = {n["id"]: n for n in t["graph"]["nodes"]}

        def root_of(n):
            while n.get("input"):
                n = nodes[n["input"]]
            return n

        created, read = set(), set()
        for n in nodes.values():
            if n.get("type") != "call":
                continue
            in_adsl = root_of(n).get("dataset") == dataset
            for a in n.get("args") or []:
                v = a.get("value") or ""
                toks = set(_TOKEN.findall(_STR.sub('""', v)))
                # string literals name columns only as a whole argument ("ACTARM",
                # c("AGE", "SEX")): not inside calls (factor(levels = c("MILD")))
                whole = rlit.strings(v) or []
                toks |= {x for x in whole if re.fullmatch(r"[A-Z][A-Z0-9]{1,7}", x)}
                # created anywhere in the template (e.g. summarise() on ADAE, then joined to ADSL)
                if n["fn"] in _CREATING and a.get("name") and a["name"] not in toks:
                    created.add(a["name"])
                if in_adsl:
                    read |= toks
        for c in read - created - _NOT_COLUMNS:
            use.setdefault(c, set()).add(tid)
    return {c: sorted(ts) for c, ts in sorted(use.items())}


# ---- the page's data format --------------------------------------------------------------------


def encode_column(x: pd.Series, label: str | None = None, levels: list | None = None) -> dict:
    """html_column() (R/html_app.R): numbers as they are ("n"); text as 0-based
    codes of its levels ("f" with given levels, else "c": the values seen,
    sorted), -1 for missing."""
    if pd.api.types.is_numeric_dtype(x) and not pd.api.types.is_bool_dtype(x):
        out = {"t": "n", "v": [None if pd.isna(v) else (int(v) if pd.api.types.is_integer_dtype(x) else float(v)) for v in x]}
        if pd.api.types.is_integer_dtype(x):
            out["i"] = True
    else:
        vals = [None if v is None or (not isinstance(v, str) and pd.isna(v)) else str(v) for v in x]
        seen = sorted({v for v in vals if v is not None})
        if levels:
            lev = list(levels) + [v for v in seen if v not in levels]
            t = "f"
        else:
            lev, t = seen, "c"
        idx = {v: i for i, v in enumerate(lev)}
        out = {"t": t, "l": lev, "v": [-1 if v is None else idx[v] for v in vals]}
    if label:
        out["label"] = label
    return out


def encode_source(adsl: pd.DataFrame, key: str = "zeal", label: str = "Zeal ADSL (from SDTM)",
                  spec: dict | None = None, columns: list[str] | None = None, adae: pd.DataFrame | None = None,
                  adae_spec: dict | None = None) -> dict:
    """A source of the offline page (R: html_source()): ADSL, and ADAE
    if given (each record's `subject`: its row of ADSL, -1 if none)."""
    def enc(df, sp, cols):
        meta = {v["name"]: v for v in (sp or {}).get("variables", [])}
        return {c: encode_column(df[c], meta.get(c, {}).get("label"), meta.get(c, {}).get("codelist"))
                for c in (cols or list(df.columns)) if c in df.columns}
    out = {"key": key, "label": label, "sub": f"{len(adsl)} subjects", "n": int(len(adsl)), "study": None,
           "ADSL": {"n": int(len(adsl)), "cols": enc(adsl, spec, columns)},
           "ADAE": {"n": 0, "subject": [], "cols": {}}}
    if adae is not None:
        row = {u: i for i, u in enumerate(adsl["USUBJID"])}
        out["ADAE"] = {"n": int(len(adae)), "subject": [row.get(u, -1) for u in adae["USUBJID"]],
                       "cols": enc(adae, adae_spec, html_source_columns()["ADAE"] + ["USUBJID", "AESEQ", "TRTEMFL"])}
    return out
