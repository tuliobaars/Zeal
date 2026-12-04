# SPDX-License-Identifier: MIT
"""Analysis Results Datasets from R code, without R (the R app's
ard_code(), ard(), ard_run() and ard_flat(): R/blocks_ard.R, R/ard_view.R).

    ard_code("AET02")          the {cards} + {gtsummary} code of a TLG Catalog
                               output (or of R code, or of an R file)
    ard(code, datasets)        the ARD of R code, computed (zeal.tlg: {cards})
    ard_run(code, datasets)    run ARD code statement by statement: the ARDs
                               made, the error (with its variable), display
                               problems apart (they never hide the ARD)
    ard_flat(ard)              one row per statistic: group1, group1_level,
                               ..., variable, variable_level, stat_name,
                               stat, stat_fmt
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .codegen import ard as cg
from .codegen.deck import template_graph
from .r.graph import graph_from_code
from .r.parse import ParseError, parse


class ARDError(ValueError):
    pass


def ard_code(x) -> str:
    """The {cards} code of a TLG Catalog output (by id, any case), of R code, or of an R file."""
    if not isinstance(x, str):
        raise ARDError("x must be R code, an R file or the id of a TLG Catalog output.")
    from .tlg import library
    by_id = {t["id"].upper(): t for t in library.templates()}
    if x.upper() in by_id:
        return cg.cards_code(template_graph(by_id[x.upper()]))
    p = Path(x)
    if "\n" not in x and x.endswith((".R", ".r")) and p.is_file():
        x = p.read_text(encoding="utf-8")
    return cg.cards_code(graph_from_code(x))


def _is_display(name: str) -> bool:
    return name.startswith("tbl_") or name == "tbl"


def ard_run(code: str, datasets: dict, display: bool = True) -> dict:
    """{error, ards, env, display_errors}: the code run statement by statement."""
    from .tlg import run as tlgrun
    from .tlg.lib.cards import ARD
    out = {"error": None, "ards": [], "env": {}, "display_errors": {}}
    try:
        parsed = parse(code)
    except ParseError as e:
        out["error"] = f"The code is not valid R code: {e}"
        return out
    ev = tlgrun.Evaluator(datasets)
    from .r.graph import assignment_target
    for st in parsed.statements:
        target = assignment_target(st.expr)
        if target and _is_display(target) and not display:
            continue
        try:
            ev.interp.eval(st.expr, ev.env)
        except Exception as e:  # noqa: BLE001 - said with the variable it was making
            msg = f"{target}: {e}" if target else str(e)
            if target and _is_display(target):
                out["display_errors"][target] = str(e)
                continue
            out["error"] = msg
            break
    env = {k: v for k, v in ev.env.vars.items() if not k.startswith(".")}
    out["env"] = env
    out["ards"] = [k for k, v in env.items() if isinstance(v, ARD)]
    from .tlg.lib.gtsummary import GTable
    out["tables"] = [k for k, v in env.items() if isinstance(v, GTable)]
    out["missing"] = []  # Zeal's runtime has {cards} and {gtsummary}: nothing is ever missing
    return out


def ard(code: str, datasets: dict):
    """The ARD of R code (or of a TLG Catalog output's id), computed on the datasets."""
    res = ard_run(ard_code(code), datasets, display=False)
    if res["error"]:
        raise ARDError(res["error"])
    a = res["env"].get("ard_result")
    if a is None:
        raise ARDError("The code makes no table: there is no ARD to compute.")
    return a


def ard_flat(a) -> pd.DataFrame:
    """One row per statistic (group1, group1_level, ..., variable, variable_level, stat_name, stat, stat_fmt)."""
    recs = a.to_records()
    n = max([sum(1 for k in r if k.startswith("group") and not k.endswith("_level")) for r in recs] + [0])
    cols = [c for k in range(1, n + 1) for c in (f"group{k}", f"group{k}_level")] + \
        ["variable", "variable_level", "context", "stat_name", "stat_label", "stat", "stat_fmt"]
    return pd.DataFrame([{c: r.get(c) for c in cols} for r in recs], columns=cols)


def ard_get(flat: pd.DataFrame, variable: str, level=None, stat: str = "n", groups: dict | None = None):
    """One value of a flattened ARD: the statistic `stat` of `variable` (at
    `level`) in the group `groups` ({} : the statistics of all patients)."""
    groups = groups or {}
    gcols = [c for c in flat.columns if c.startswith("group") and not c.endswith("_level")]
    want = "|".join(sorted(f"{k}={v}" for k, v in groups.items()))

    def key(row):
        return "|".join(sorted(f"{row[g]}={row[g + '_level']}" for g in gcols if row[g] is not None and row[g] == row[g]))
    keys = flat.apply(key, axis=1) if len(flat) else pd.Series([], dtype=object)
    hit = (flat["variable"] == variable) & (flat["stat_name"] == stat) & (keys == want)
    if level is not None:
        lv = "TRUE" if level is True else ("FALSE" if level is False else str(level))
        hit &= flat["variable_level"].astype(object).where(flat["variable_level"].notna(), None) == lv
    v = flat.loc[hit, "stat"]
    if len(v) != 1:
        raise ARDError(f"{len(v)} ARD rows for {variable} {level or ''} {stat} [{want}]")
    return v.iloc[0]


# ---- the TLG Catalog's outputs and their ARDs ---------------------------------------------------------

_COVERAGE: dict = {}


def coverage(entry: dict) -> dict:
    """How complete an output's ARD is: {status: native (written with
    {cards}), full (every statistic translated), partial, none; todo; tables}."""
    if entry["id"] in _COVERAGE:
        return _COVERAGE[entry["id"]]
    try:
        tr = cg.translate(template_graph(entry))
    except Exception:  # noqa: BLE001 - an output the translator cannot read: no ARD
        tr = None
    n = len(tr["tables"]) if tr else 0
    out = {"status": "none" if not tr or not n else ("native" if tr.get("native") else ("full" if tr["todo"] == 0 else "partial")),
           "todo": tr["todo"] if tr else None, "tables": n}
    _COVERAGE[entry["id"]] = out
    return out


def chip(cov: dict) -> str:
    """The chip that says whether an output's ARD is complete (HTML, '' for none)."""
    import html
    if cov["status"] == "none":
        return ""
    if cov["status"] == "native":
        return ('<span class="zl-chip-ard zl-chip-ard-native" title="Written with {cards} and {gtsummary}: the output is an '
                'Analysis Results Dataset">ARD \u00b7 native</span>')
    if cov["status"] == "full":
        return ('<span class="zl-chip-ard zl-chip-ard-full" title="Every statistic of this table has a {cards} translation: '
                'its ARD is complete">ARD</span>')
    return (f'<span class="zl-chip-ard zl-chip-ard-partial" title="{html.escape(str(cov["todo"]))} step(s) of this table have no '
            '{cards} translation yet (models, tests): its ARD is partial">ARD \u00b7 partial</span>')


def ard_only_code(code: str) -> str:
    """A native output's code without its display ({gtsummary}): the ARD is the result."""
    from .r.graph import assignment_target
    parsed = parse(code)
    lines = code.split("\n")
    drop = [False] * len(lines)
    for st in parsed.statements:
        e = st.expr
        from .r import ast as A
        target = assignment_target(e)
        display = (isinstance(e, A.Call) and e.fname == "library" and isinstance(e.args[0].value, A.Sym)
                   and e.args[0].value.name in ("gtsummary", "gt")) or \
            (target is not None and cg.is_display_expr(e.args[1].value))
        if not display:
            continue
        first, last = st.line1 - 1, st.line2 - 1
        while first > 0 and lines[first - 1].lstrip().startswith("#"):
            first -= 1
        for k in range(first, last + 1):
            drop[k] = True
    import re
    kept = "\n".join(x for x, d in zip(lines, drop) if not d)
    kept = re.sub(r"\n{3,}", "\n\n", kept).rstrip("\n")
    return kept + "\n\nresult <- ard_result\n"


def tlg_kind(v) -> str:
    """table (rtables), gtsummary, ard ({cards}), listing, plot, data or value."""
    from .tlg import run as tlgrun
    from .tlg.lib import gtsummary
    from .tlg.lib.cards import ARD
    if isinstance(v, gtsummary.GTable):
        return "gtsummary"
    if isinstance(v, ARD):
        return "ard"
    return tlgrun.kind_of(v)


STAT_WORDS = {"n": "the number", "N": "the denominator N", "p": "the proportion n / N", "mean": "the mean",
              "sd": "the standard deviation", "median": "the median", "min": "the minimum", "max": "the maximum",
              "p25": "the first quartile", "p75": "the third quartile", "sum": "the sum", "var": "the variance"}


def sentence(row: dict) -> str:
    """A row of an ARD read back: "For ACTARM = B: Placebo, the proportion n /
    N of AEBODSYS at cl A is 0.25 (shown as 25.0)."."""
    groups = []
    k = 1
    while f"group{k}" in row:
        if row[f"group{k}"] is not None:
            groups.append(f"{row[f'group{k}']} = {row[f'group{k}_level']}")
        k += 1
    who = "For " + ", ".join(groups) if groups else "For all the patients"
    what = STAT_WORDS.get(row["stat_name"], f"the {row.get('stat_label') or row['stat_name']}")
    at = f" at {row['variable_level']}" if row.get("variable_level") is not None else ""
    stat = row["stat"]
    shown = row.get("stat_fmt") if row.get("stat_fmt") is not None else stat
    fmt = lambda v: f"{v:g}" if isinstance(v, float) else str(v)  # noqa: E731
    return f"{who}, {what} of {row['variable']}{at} is {fmt(stat)} (shown as {fmt(shown)})."


def ard_csv(flat: pd.DataFrame) -> str:
    """The flattened ARD as CSV (every statistic, one row each)."""
    return flat.to_csv(index=False)


def ard_ready_ids(catalog=None) -> dict:
    """{native output: its tern output}: the outputs with a native {cards} version (ARD Ready)."""
    from .tlg import library
    cat = catalog or library.templates()
    return {t["id"]: t["legacy"] for t in cat if t.get("legacy") and t["packages"] == ["cards", "gtsummary"]}


def ready_badge(entry: dict, long: bool = False) -> str:
    """The "ARD Ready" badge of a tern output that has a native {cards} version ('' otherwise)."""
    import html
    native = next((k for k, v in ard_ready_ids().items() if v == entry["id"]), None)
    if native is None:
        return ""
    text = f"ARD Ready \u00b7 {native}" if long else "ARD Ready"
    return f'<span class="tn-ard-ready" title="Also written natively with {{cards}} + {{gtsummary}}: {html.escape(native)}">{html.escape(text)}</span>'


def topic_class(topic: str) -> str:
    """The class of a topic's colour: "tn-topic tn-topic-adverse-events"."""
    import re
    return "tn-topic tn-topic-" + re.sub(r"^-+|-+$", "", re.sub(r"[^a-z0-9]+", "-", topic.lower()))


def ard_status() -> pd.DataFrame:
    """Every output on the way to the ARD: native, ready (a native version
    exists), full, partial or none; its native version."""
    from .tlg import library
    ready = {v: k for k, v in ard_ready_ids().items()}
    rows = []
    for t in library.templates():
        cov = coverage(t) if t["type"] == "Table" else {"status": "none"}
        st = "ready" if t["id"] in ready else cov["status"]
        rows.append({"id": t["id"], "type": t["type"], "status": st, "native": ready.get(t["id"])})
    return pd.DataFrame(rows)


# ---- Learn ARD: what the inspector shows for one output ---------------------------------------------------


def columns(df: pd.DataFrame) -> dict:
    """A data frame by column, for JSON: {cols, data}; numbers to 10 significant digits, NA as null."""
    import math
    data = {}
    for c in df.columns:
        out = []
        for v in df[c].tolist():
            if v is None or (isinstance(v, float) and math.isnan(v)):
                out.append(None)
            elif isinstance(v, bool):
                out.append(str(v).upper())
            elif isinstance(v, (int, float)):
                out.append(float(f"{float(v):.10g}") if isinstance(v, float) else int(v))
            else:
                try:
                    import numpy as np
                    if isinstance(v, np.generic):
                        v = v.item()
                        out.append(float(f"{v:.10g}") if isinstance(v, float) else v)
                        continue
                except Exception:  # noqa: BLE001
                    pass
                out.append(str(v))
        data[c] = out
    return {"cols": list(df.columns), "data": data}


def learn_data(entry: dict, datasets: dict, max_rows: int = 5000, code: bool = True) -> dict:
    """What Learn ARD's inspector shows for one output (Gen 4's
    learn_data()): its ARD on the data (the rows of ard_flat(), by
    column), its code (R v1: tern; R v2.0: {cards} + {gtsummary}; Python:
    what Zeal runs), how complete the translation is."""
    from .tlg import library
    native_ = list(entry.get("packages") or []) == ["cards", "gtsummary"]
    out = {"id": entry["id"], "title": entry["title"], "topic": entry["topic"], "native": native_, "todo": 0, "n": 0,
           "rows": None, "code": None, "error": None}
    try:
        tr = cg.translate(template_graph(entry))
    except Exception:  # noqa: BLE001 - an output the translator cannot read
        tr = None
    legacy = None
    if entry.get("legacy"):
        try:
            legacy = library.template(entry["legacy"])
        except KeyError:
            legacy = None
    if code:
        out["code"] = {"r1": (legacy or entry).get("code") or "", "r2": entry.get("code") if native_ else (tr["code"] if tr else "")}
    if not tr or not tr["tables"]:
        out["error"] = "This output has no ARD yet: it is not a table, or its steps have no {cards} translation."
        return out
    out["todo"] = int(tr.get("todo") or 0)
    names = [n for n in (entry.get("datasets") or []) if n in datasets] or list(datasets)
    res = ard_run(tr["code"], {n: datasets[n] for n in names}, display=False)
    t = tr["tables"][-1]
    if res["error"] or t["ard"] not in res["ards"]:
        out["error"] = res["error"] or "The ARD could not be computed on these data."
        return out
    flat = ard_flat(res["env"][t["ard"]])
    out["n"] = int(len(flat))
    out["rows"] = columns(flat.head(max_rows))
    return out
