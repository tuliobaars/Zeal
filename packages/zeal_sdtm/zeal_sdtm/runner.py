# SPDX-License-Identifier: MIT
"""Block graph runner with strict block contract enforcement and caching."""
from __future__ import annotations

import datetime as dt
import hashlib
import inspect
import json
import time
from dataclasses import dataclass, field
from typing import Any

from . import adam, compiler, rlit, sdtm
from .blocks import all_blocks
from .graph import deps, match_args, nodes_by_id, topo_order
from .table import Table, format_cell, schema_key, schema_of


class BlockContractError(RuntimeError):
    """A block violated its declared contract (rows, derives, or column immutability)."""


@dataclass
class Result:
    """Result of executing a Zeal block graph."""

    status: dict[str, Any]
    values: dict[str, Table] = field(default_factory=dict)
    order: list[str] = field(default_factory=list)

    def value(self, node_id: str) -> Table | None:
        return self.values.get(node_id)

    @property
    def result(self) -> Table | None:
        rid = self.status.get("result")
        return self.values.get(rid) if rid else None


def _default(spec: dict[str, Any], name: str) -> Any:
    fn = all_blocks()[spec["fn"]].impl
    p = inspect.signature(fn).parameters.get(name)
    return None if p is None or p.default is inspect.Parameter.empty else p.default


def _derives(spec: dict[str, Any], kwargs: dict[str, Any]) -> list[str]:
    d = spec["zeal"]["derives"]
    if isinstance(d, dict):
        v = kwargs.get(d["arg"])
        if v is None:
            v = _default(spec, d["arg"])
        names = [v] if isinstance(v, str) else list(v or [])
        if d.get("suffixes"):
            return [n + sfx for n in names for sfx in d["suffixes"]]
        return names
    return list(d)


def starts(spec: dict[str, Any]) -> bool:
    """True if the block reads its piped input as a raw/source dataset."""
    return any(r["arg"] == spec["formals"][0] for r in spec["zeal"]["reads"])


def _check_contract(spec: dict[str, Any], inp: Table | None, kwargs: dict[str, Any], out: Any) -> None:
    z = spec["zeal"]
    if not isinstance(out, Table):
        raise BlockContractError(f"{spec['fn']} did not return a Table")
    rows = z["rows"]
    if rows == "preserve" and inp is not None:
        if out.nrows != inp.nrows:
            raise BlockContractError(
                f"{spec['fn']} changed the number of rows ({inp.nrows} -> {out.nrows}) but promises to keep them"
            )
        if "USUBJID" in inp and "USUBJID" in out and inp["USUBJID"] != out["USUBJID"]:
            raise BlockContractError(f"{spec['fn']} reordered the subjects")
    if rows == "subject" and "USUBJID" in out and any(out.duplicated("USUBJID")):
        raise BlockContractError(f"{spec['fn']} returned more than one row per subject")

    derives = _derives(spec, kwargs)
    missing = [c for c in derives if c not in out]
    if missing:
        raise BlockContractError(f"{spec['fn']} declares {', '.join(missing)} but did not derive them")
    if inp is not None and not starts(spec):
        new = [c for c in out.columns if c not in inp]
        undeclared = [c for c in new if c not in derives]
        if undeclared:
            raise BlockContractError(f"{spec['fn']} added columns it does not declare: {', '.join(undeclared)}")
        if rows == "preserve":
            for c in inp.columns:
                if c in derives or c not in out:
                    continue
                if not inp.column_equals(c, out) and not (z["stage"] == "finish" and _same_values(inp[c], out[c])):
                    raise BlockContractError(f"{spec['fn']} changed {c}, which it does not derive")


def _canon(v: Any) -> Any:
    """A value as text / number, so a finish block that only conforms types is not a change."""
    if v is None or (isinstance(v, float) and v != v) or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, (dt.date, dt.datetime)):
        return format_cell(v)
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return str(v)


def _same_values(a: list[Any], b: list[Any]) -> bool:
    """Same values once types are set aside ("2024-05-28T09:30:00" == datetime(2024, 5, 28, 9, 30), "45" == 45)."""
    return len(a) == len(b) and all(_canon(x) == _canon(y) for x, y in zip(a, b))


def _node_key(n: dict[str, Any], up_keys: list[str], data_version: str) -> str:
    sem = {k: n.get(k) for k in ("type", "fn", "args", "off", "dataset", "code", "input")}
    sem["input"] = None
    if n.get("type") == "dataset":
        sem["version"] = data_version
    return hashlib.sha1(json.dumps([sem, up_keys], sort_keys=True, default=str).encode("utf-8")).hexdigest()


def default_labels() -> dict[str, str]:
    """Combine SDTM (all 19 domains) and ADaM ADSL/ADAE variable labels."""
    from .sdtm_domains import DOMAINS

    labels: dict[str, str] = {}
    for spec in DOMAINS.values():
        labels.update(spec.label_map)
    labels.update(sdtm.LB_LABELS)
    labels.update(sdtm.EX_LABELS)
    labels.update(sdtm.AE_LABELS)
    labels.update(sdtm.DM_LABELS)
    for ds in ("adae", "adsl"):
        labels.update({v["name"]: v["label"] for v in adam.spec_of(ds)["variables"]})
    return labels


def run(
    graph: dict[str, Any],
    datasets: dict[str, Table],
    rev: int = 0,
    labels: dict[str, str] | None = None,
    cache: dict[str, Any] | None = None,
    data_version: str = "",
    code: tuple[str, ...] | list[str] = (),
) -> Result:
    """Evaluate a Zeal block graph block by block and emit a ``zeal-status/1`` report.

    The report always carries the Python script (``code_python``); ``code=("r", "sas")``
    adds the standalone R (``code_r``) and SAS (``code_sas``) programs.
    """
    started = time.perf_counter()
    blocks = all_blocks()
    nodes = nodes_by_id(graph)
    order, cycle = topo_order(graph)
    lab = default_labels() if labels is None else labels

    st: dict[str, dict[str, Any]] = {}
    values: dict[str, Table] = {}
    schemas: dict[str, list[dict[str, Any]]] = {}
    for nid in cycle:
        st[nid] = {"state": "error", "error": "This block is part of a loop: a block cannot depend on itself."}

    def record_ok(
        nid: str,
        val: Table,
        t0: float,
        warnings_list: list[str] | None = None,
        var: str | None = None,
        kind: str = "data",
    ) -> None:
        sch = schema_of(val, lab)
        k = schema_key(sch)
        schemas[k] = sch
        entry: dict[str, Any] = {
            "state": "ok",
            "ms": round((time.perf_counter() - t0) * 1000),
            "kind": kind,
            "rows": int(val.nrows),
            "cols": int(val.ncols),
            "schema": k,
        }
        if var:
            entry["var"] = var
        if warnings_list:
            entry["warnings"] = list(warnings_list)
        st[nid] = entry
        values[nid] = val
        if cache is not None and nid in keys:
            cache[keys[nid]] = (
                val,
                {ck: cv for ck, cv in entry.items() if ck not in ("ms", "var")},
                sch,
            )

    keys: dict[str, str] = {}
    for nid in order:
        n = nodes[nid]
        t0 = time.perf_counter()
        up = [d for d in deps(n) if d in nodes]
        if any(st.get(d, {}).get("state") != "ok" for d in up):
            st[nid] = {"state": "blocked"}
            continue
        keys[nid] = _node_key(n, [keys.get(d, "") for d in up], data_version)
        hit = cache.get(keys[nid]) if cache is not None else None
        if hit is not None:
            val, s_cached, sch = hit
            values[nid] = val
            st[nid] = dict(s_cached, ms=0, cached=True)
            # the same var as an uncached run: the node's name, or a dataset node's dataset
            var = n.get("name") or (n.get("dataset") if n.get("type") == "dataset" else None)
            if var:
                st[nid]["var"] = var
            if sch:
                schemas[s_cached["schema"]] = sch
            continue

        typ = n.get("type")
        if typ == "dataset":
            name = n.get("dataset")
            if name in datasets:
                record_ok(nid, datasets[name], t0, var=name)
            else:
                st[nid] = {"state": "error", "error": f"The dataset {name} is not available in this app."}
            continue

        if n.get("off"):
            if n.get("input") and n["input"] in values:
                record_ok(nid, values[n["input"]], t0, var=n.get("name"))
            else:
                st[nid] = {"state": "blocked"}
            continue

        if typ in ("expr", "code"):
            st[nid] = {"state": "error", "error": "Raw code blocks are not supported in the pure-Python v1 runtime."}
            continue

        fn = n.get("fn") or ""
        b = blocks.get(fn)
        if b is None:
            st[nid] = {"state": "error", "error": f"Unknown block: {fn}"}
            continue

        spec = b.spec
        try:
            matched = match_args(n, b.params)
            kwargs: dict[str, Any] = {}
            for formal, a in matched.items():
                if formal not in b.params:
                    raise ValueError(f"{fn}() has no argument {formal}")
                if a.get("ref") is not None:
                    kwargs[formal] = values[a["ref"]]
                elif "ref" in a:
                    raise ValueError(f"the wire of {formal} is not connected")
                else:
                    try:
                        kwargs[formal] = rlit.to_python(rlit.read(a.get("value")))
                    except rlit.RLiteralError as exc:
                        raise ValueError(
                            f"argument {formal} is R code, not a value Zeal can read ({exc})"
                        ) from None

            inp: Table | None = None
            if spec["input"]:
                if n.get("input"):
                    inp = values[n["input"]]
                elif b.params[0] in kwargs:
                    inp = kwargs.pop(b.params[0])
                else:
                    raise ValueError("this block needs a block above it (its input)")

            for r in spec["zeal"]["reads"]:
                src = inp if r["arg"] == b.params[0] else kwargs.get(r["arg"])
                if src is None:
                    if r["arg"] != b.params[0]:
                        raise ValueError(f"connect {r['domain']} to {r['arg']}")
                    continue
                miss = [v for v in r["vars"] if v not in src]
                if miss:
                    raise ValueError(f"{r['domain']} is missing variables: {', '.join(miss)}")

            if inp is not None:
                miss_req = [c for c in spec["zeal"]["requires"] if c not in inp]
                if miss_req:
                    raise ValueError(
                        f"the rows above lack {', '.join(miss_req)}: add the block(s) deriving them first"
                    )

            token, sink = adam.collecting()
            try:
                out = b.impl(inp, **kwargs) if spec["input"] else b.impl(**kwargs)
            finally:
                adam.stop_collecting(token)

            _check_contract(spec, inp, kwargs, out)
            # summary tables (TLG) are "table" outputs in the Zeal status; datasets are "data"
            record_ok(nid, out, t0, sink, var=n.get("name"), kind="table" if spec.get("cat") == "analyze" else "data")
        except BlockContractError as exc:
            st[nid] = {"state": "error", "error": f"Contract broken: {exc}"}
        except (adam.BlockError, sdtm.EDCLoadError, ValueError, KeyError) as exc:
            st[nid] = {"state": "error", "error": str(exc).strip("'\"")}
        except Exception as exc:  # noqa: BLE001 - a failing block must not stop the other blocks and lanes
            st[nid] = {"state": "error", "internal": True,
                       "error": f"internal error in {fn}: {type(exc).__name__}: {exc}"}

    result_id = graph.get("result")
    if not result_id or result_id not in nodes:
        named = [nid for nid in order if nodes[nid].get("name") == "result"]
        sinks = [
            nid
            for nid in order
            if not any(nid in deps(nodes[j]) for j in nodes) and nodes[nid].get("type") != "code"
        ]
        result_id = named[-1] if named else (sinks[-1] if sinks else None)

    try:
        py_code = compiler.to_python(graph)
    except Exception as exc:  # noqa: BLE001 - the run result matters more than its code view
        py_code = f"# no Python script for this board: {type(exc).__name__}: {exc}\n"
    status: dict[str, Any] = {
        "rev": rev,
        "nodes": st,
        "result": result_id,
        "schemas": schemas,
        "native": True,
        "code": py_code,
        "code_python": py_code,
        "zeal": {"runtime": "python", "schema": "zeal-status/1", "seconds": round(time.perf_counter() - started, 4)},
    }
    for lang in code:
        lang = str(lang).lower()
        if lang not in ("r", "sas"):
            continue
        try:
            from .codegen import to_code

            status[f"code_{lang}"] = to_code(graph, lang)
        except Exception as exc:  # noqa: BLE001 - the board shows why no code was generated
            status[f"code_{lang}"] = ("# " if lang == "r" else "/* ") + f"no {lang.upper()} program: {exc}" + ("" if lang == "r" else " */")
    return Result(status=status, values=values, order=order)


def _column_summary(name: str, values: list[Any], labels: dict[str, str], rules: dict[str, str]) -> dict[str, Any]:
    non_null = [v for v in values if v is not None and not (isinstance(v, float) and v != v)]
    filled = len(non_null)
    missing = len(values) - filled
    entry: dict[str, Any] = {
        "name": name,
        "label": labels.get(name, ""),
        "rule": rules.get(name, ""),
        "filled": filled,
        "missing": missing,
        "distinct": 0,
    }
    if not non_null:
        return entry
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in non_null):
        entry["distinct"] = len(set(non_null))
        entry["range"] = [min(non_null), max(non_null)]
    else:
        counts: dict[str, int] = {}
        for v in non_null:
            s = v.isoformat() if hasattr(v, "isoformat") else str(v)
            counts[s] = counts.get(s, 0) + 1
        entry["distinct"] = len(counts)
        top = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
        entry["values"] = [[k, c] for k, c in top]
    return entry


def block_info(graph: dict[str, Any], result: Result) -> dict[str, dict[str, Any]]:
    """Compute per-node inspector metadata (rows_in, needs, adds with distributions)."""
    blocks = all_blocks()
    nodes = nodes_by_id(graph)
    labels = default_labels()
    rules: dict[str, str] = {}
    for ds in ("adsl", "adae"):
        for v in adam.spec_of(ds)["variables"]:
            rules[v["name"]] = v.get("rule", "")

    # Track where each column was produced along the graph order
    origin: dict[str, str] = {}
    for nid in result.order:
        val = result.values.get(nid)
        if not isinstance(val, Table):
            continue
        for c in val.columns:
            origin.setdefault(c, nid)

    out: dict[str, dict[str, Any]] = {}
    for nid, n in nodes.items():
        if n.get("type") != "call":
            continue
        try:
            out[nid] = _node_info(n, blocks.get(n.get("fn") or ""), result, origin, labels, rules)
        except Exception as exc:  # noqa: BLE001 - one inspector panel must not break the others
            out[nid] = {"needs": [], "adds": [], "error": f"{type(exc).__name__}: {exc}"}
    return out


def _node_info(n: dict[str, Any], b: Any, result: Result, origin: dict[str, str], labels: dict[str, str],
               rules: dict[str, str]) -> dict[str, Any]:
    """Inspector metadata of one block: rows in, the variables it needs, the columns it adds."""
    nid = n["id"]
    val = result.values.get(nid)
    inp_id = n.get("input")
    inp_val = result.values.get(inp_id) if inp_id else None

    needs: list[dict[str, Any]] = []
    if b is not None:
        for req in b.spec["zeal"]["requires"]:
            ok = isinstance(inp_val, Table) and req in inp_val
            needs.append({"name": req, "from": origin.get(req), "ok": ok})

    adds: list[dict[str, Any]] = []
    if isinstance(val, Table):
        if isinstance(inp_val, Table) and not (b and starts(b.spec)):
            added_cols = [c for c in val.columns if c not in inp_val]
        else:
            added_cols = list(val.columns)
        for c in added_cols:
            adds.append(_column_summary(c, val[c], labels, rules))

    info: dict[str, Any] = {"needs": needs, "adds": adds}
    if isinstance(inp_val, Table):
        info["rows_in"] = inp_val.nrows
    return info
