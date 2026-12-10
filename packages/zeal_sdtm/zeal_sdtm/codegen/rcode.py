# SPDX-License-Identifier: MIT
"""A Zeal block graph as a standalone base-R program (no packages)."""
from __future__ import annotations

import json
import math
import re
from typing import Any

from .. import __version__
from ..compiler import plan
from .common import adam_spec, closure, hook_names, input_file, library, raw_columns, sdtm_spec

LIB = "zeal_lib.R"
MARKER = "#' @zeal"
CORE_SDTM = {"DM", "AE", "EX", "LB", "SUPPDM"}


def r_fn(fn: str) -> str:
    """Block name -> R function name: ``sdtm.dm_from_raw`` -> ``sdtm_dm_from_raw``."""
    return fn.replace(".", "_")


def r_str(s: str) -> str:
    return json.dumps(s, ensure_ascii=False)


def _scalar(v: Any) -> bool:
    return v is None or isinstance(v, (str, int, float, bool))


def r_lit(v: Any) -> str:
    """A Python value as an R literal: scalars, c(...) vectors and list(...) structures."""
    if v is None:
        return "NULL"
    if v is True:
        return "TRUE"
    if v is False:
        return "FALSE"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if math.isnan(v):
            return "NA_real_"
        if math.isinf(v):
            return "Inf" if v > 0 else "-Inf"
        return repr(v)
    if isinstance(v, str):
        return r_str(v)
    if isinstance(v, dict):
        if not v:
            return "list()"
        return "list(" + ", ".join(f"{r_str(str(k))} = {r_lit(x)}" for k, x in v.items()) + ")"
    if isinstance(v, (list, tuple)):
        if not v:
            return "character(0)"
        if all(_scalar(x) for x in v):
            return "c(" + ", ".join("NA" if x is None else r_lit(x) for x in v) + ")"
        return "list(" + ", ".join(r_lit(x) for x in v) + ")"
    raise TypeError(f"no R literal for {type(v).__name__}")


def r_vec(d: dict[str, Any]) -> str:
    """A lookup table as a named atomic vector: ``c("USA" = "North America", ...)``."""
    return "c(" + ", ".join(f"{r_str(str(k))} = {r_lit(x)}" for k, x in d.items()) + ")"


def _assign(name: str, value: str) -> str:
    return f"{name} <- {value}"


def _domain_spec(spec: Any) -> dict[str, Any]:
    """The engine view of a DomainSpec (see zl_map_domain / zl_validate_domain)."""
    s = sdtm_spec()["domains"][spec.domain]
    hooks = hook_names(spec)
    fields = []
    for f in spec.fields:
        fields.append({
            "var": f.var, "raw": f.raw, "kind": f.kind,
            "codes": dict(f.codes) if f.codes else None,
            "value": f.value,
        })
    findings = None
    if spec.findings is not None:
        fi = spec.findings
        findings = {
            "conversions": {f"{t}|{u}": {"unit": c[0], "factor": float(c[1]), "decimals": int(c[2]), "offset": float(c[3])}
                            for (t, u), c in fi.conversions.items()},
            "result_codes": {k: dict(v) for k, v in fi.result_codes.items()},
            "baseline_by": list(fi.baseline_by),
            "baseline": fi.baseline,
            "not_done": fi.not_done,
            "reason": fi.reason,
        }
    return {
        "domain": spec.domain,
        "raw_name": spec.raw_name,
        "raw_required": list(spec.raw_required),
        "dm_reads": spec.dm_reads,
        "variables": spec.variables,
        "spec_vars": list(s["vars"]),
        "keys": list(s["keys"]),
        "ct": dict(s.get("ct", {})),
        "required": list(spec.required),
        "fields": fields,
        "sort": list(spec.sort),
        "rank": {k: list(v) for k, v in spec.rank.items()},
        "study_days": [list(p) for p in spec.study_days],
        "epoch_from": spec.epoch_from,
        "findings": findings,
        "row_hook": hooks["row_hook"],
        "table_hook": hooks["table_hook"],
        "checks": hooks["checks"],
    }


def _r_list(d: dict[str, Any]) -> str:
    """A dict as list(...) keeping NULL members (R drops nothing written this way)."""
    items = []
    for k, v in d.items():
        if k == "fields":
            val = "list(\n    " + ",\n    ".join(
                "list(" + ", ".join(f"{kk} = {r_lit(vv)}" for kk, vv in f.items()) + ")" for f in v
            ) + "\n  )"
        elif k in ("findings", "ct", "rank", "result_codes", "conversions") and isinstance(v, dict):
            val = _r_list(v) if v else "list()"
        elif k == "study_days":
            val = "list(" + ", ".join(r_lit(p) for p in v) + ")"
        else:
            val = r_lit(v)
        name = k if re.fullmatch(r"[A-Za-z][A-Za-z0-9._]*", k) else r_str(k)
        items.append(f"{name} = {val}")
    return "list(\n  " + ",\n  ".join(items) + "\n)"


def _constants(used_text: str, engine_domains: list[str]) -> list[str]:
    from ..adam import ADSL_CARRY, REGIONS
    from ..sdtm_domains import DOMAINS, DS_DECODE, PHQ9_ITEMS, SC_TESTS, UNITS, VISIT_PLAN

    out: list[str] = []
    spec = sdtm_spec()["domains"]
    if "ZL_RAW_REQUIRED" in used_text:
        out.append(_assign("ZL_RAW_REQUIRED", r_lit(raw_columns())))
    if "ZL_SDTM" in used_text:
        core = {}
        for d in sorted(CORE_SDTM):
            sd = spec[d]
            core[d] = {"keys": sd["keys"], "vars": sd["vars"], "ct": sd.get("ct", {}), **({"qnams": sd["qnams"]} if "qnams" in sd else {})}
        out.append(_assign("ZL_SDTM", _r_list(core)))
    if "ZL_CODED" in used_text:
        out.append(_assign("ZL_CODED", r_lit({d: v.get("coded", []) for d, v in spec.items()})))
    if "ZL_UNITS_ALL" in used_text:
        out.append(_assign("ZL_UNITS_ALL", r_vec(UNITS)))
    if "ZL_DS_DECODE" in used_text:
        out.append(_assign("ZL_DS_DECODE", r_vec(DS_DECODE)))
    if "ZL_VISIT_PLAN" in used_text:
        out.append(_assign("ZL_VISIT_PLAN", r_vec({str(k): v for k, v in VISIT_PLAN.items()})))
    if "ZL_PHQ9_ITEMS" in used_text:
        out.append(_assign("ZL_PHQ9_ITEMS", r_lit(list(PHQ9_ITEMS))))
    if "ZL_SC_TESTS" in used_text:
        out.append(_assign("ZL_SC_TESTS", r_vec(SC_TESTS)))
    if "ZL_REGIONS" in used_text:
        out.append(_assign("ZL_REGIONS", r_vec(REGIONS)))
    if "ZL_ADSL_CARRY" in used_text:
        out.append(_assign("ZL_ADSL_CARRY", r_lit(ADSL_CARRY)))
    if "ZL_ADAM" in used_text:
        adam = {}
        for ds in ("ADSL", "ADAE"):
            a = adam_spec(ds)
            adam[ds] = {
                "keys": a["keys"],
                "variables": [{"name": v["name"], "type": v["type"], "core": v["core"], "codelist": v.get("codelist")}
                              for v in a["variables"]],
            }
        lines = []
        for ds, a in adam.items():
            vars_ = ",\n    ".join(
                "list(" + ", ".join(f"{k} = {r_lit(x)}" for k, x in v.items()) + ")" for v in a["variables"]
            )
            lines.append(f"  {ds} = list(keys = {r_lit(a['keys'])}, variables = list(\n    {vars_}\n  ))")
        out.append("ZL_ADAM <- list(\n" + ",\n".join(lines) + "\n)")
    if engine_domains:
        out.append("ZL_DOMAIN_SPECS <- list()")
        for d in engine_domains:
            out.append(f"ZL_DOMAIN_SPECS${d} <- " + _r_list(_domain_spec(DOMAINS[d])))
    return out


def to_r(graph: dict[str, Any], *, title_comment: bool = True) -> str:
    """Compile a Zeal block graph into a standalone base-R script."""
    from ..sdtm_domains import DOMAINS

    pl = plan(graph)
    lib = library(LIB, MARKER)
    wanted: list[str] = ["zl_core"]
    engine: list[str] = []
    missing_impl: set[str] = set()
    for st in pl.steps:
        if st.kind != "call":
            continue
        name = r_fn(st.fn)
        m = re.fullmatch(r"sdtm_(?:validate_)?([a-z]+)(?:_from_raw)?", name)
        dom = m.group(1).upper() if m else None
        if dom in DOMAINS:
            if dom not in engine:
                engine.append(dom)
            wanted.append("zl_domain_engine")
            for sec in (f"zl_hook_{dom.lower()}", f"zl_check_{dom.lower()}"):
                if sec in lib:
                    wanted.append(sec)
        elif name in lib:
            wanted.append(name)
        else:
            missing_impl.add(st.fn)
    sections = closure(lib, wanted)
    body = "\n\n".join(lib[s].text for s in sections)

    lines: list[str] = []
    if title_comment:
        lines += [
            f"# Zeal SDTM: {pl.title}",
            f"# Generated by zeal_sdtm {__version__}: base R only (no packages), the same rules as the Zeal blocks,",
            "# for double programming and review. Run with: Rscript <this file>",
            "#",
            "# Inputs : raw EDC CSVs in ZEAL_RAW_DIR (default raw_edc), SDTM CSVs in ZEAL_SDTM_DIR (default sdtm),",
            "#          ADaM CSVs in ZEAL_ADAM_DIR (default adam).",
            "# Outputs: set ZEAL_OUT_DIR to write every named dataset as CSV.",
            "",
        ]
    lines += [
        'zl_dirs <- c(raw = Sys.getenv("ZEAL_RAW_DIR", "raw_edc"), sdtm = Sys.getenv("ZEAL_SDTM_DIR", "sdtm"),',
        '             adam = Sys.getenv("ZEAL_ADAM_DIR", "adam"))',
        'zl_out_dir <- Sys.getenv("ZEAL_OUT_DIR", "")',
        "",
        "# ---- Zeal block library (the sections this pipeline uses) ----",
        "",
    ]
    lines += _constants(body, engine)
    lines += ["", body, ""]
    for d in engine:
        lo = d.lower()
        lines.append(f"sdtm_{lo}_from_raw <- function(data, dm) zl_map_domain(ZL_DOMAIN_SPECS${d}, data, dm)")
        lines.append(f"sdtm_validate_{lo} <- function(data) zl_validate_domain(ZL_DOMAIN_SPECS${d}, data)")
    lines += ["", "# ---- inputs ----"]
    for ds in pl.datasets:
        folder, fname = input_file(ds)
        lines.append(f'{ds} <- zl_read_csv(file.path(zl_dirs[["{folder}"]], "{fname}"))')
    lines += ["", "# ---- pipeline ----"]
    for st in pl.steps:
        if st.kind == "rawcode":
            lines.append(f"# unsupported raw code node: {st.code}")
            continue
        if st.note:
            lines.append("# " + st.note)
        if st.kind == "skip":
            lines.append(f"# skipped: {st.fn}()")
            if st.source:
                lines.append(f"{st.target} <- {st.source}")
            continue
        if st.kind == "unimplemented" or st.fn in missing_impl:
            lines.append(f'stop("no R implementation of {st.fn}()")')
            continue
        parts: list[str] = []
        for a in st.args:
            if a.kind == "input":
                parts.append(a.var or "")
            elif a.kind == "ref":
                parts.append(f"{a.formal} = {a.var}")
            elif a.kind == "unconnected":
                parts.append(f"{a.formal} = NULL  # not connected")
            elif a.kind == "value":
                parts.append(f"{a.formal} = {a.raw if a.raw is not None else r_lit(a.value)}")
            else:
                parts.append(f"{a.formal} = NULL  # not a literal: {json.dumps(a.raw, ensure_ascii=False)}")
        call = f"{r_fn(st.fn)}(" + ", ".join(parts) + ")"
        if len(st.target) + len(call) + 4 <= 100 and not any("#" in p for p in parts):
            lines.append(f"{st.target} <- {call}")
        else:
            lines.append(f"{st.target} <- {r_fn(st.fn)}(\n  " + ",\n  ".join(parts) + "\n)")
        if st.snapshot:
            lines.append(f"{st.snapshot} <- {st.target}")
    outputs = dict(pl.named)
    if pl.result and pl.result not in outputs.values():
        outputs["result"] = pl.result
    lines += ["", "# ---- outputs ----", "if (nzchar(zl_out_dir)) {", "  dir.create(zl_out_dir, showWarnings = FALSE, recursive = TRUE)"]
    for name, var in outputs.items():
        lines.append(f'  zl_write_csv({var}, file.path(zl_out_dir, "{name}.csv"))')
    lines.append("}")
    return "\n".join(lines).rstrip() + "\n"
