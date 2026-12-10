# SPDX-License-Identifier: MIT
"""Tables (TLG) from ADaM: the demographics summary and the AE incidence by SOC and PT.

Each block turns an analysis dataset into a display table, one row per line of the
printed table, with one column per treatment arm (``TRT1``, ``TRT2``, ... in the
sorted order of the arm names) and ``TOTAL``. The column labels carry the headers
(``A: Drug X (N=8)``); the first row holds the same N so a CSV keeps it.

- ``tlg.demographics`` (ADSL): for each numeric variable n, Mean (SD), Median,
  Q1, Q3, Min, Max; for each categorical one n (%) of each value (and Missing).
- ``tlg.ae_incidence`` (ADAE with ADSL for the denominators): subjects with at least
  one event, then each system organ class and its preferred terms, counted once per
  subject, most frequent first.

Statistics follow the conventions of the R and SAS programs: quantiles are R's type 7
(``x[lo] + (h - lo) * (x[lo+1] - x[lo])``, ``h = (n - 1) p``), percentages use the
population N of each column, values are rounded half away from zero, and a count of
0 is shown as ``0``. ``render_text`` / ``render_html`` print a table.
"""
from __future__ import annotations

import html as _html
import math
from typing import Any

from .adam import BlockError, round_half_away, warn
from .blocks import REF, arg, block, insert, reads
from .table import Table, is_missing

#: Labels of the ADSL variables the demographics template summarizes.
DEMOG_LABELS: dict[str, str] = {
    "AGE": "Age (years)", "AGEGR1": "Age group", "SEX": "Sex", "RACE": "Race", "ETHNIC": "Ethnicity",
    "COUNTRY": "Country", "REGION1": "Geographic region", "HEIGHTBL": "Height (cm)", "WEIGHTBL": "Weight (kg)",
    "BMIBL": "BMI (kg/m2)", "STRATA1": "Stratum 1", "STRATA2": "Stratum 2",
}
DEMOG_VARS: tuple[str, ...] = ("AGE", "AGEGR1", "SEX", "RACE", "ETHNIC", "REGION1", "WEIGHTBL", "BMIBL")

#: Output datasets (board lanes) of the table blocks.
TABLES: dict[str, str] = {
    "T_DEMOG": "Table 14.1.1 Demographics and baseline characteristics",
    "T_AE": "Table 14.3.1 Treatment-emergent adverse events by SOC and PT",
}
NUMERIC_STATS = ("n", "Mean (SD)", "Median", "Q1, Q3", "Min, Max")
SUBJECTS_ROW = "Subjects, N"
UNCODED = "UNCODED"


# ---- formatting (the same rules in the R and SAS libraries) ------------------------------------

def _round(x: float, digits: int) -> float:
    """Round half away from zero after removing floating-point noise (as ``zl_round`` in R)."""
    return round_half_away(round(x, 9), digits)  # type: ignore[return-value]


def fmt_fixed(x: float | None, digits: int) -> str:
    return "-" if x is None else f"{_round(x, digits):.{digits}f}"


def fmt_raw(x: float) -> str:
    """A collected value as it was recorded: 38, 38.5."""
    return str(int(x)) if float(x).is_integer() else f"{x:.10g}"


def fmt_count(n: int, denom: int) -> str:
    """``n (pct)`` of a column, ``0`` when there is none."""
    if n == 0 or denom == 0:
        return str(n)
    return f"{n} ({_round(100.0 * n / denom, 1):.1f})"


def quantile(sorted_x: list[float], p: float) -> float | None:
    """R's type-7 quantile of sorted values."""
    n = len(sorted_x)
    if n == 0:
        return None
    h = (n - 1) * p
    lo = math.floor(h)
    if lo + 1 >= n:
        return sorted_x[lo]
    return sorted_x[lo] + (h - lo) * (sorted_x[lo + 1] - sorted_x[lo])


def numeric_stats(values: list[float], digits: int = 1) -> dict[str, str]:
    """n, Mean (SD), Median, Q1, Q3, Min, Max of one column (``-`` where undefined)."""
    x = sorted(values)
    n = len(x)
    if n == 0:
        return {"n": "0", "Mean (SD)": "-", "Median": "-", "Q1, Q3": "-", "Min, Max": "-"}
    mean = sum(x) / n
    sd = math.sqrt(sum((v - mean) ** 2 for v in x) / (n - 1)) if n > 1 else None
    return {
        "n": str(n),
        "Mean (SD)": f"{fmt_fixed(mean, digits)} ({fmt_fixed(sd, digits + 1)})",
        "Median": fmt_fixed(quantile(x, 0.5), digits),
        "Q1, Q3": f"{fmt_fixed(quantile(x, 0.25), digits)}, {fmt_fixed(quantile(x, 0.75), digits)}",
        "Min, Max": f"{fmt_raw(x[0])}, {fmt_raw(x[-1])}",
    }


def _num(v: Any) -> float | None:
    if is_missing(v):
        return None
    if isinstance(v, bool):
        return None
    try:
        f = float(str(v).strip()) if not isinstance(v, (int, float)) else float(v)
    except ValueError:
        return None
    return f if math.isfinite(f) else None


def _text(v: Any) -> str | None:
    return None if is_missing(v) else str(v).strip()


# ---- the population and its columns -------------------------------------------------------

def _population(adsl: Table, trt: str, pop: str | None, what: str) -> tuple[list[dict[str, Any]], list[str]]:
    """ADSL subjects of the population with a treatment, and the sorted arms."""
    for col in [c for c in (trt, pop, "USUBJID") if c]:
        if col not in adsl:
            raise BlockError(f"{what} has no column {col}")
    seen: set[str] = set()
    subjects: list[dict[str, Any]] = []
    no_trt = 0
    for r in adsl.rows():
        u = _text(r["USUBJID"])
        if u is None:
            raise BlockError(f"{what} has subjects without USUBJID")
        if u in seen:
            raise BlockError(f"{what} has more than one record for {u}")
        seen.add(u)
        if pop and _text(r[pop]) != "Y":
            continue
        if _text(r[trt]) is None:
            no_trt += 1
            continue
        subjects.append(r)
    if no_trt:
        warn(f"{no_trt} subject(s) of the population without {trt} are not counted")
    arms = sorted({_text(r[trt]) for r in subjects})  # type: ignore[type-var]
    if not arms:
        raise BlockError(f"no subject in the population{f' ({pop} = Y)' if pop else ''} has a {trt}")
    return subjects, arms  # type: ignore[return-value]


def _columns(arms: list[str], total: bool) -> list[str]:
    return [f"TRT{i}" for i in range(1, len(arms) + 1)] + (["TOTAL"] if total else [])


def _labels(arms: list[str], counts: list[int], total: bool) -> dict[str, str]:
    out = {f"TRT{i}": f"{a} (N={n})" for i, (a, n) in enumerate(zip(arms, counts), 1)}
    if total:
        out["TOTAL"] = f"Total (N={sum(counts)})"
    return out


def _as_list(v: Any) -> list[str]:
    if v is None:
        return []
    return [v] if isinstance(v, str) else [str(x) for x in v]


# ---- blocks ----------------------------------------------------------------------------------

@block(
    "tlg.demographics", "Demographics table", "analyze",
    "Table 14.1.1: summarizes ADSL by treatment arm (one column per arm and a total) in the population: n, mean "
    "(SD), median, quartiles and range of numeric variables, n (%) of each value of the others. The headers carry "
    "each arm's N; the first row repeats it.",
    summary="{vars} by {trt?}{?trt}{trt?!TRT01A}",
    args=[
        arg("trt", "Treatment", "column", main=True),
        arg("pop", "Population flag", "column", main=True),
        arg("vars", "Variables", "columns", main=True),
        arg("labels", "Variable labels", "named", advanced=True),
        arg("total", "Total column", "bool"),
        arg("digits", "Decimals of the mean and median", "number", advanced=True),
    ],
    insert=insert(trt="TRT01A", pop="SAFFL", vars=list(DEMOG_VARS), labels={v: DEMOG_LABELS[v] for v in DEMOG_VARS},
                  total=True, digits=1),
    reads=[reads("data", "ADSL", ["USUBJID"])],
    requires=["USUBJID"], derives=["ROW", "VARNAME", "GROUP", "STAT"], rows="any",
    dataset=("T_DEMOG",), stage="start", icon="table",
)
def demographics(
    data: Table,
    trt: str = "TRT01A",
    pop: str | None = "SAFFL",
    vars: Any = DEMOG_VARS,
    labels: dict[str, str] | None = None,
    total: bool = True,
    digits: int = 1,
) -> Table:
    names = _as_list(vars)
    if not names:
        raise BlockError("choose the variables to summarize")
    miss = [v for v in names if v not in data]
    if miss:
        raise BlockError(f"ADSL has no column {', '.join(miss)}")
    try:
        d = int(digits)
    except (TypeError, ValueError):
        raise BlockError(f"decimals must be a whole number, not {digits!r}") from None
    if not 0 <= d <= 4:
        raise BlockError("decimals must be between 0 and 4")
    subjects, arms = _population(data, trt, pop, "ADSL")
    cols = _columns(arms, bool(total))
    groups: list[list[dict[str, Any]]] = [[r for r in subjects if _text(r[trt]) == a] for a in arms]
    if total:
        groups.append(subjects)
    n_col = [len(g) for g in groups]
    lab = dict(labels or {})

    rows: list[dict[str, Any]] = [{"VARNAME": "", "GROUP": SUBJECTS_ROW, "STAT": "N", **{c: str(n) for c, n in zip(cols, n_col)}}]
    for v in names:
        label = str(lab.get(v, v))
        present = [x for x in (r[v] for r in subjects) if not is_missing(x)]
        numeric = bool(present) and all(_num(x) is not None for x in present)
        if numeric:
            stats = [numeric_stats([f for f in (_num(r[v]) for r in g) if f is not None], d) for g in groups]
            for s in NUMERIC_STATS:
                rows.append({"VARNAME": v, "GROUP": label, "STAT": s, **{c: st[s] for c, st in zip(cols, stats)}})
            continue
        levels = sorted({str(x).strip() for x in present})
        for level in levels:
            counts = [sum(1 for r in g if _text(r[v]) == level) for g in groups]
            rows.append({"VARNAME": v, "GROUP": label, "STAT": level,
                         **{c: fmt_count(n, den) for c, n, den in zip(cols, counts, n_col)}})
        n_miss = [sum(1 for r in g if is_missing(r[v])) for g in groups]
        if any(n_miss):
            rows.append({"VARNAME": v, "GROUP": label, "STAT": "Missing", **{c: str(n) for c, n in zip(cols, n_miss)}})
    for i, r in enumerate(rows, 1):
        r["ROW"] = i
    out = Table.from_records(rows, ["ROW", "VARNAME", "GROUP", "STAT", *cols], dataset="T_DEMOG")
    out.attrs["labels"].update({"ROW": "Row", "VARNAME": "Variable", "GROUP": "Characteristic", "STAT": "Statistic",
                                **_labels(arms, n_col[:len(arms)], bool(total))})
    out.attrs["title"] = TABLES["T_DEMOG"]
    out.attrs["population"] = pop or ""
    return out


@block(
    "tlg.ae_incidence", "AE incidence table", "analyze",
    "Table 14.3.1: subjects with at least one adverse event (by default the treatment-emergent ones, TRTEMFL = Y), "
    "then each system organ class and its preferred terms, each subject counted once per line, n (%) of the "
    "population of each arm (ADSL). Most frequent first, or alphabetical.",
    summary="{soc?}{?soc}{soc?!AEBODSYS} / {pt?}{?pt}{pt?!AEDECOD} by {trt?}{?trt}{trt?!TRT01A}",
    args=[
        arg("adsl", "Subject-level (ADSL)", "data", main=True),
        arg("trt", "Treatment", "column", main=True),
        arg("pop", "Population flag", "column"),
        arg("flag", "Events counted (flag = Y)", "column", main=True),
        arg("soc", "System organ class", "column", advanced=True),
        arg("pt", "Preferred term", "column", advanced=True),
        arg("total", "Total column", "bool"),
        arg("sort", "Order", "choice", choices=['"frequency"', '"alpha"']),
    ],
    insert=insert(adsl=REF, trt="TRT01A", pop="SAFFL", flag="TRTEMFL", total=True, sort="frequency"),
    reads=[reads("data", "ADAE", ["USUBJID"]), reads("adsl", "ADSL", ["USUBJID"])],
    requires=["USUBJID"], derives=["ROW", "SOC", "PT", "LABEL"], rows="any",
    dataset=("T_AE",), stage="start", icon="ae",
)
def ae_incidence(
    data: Table,
    adsl: Table,
    trt: str = "TRT01A",
    pop: str | None = "SAFFL",
    flag: str | None = "TRTEMFL",
    soc: str = "AEBODSYS",
    pt: str = "AEDECOD",
    total: bool = True,
    sort: str = "frequency",
) -> Table:
    if sort not in ("frequency", "alpha"):
        raise BlockError("order is frequency or alpha")
    for col in [c for c in (soc, pt, flag) if c]:
        if col not in data:
            raise BlockError(f"ADAE has no column {col}")
    subjects, arms = _population(adsl, trt, pop, "ADSL")
    cols = _columns(arms, bool(total))
    arm_of = {_text(r["USUBJID"]): _text(r[trt]) for r in subjects}
    n_arm = [sum(1 for a in arm_of.values() if a == arm) for arm in arms]
    n_col = n_arm + ([len(arm_of)] if total else [])

    outside = set()
    hits: list[tuple[str, str, str]] = []  # (USUBJID, SOC, PT) of counted events
    for r in data.rows():
        if flag and _text(r[flag]) != "Y":
            continue
        u = _text(r["USUBJID"])
        if u not in arm_of:
            outside.add(u)
            continue
        hits.append((u, _text(r[soc]) or UNCODED, _text(r[pt]) or UNCODED))  # type: ignore[arg-type]
    if outside:
        warn(f"events of {len(outside)} subject(s) outside the population are not counted")

    def counts(subj: set[str]) -> list[int]:
        per = [sum(1 for u in subj if arm_of[u] == a) for a in arms]
        return per + ([len(subj)] if total else [])

    def line(label: str, s: str, p: str, subj: set[str]) -> dict[str, Any]:
        return {"SOC": s, "PT": p, "LABEL": label, **{c: fmt_count(n, den) for c, n, den in zip(cols, counts(subj), n_col)}}

    any_label = "Subjects with at least one " + ("TEAE" if flag == "TRTEMFL" else "adverse event")
    rows: list[dict[str, Any]] = [{"SOC": "", "PT": "", "LABEL": SUBJECTS_ROW, **{c: str(n) for c, n in zip(cols, n_col)}}]
    rows.append(line(any_label, "", "", {u for u, _, _ in hits}))
    by_soc: dict[str, dict[str, set[str]]] = {}
    for u, s, p in hits:
        by_soc.setdefault(s, {}).setdefault(p, set()).add(u)

    def order(items: dict[str, set[str]]) -> list[str]:
        if sort == "alpha":
            return sorted(items)
        return sorted(items, key=lambda k: (-len(items[k]), k))

    soc_subj = {s: set().union(*pts.values()) for s, pts in by_soc.items()}
    for s in order(soc_subj):
        rows.append(line(s, s, "", soc_subj[s]))
        for p in order(by_soc[s]):
            rows.append(line(p, s, p, by_soc[s][p]))
    for i, r in enumerate(rows, 1):
        r["ROW"] = i
    out = Table.from_records(rows, ["ROW", "SOC", "PT", "LABEL", *cols], dataset="T_AE")
    out.attrs["labels"].update({"ROW": "Row", "SOC": "System organ class", "PT": "Preferred term",
                                "LABEL": "System organ class / Preferred term", **_labels(arms, n_arm, bool(total))})
    out.attrs["title"] = TABLES["T_AE"]
    out.attrs["population"] = pop or ""
    return out


# ---- rendering ------------------------------------------------------------------------------

def display(table: Table) -> dict[str, Any]:
    """A table as a display structure: title, headers (labels) and rows of text (with indent levels)."""
    cols = table.columns
    labels = table.attrs.get("labels", {})
    stat_cols = [c for c in cols if c.startswith("TRT") or c == "TOTAL"]
    is_ae = "SOC" in cols
    head = ["System organ class / Preferred term" if is_ae else "Characteristic", *([] if is_ae else ["Statistic"])]
    head += [labels.get(c, c) for c in stat_cols]
    rows: list[dict[str, Any]] = []
    last_group = None
    for r in table.rows():
        if is_ae:
            indent = 1 if r["PT"] else 0
            cells = [str(r["LABEL"])]
        else:
            indent = 0
            first = str(r["GROUP"]) if r["GROUP"] != last_group else ""
            last_group = r["GROUP"]
            cells = [first, str(r["STAT"])]
        cells += ["" if r[c] is None else str(r[c]) for c in stat_cols]
        rows.append({"cells": cells, "indent": indent, "kind": "soc" if is_ae and not r["PT"] and r["SOC"] else ""})
    return {
        "id": table.attrs.get("dataset", ""),
        "title": table.attrs.get("title", ""),
        "population": table.attrs.get("population", ""),
        "header": head,
        "rows": rows,
    }


def render_text(table: Table) -> str:
    """A fixed-width text rendering of a TLG table (as in a listing file)."""
    d = display(table)
    body = [[("  " * r["indent"]) + r["cells"][0], *r["cells"][1:]] for r in d["rows"]]
    width = [max(len(x) for x in col) for col in zip(d["header"], *body)]
    sep = "-" * (sum(width) + 2 * (len(width) - 1))

    def fmt(cells: list[str]) -> str:
        return "  ".join(c.ljust(w) if i == 0 or (i == 1 and len(width) > 2 and "Statistic" in d["header"]) else c.rjust(w)
                         for i, (c, w) in enumerate(zip(cells, width))).rstrip()

    lines = [d["title"]]
    if d["population"]:
        lines.append(f"Population: {d['population']} = Y")
    lines += [sep, fmt(d["header"]), sep, *(fmt(b) for b in body), sep]
    return "\n".join(lines) + "\n"


def render_html(table: Table) -> str:
    """An HTML ``<table>`` of a TLG table (the canvas and the offline bundle use the same structure)."""
    d = display(table)
    esc = _html.escape
    head = "".join(f"<th>{esc(h)}</th>" for h in d["header"])
    body = []
    for r in d["rows"]:
        parts = []
        for i, c in enumerate(r["cells"]):
            cls = "zt-lbl" if i == 0 else "zt-num"
            pad = ' style="padding-left:1.6em"' if i == 0 and r["indent"] else ""
            parts.append(f'<td class="{cls}"{pad}>{esc(c)}</td>')
        body.append(f'<tr class="{r["kind"]}">{"".join(parts)}</tr>')
    return (f'<table class="zeal-tlg"><caption>{esc(d["title"])}</caption><thead><tr>{head}</tr></thead>'
            f"<tbody>{''.join(body)}</tbody></table>")
