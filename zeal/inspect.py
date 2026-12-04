# SPDX-License-Identifier: MIT
"""What a run gives the pipeline board beyond the canvas's status: for each
block, the columns it added (filled / missing, examples or range: the
inspector's "Adds"), where its required columns come from ("From earlier
steps"), and previews of tables."""
from __future__ import annotations

import math

import pandas as pd

from . import adam
from .graph import Result, _derives, match_args, nodes_by_id
from . import rlit
from .registry import zeal_blocks


def _labels() -> dict:
    out = {}
    for ds in ("adae", "adsl"):
        out.update({v["name"]: v for v in adam.spec_of(ds)["variables"]})
    return out


def _cell(v):
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, pd.Timestamp):
        return v.strftime("%Y-%m-%d") if v == v.normalize() else v.strftime("%Y-%m-%dT%H:%M:%S")
    if v is pd.NaT or (not isinstance(v, (str, list, dict)) and pd.isna(v)):
        return None
    if hasattr(v, "item"):
        return v.item()
    return v


def column_summary(s: pd.Series) -> dict:
    n = int(s.notna().sum())
    out = {"filled": n, "missing": int(len(s) - n)}
    x = s.dropna()
    if not len(x):
        return out
    if pd.api.types.is_datetime64_any_dtype(s) or pd.api.types.is_numeric_dtype(s):
        out["range"] = [_cell(x.min()), _cell(x.max())]
    else:
        vc = x.astype(str).value_counts()
        out["values"] = [[k, int(c)] for k, c in vc.head(4).items()]
        out["distinct"] = int(len(vc))
    return out


def block_args(spec: dict, node: dict, params: list[str]) -> dict:
    out = {}
    try:
        m = match_args(node, params)
    except ValueError:
        return out
    for f, a in m.items():
        if "value" in a:
            try:
                out[f] = rlit.to_python(rlit.read(a["value"]))
            except rlit.RLiteralError:
                pass
    return out


def describe(graph: dict, res: Result) -> dict:
    """{node id: {adds: [...], needs: [...], rows_in}} for the Zeal blocks."""
    blocks = zeal_blocks()
    nodes = nodes_by_id(graph)
    meta = _labels()
    out = {}
    # who derives what, walking up each stack
    for i, n in nodes.items():
        b = blocks.get(n.get("fn"))
        if b is None or n.get("type") != "call":
            continue
        spec = b.spec
        info = {}
        v = res.values.get(i)
        inp = res.values.get(n.get("input")) if n.get("input") else None
        args = block_args(spec, n, b.params)
        try:
            names = _derives(spec, args)
        except Exception:
            names = []
        if isinstance(v, pd.DataFrame):
            info["adds"] = [dict(name=c, label=(meta.get(c) or {}).get("label"), rule=(meta.get(c) or {}).get("rule"),
                                 **column_summary(v[c])) for c in names if c in v.columns]
            info["rows"] = int(len(v))
        if isinstance(inp, pd.DataFrame):
            info["rows_in"] = int(len(inp))
        # where the required columns come from: the nearest block above deriving them
        needs = []
        for c in spec["zeal"]["requires"]:
            j, src = n.get("input"), None
            while j and j in nodes:
                bj = blocks.get(nodes[j].get("fn"))
                if bj is not None:
                    try:
                        if c in _derives(bj.spec, block_args(bj.spec, nodes[j], bj.params)):
                            src = j
                            break
                    except Exception:
                        pass
                elif nodes[j].get("type") == "dataset":
                    src = j
                    break
                j = nodes[j].get("input")
            ok = isinstance(inp, pd.DataFrame) and c in inp.columns
            needs.append({"name": c, "from": src, "ok": bool(ok) if inp is not None else None})
        info["needs"] = needs
        out[i] = info
    return out


def preview(df: pd.DataFrame, n: int = 50) -> dict:
    meta = _labels()
    cols = [{"n": c, "l": (meta.get(c) or {}).get("label")} for c in df.columns]
    rows = [[_cell(v) for v in r] for r in df.head(n).itertuples(index=False)]
    return {"columns": cols, "rows": rows, "total": int(len(df))}
