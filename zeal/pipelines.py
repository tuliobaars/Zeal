# SPDX-License-Identifier: MIT
"""Pipelines as canvas graphs: ADSL from SDTM, ADAE from AE and ADSL, and a
study (both, ADAE reading the ADSL built above it).

A pipeline is a Gen 4 graph (version 1, R/blocks_graph.R) whose blocks are
Zeal's; each dataset is one stack (a lane on the pipeline board), read in the
order of the stages (zeal/registry.py STAGES):

ADSL   DM > ADSL from DM > Supplemental qualifiers (SUPPDM) > Treatment
       variables > Treatment dates (EX) > Population flags (DS) > Disposition
       (DS) > Death (AE, DS) > Baseline height and weight (VS) > Age group >
       Geographic region > Finish the dataset
ADAE   AE > ADAE from AE > Subject data from ADSL > Treatment of the record >
       Event dates > Treatment-emergent > Analysis flag > First occurrences >
       SMQ01 > SMQ02 > CQ01 > Finish the dataset
ADLB   LB > ADLB from LB > Parameters > Subject data from ADSL > Treatment of
       the record > Analysis dates and visits > On treatment > Analysis record
       per visit > Reference range indicator > Toxicity grade > Baseline >
       Change from baseline > Shift from baseline > Finish the dataset
"""
from __future__ import annotations

from . import rlit
from .adae import ADSL_CARRY, CQ01, SMQ01, SMQ02
from .adam import REGIONS


class _Graph:
    def __init__(self, title, template, type_="Dataset"):
        self.nodes = []
        self.title, self.template, self.type = title, template, type_
        self.data = {}

    def add(self, node):
        node["id"] = f"n{len(self.nodes) + 1}"
        node["order"] = len(self.nodes) + 1
        self.nodes.append(node)
        return node["id"]

    def dataset(self, name):
        if name not in self.data:
            self.data[name] = self.add({"type": "dataset", "dataset": name})
        return self.data[name]

    def call(self, fn, input_id, *, var=None, note=None, **args):
        """A block; `var`: the variable of its value (the node's name); the
        other keywords are the block's arguments (a block may have one called name)."""
        out = []
        for k, v in args.items():
            if isinstance(v, _Ref):
                out.append({"name": k, "ref": v.id})
            else:
                out.append({"name": k, "value": rlit.write(v)})
        n = {"type": "call", "fn": fn, "args": out, "input": input_id, "op": "%>%"}
        if var:
            n["name"] = var
        if note:
            n["note"] = note
        return self.add(n)

    def graph(self, result):
        return {"version": 1, "packages": [], "nodes": self.nodes, "result": result, "template": self.template,
                "title": self.title, "type": self.type}


class _Ref:
    def __init__(self, id_):
        self.id = id_


def _adsl_stack(g: _Graph, age_cutoffs=45, death_days=30, regions=None, screen_failures=False):
    D = {d: g.dataset(d) for d in ("DM", "SUPPDM", "EX", "DS", "AE", "VS")}
    x = g.call("adam.adsl_from_dm", D["DM"], note="ADSL: one row per randomised subject, from DM" if not screen_failures else
               "ADSL: one row per screened subject (screen failures kept), from DM", screen_failures=bool(screen_failures))
    x = g.call("adam.merge_supp", x, supp=_Ref(D["SUPPDM"]), qnams=["STRATA1", "STRATA2", "BMRKR1", "BMRKR2"], numeric=["BMRKR1"])
    x = g.call("adam.derive_trt_vars", x)
    x = g.call("adam.derive_trt_dates", x, ex=_Ref(D["EX"]))
    x = g.call("adam.derive_pop_flags", x, ds=_Ref(D["DS"]))
    x = g.call("adam.derive_disposition", x, ds=_Ref(D["DS"]))
    x = g.call("adam.derive_death", x, ae=_Ref(D["AE"]), ds=_Ref(D["DS"]), days=death_days)
    x = g.call("adam.derive_baseline_vitals", x, vs=_Ref(D["VS"]))
    x = g.call("adam.derive_age_group", x, cutoffs=age_cutoffs)
    x = g.call("adam.derive_region", x, mapping=dict(regions or REGIONS))
    return g.call("adam.finalize", x, var="adsl", dataset="ADSL")


def _adae_stack(g: _Graph, adsl_id, window=30, queries=True):
    ae = g.dataset("AE")
    x = g.call("adam.adae_from_ae", ae, note="ADAE: one row per adverse event, from AE")
    x = g.call("adam.merge_adsl", x, adsl=_Ref(adsl_id), vars=list(ADSL_CARRY))
    x = g.call("adam.derive_trt_period", x)
    x = g.call("adam.derive_ae_dates", x)
    x = g.call("adam.derive_trtemfl", x, window=window)
    x = g.call("adam.derive_anl01fl", x, flag="TRTEMFL")
    x = g.call("adam.derive_occurrence", x)
    if queries:
        for q in (SMQ01, SMQ02):
            x = g.call("adam.derive_smq", x, prefix=q["prefix"], name=q["name"], scope=q["scope"], terms=q["terms"])
        x = g.call("adam.derive_cq", x, prefix=CQ01["prefix"], name=CQ01["name"], terms=CQ01["terms"])
    return g.call("adam.finalize", x, var="adae", dataset="ADAE")


def _adlb_stack(g: _Graph, adsl_id, window=30):
    from .adlb import ADSL_CARRY_LB, PARAM_ORDER
    lb = g.dataset("LB")
    x = g.call("adam.adlb_from_lb", lb, note="ADLB: one row per laboratory result, from LB")
    x = g.call("adam.derive_param", x, order=list(PARAM_ORDER))
    x = g.call("adam.merge_adsl", x, adsl=_Ref(adsl_id), vars=list(ADSL_CARRY_LB))
    x = g.call("adam.derive_trt_period", x)
    x = g.call("adam.derive_lb_dates", x)
    x = g.call("adam.derive_ontrtfl", x, window=window)
    x = g.call("adam.derive_lb_anl01fl", x)
    x = g.call("adam.derive_anrind", x)
    x = g.call("adam.derive_lb_toxgr", x)
    x = g.call("adam.derive_lb_baseline", x)
    x = g.call("adam.derive_chg", x)
    x = g.call("adam.derive_shift", x)
    return g.call("adam.finalize", x, var="adlb", dataset="ADLB")


def adlb_graph(window=30, template="ZEAL_ADLB", title="ADLB: Laboratory Analysis Dataset, from LB and ADSL") -> dict:
    """ADLB alone: ADSL is a dataset of the runtime (built by the ADSL pipeline)."""
    g = _Graph(title, template)
    adsl = g.dataset("ADSL")
    return g.graph(_adlb_stack(g, adsl, window))


def lab_study_graph(age_cutoffs=45, window=30, template="ZEAL_STUDY_LAB",
                    title="A study's subjects, adverse events and labs: ADSL, ADAE and ADLB from SDTM") -> dict:
    """ADSL, then ADAE and ADLB reading it: three lanes, one graph (its result: ADLB)."""
    g = _Graph(title, template)
    adsl = _adsl_stack(g, age_cutoffs)
    _adae_stack(g, adsl, window)
    return g.graph(_adlb_stack(g, adsl, window))


def adsl_graph(age_cutoffs=45, death_days=30, regions=None, template="ZEAL_ADSL",
               title="ADSL: Subject-Level Analysis Dataset, from SDTM", screen_failures=False) -> dict:
    g = _Graph(title, template)
    return g.graph(_adsl_stack(g, age_cutoffs, death_days, regions, screen_failures))


def adae_graph(window=30, template="ZEAL_ADAE", title="ADAE: Adverse Events Analysis Dataset, from AE and ADSL", queries=True) -> dict:
    """ADAE alone: ADSL is a dataset of the runtime (built by the ADSL pipeline)."""
    g = _Graph(title, template)
    adsl = g.dataset("ADSL")
    return g.graph(_adae_stack(g, adsl, window, queries))


def study_graph(age_cutoffs=45, window=30, template="ZEAL_STUDY",
                title="A safety study: ADSL and ADAE from SDTM") -> dict:
    """ADSL, then ADAE reading it: two lanes, one graph."""
    g = _Graph(title, template)
    adsl = _adsl_stack(g, age_cutoffs)
    adae = _adae_stack(g, adsl, window)
    return g.graph(adae)


def blank_graph(dataset="ADSL") -> dict:
    """Only the start and the end: the board shows the empty regions between."""
    g = _Graph(f"{dataset}: an empty board", f"ZEAL_BLANK_{dataset}")
    if dataset == "ADSL":
        x = g.call("adam.adsl_from_dm", g.dataset("DM"), screen_failures=False)
        return g.graph(g.call("adam.finalize", x, var="adsl", dataset="ADSL"))
    x = g.call("adam.adae_from_ae", g.dataset("AE"))
    x = g.call("adam.merge_adsl", x, adsl=_Ref(g.dataset("ADSL")), vars=list(ADSL_CARRY))
    return g.graph(g.call("adam.finalize", x, var="adae", dataset="ADAE"))


def lab_analysis_records(base: dict) -> tuple[dict, str]:
    """A lab study graph with ADLB's analysis records after its Finish block: the records ANL01FL marks (one per
    subject, parameter and visit window), the visits a factor in their order (BASELINE, WEEK 2, ...), as a lab
    table reads them. (graph, the node giving them)."""
    import copy
    from .adlb import WINDOWS
    g = copy.deepcopy(base)
    fin = next(n["id"] for n in g["nodes"] if n.get("fn") == "adam.finalize" and any(
        a["name"] == "dataset" and a.get("value") == '"ADLB"' for a in n["args"]))
    levels = ", ".join(f'"{w}"' for w in ["BASELINE"] + [x[0] for x in WINDOWS])
    k = len(g["nodes"])
    f = {"id": f"n{k + 1}", "order": k + 1, "type": "call", "fn": "filter", "input": fin, "op": "%>%",
         "args": [{"name": "", "value": 'ANL01FL == "Y"'}], "note": "The analysis records: one per subject, parameter and visit"}
    m = {"id": f"n{k + 2}", "order": k + 2, "type": "call", "fn": "mutate", "input": f["id"], "op": "%>%",
         "args": [{"name": "AVISIT", "value": f"factor(AVISIT, levels = c({levels}))"}], "name": "adlb_anl",
         "note": "The analysis visits in their order"}
    g["nodes"] += [f, m]
    return g, m["id"]


def with_output(base: dict, tid: str, template: str, title: str, provides: dict | None = None) -> dict:
    """A pipeline and an output read from what it builds: the TLG Catalog's
    template `tid`, its ADSL and ADAE the pipeline's (their datasets replaced
    by the pipeline's Finish blocks); its other datasets (ADTTE, ...) as they
    are. One canvas from SDTM to the table: the dataflow, left to right."""
    import copy
    from .templates import tlg_graph_of
    g = copy.deepcopy(base)
    t = copy.deepcopy(tlg_graph_of(tid))
    fin = {}
    for n in g["nodes"]:
        if n.get("fn") == "adam.finalize":
            fin[next(a["value"].strip('"') for a in n["args"] if a["name"] == "dataset")] = n["id"]
    fin.update(provides or {})  # a dataset read from another node than its Finish block (e.g. its analysis records)
    idmap = {}
    for n in t["nodes"]:
        idmap[n["id"]] = fin[n["dataset"]] if n.get("type") == "dataset" and n.get("dataset") in fin else f"n{len(g['nodes']) + len(idmap) + 1}"
    k = len(g["nodes"])
    for n in t["nodes"]:
        if n.get("type") == "dataset" and n.get("dataset") in fin:
            continue
        m = dict(n, id=idmap[n["id"]])
        k += 1
        m["order"] = k
        if m.get("input"):
            m["input"] = idmap[m["input"]]
        m["args"] = [dict(a, ref=idmap[a["ref"]]) if a.get("ref") else a for a in m.get("args", [])]
        g["nodes"].append(m)
    g["result"] = idmap[t["result"]]
    pk = lambda p: [p] if isinstance(p, str) else list(p or [])  # noqa: E731 (one package: a string, as R's JSON unboxes it)
    g["packages"] = sorted(set(pk(g.get("packages"))) | set(pk(t.get("packages"))))
    g["template"], g["title"], g["type"] = template, title, t.get("type", "Table")
    return g
