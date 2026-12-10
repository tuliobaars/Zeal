# SPDX-License-Identifier: MIT
"""Block graph utilities, validation, and built-in SDTM / ADaM pipeline graphs."""
from __future__ import annotations

from typing import Any

from . import rlit
from .adam import ADSL_CARRY, CQ01, REGIONS, SMQ01, SMQ02
from .sdtm_derive import DY_VARS, SEQ_KEYS
from .sdtm_domains import DOMAIN_GROUPS, DOMAINS

EXTENDED_DOMAINS: tuple[str, ...] = tuple(DOMAINS)
DOMAIN_TITLES: dict[str, str] = {
    "DM": "Demographics", "SUPPDM": "Supplemental Qualifiers for DM", "AE": "Adverse Events", "EX": "Exposure",
    "LB": "Laboratory Test Results",
    **{d: spec.title for d, spec in DOMAINS.items()},
}

#: Gallery sections, in order.
TEMPLATE_CATEGORIES: tuple[str, ...] = ("Start here", "End to end", "SDTM", "ADaM")

#: Template the homepage board opens by default, and the SDTM domains its preview loads.
HOMEPAGE_TEMPLATE = "ZEAL_SDTM_STUDY"
HOMEPAGE_DOMAINS: tuple[str, ...] = ("DM", "AE")


def nodes_by_id(graph: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {n["id"]: n for n in graph.get("nodes", [])}


def deps(node: dict[str, Any]) -> list[str]:
    out: list[str] = []
    if node.get("input"):
        out.append(node["input"])
    for a in node.get("args") or []:
        if a.get("ref"):
            out.append(a["ref"])
    return out


def topo_order(graph: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Deterministic topological evaluation order plus any cycle node IDs."""
    nodes = nodes_by_id(graph)
    pending = {nid: [d for d in deps(n) if d in nodes] for nid, n in nodes.items()}
    order: list[str] = []
    done: set[str] = set()

    def sort_key(nid: str) -> tuple[float, str]:
        return (nodes[nid].get("order", 0), nid)

    while True:
        ready = [nid for nid, ds in pending.items() if nid not in done and all(d in done for d in ds)]
        if not ready:
            break
        pick = min(ready, key=sort_key)
        order.append(pick)
        done.add(pick)
    cycle = [nid for nid in nodes if nid not in done]
    return order, cycle


def match_args(node: dict[str, Any], formals: list[str]) -> dict[str, dict[str, Any]]:
    """Bind named and positional block arguments against the function's formal parameters."""
    out: dict[str, dict[str, Any]] = {}
    named = [a for a in node.get("args") or [] if a.get("name")]
    unnamed = [a for a in node.get("args") or [] if not a.get("name")]
    for a in named:
        out[a["name"]] = a
    free = [f for f in formals if f not in out and f != "..."]
    if node.get("input") and free:
        free = free[1:]
    for a, f in zip(unnamed, free):
        out[f] = a
    if len(unnamed) > len(free):
        raise ValueError("too many unnamed arguments")
    return out


def validate_graph(graph: dict[str, Any]) -> list[str]:
    """Return a list of structural validation issues (empty when graph is valid)."""
    issues: list[str] = []
    if not isinstance(graph, dict):
        return ["graph must be a dict"]
    if graph.get("version") != 1:
        issues.append(f"unsupported graph version: {graph.get('version')!r}")
    nodes = graph.get("nodes")
    if not isinstance(nodes, list):
        issues.append("graph.nodes must be a list")
        return issues
    seen: set[str] = set()
    for n in nodes:
        nid = n.get("id")
        if not isinstance(nid, str) or not nid:
            issues.append("node missing string id")
            continue
        if nid in seen:
            issues.append(f"duplicate node id: {nid}")
        seen.add(nid)
        typ = n.get("type")
        if typ not in ("dataset", "call", "expr", "code"):
            issues.append(f"node {nid}: invalid type {typ!r}")
        elif typ == "dataset" and not n.get("dataset"):
            issues.append(f"node {nid}: dataset node missing dataset name")
        elif typ == "call" and not n.get("fn"):
            issues.append(f"node {nid}: call node missing fn")
    _, cycle = topo_order(graph)
    if cycle:
        issues.append(f"graph contains cycle: {', '.join(cycle)}")
    return issues


class Ref:
    """Reference handle used with ``GraphBuilder.call`` for wired dataset sockets."""

    def __init__(self, node_id: str) -> None:
        self.id = node_id


class GraphBuilder:
    """Fluent builder for Zeal version-1 block graphs."""

    def __init__(self, title: str, template: str, type_: str = "Dataset") -> None:
        self.nodes: list[dict[str, Any]] = []
        self.title = title
        self.template = template
        self.type = type_
        self.datasets: dict[str, str] = {}

    def add(self, node: dict[str, Any]) -> str:
        node["id"] = f"n{len(self.nodes) + 1}"
        node["order"] = len(self.nodes) + 1
        self.nodes.append(node)
        return node["id"]

    def dataset(self, name: str) -> str:
        if name not in self.datasets:
            self.datasets[name] = self.add({"type": "dataset", "dataset": name})
        return self.datasets[name]

    def call(
        self,
        fn: str,
        input_id: str,
        *,
        var: str | None = None,
        note: str | None = None,
        **args: Any,
    ) -> str:
        encoded: list[dict[str, Any]] = []
        for k, v in args.items():
            if isinstance(v, Ref):
                encoded.append({"name": k, "ref": v.id})
            else:
                encoded.append({"name": k, "value": rlit.write(v)})
        n: dict[str, Any] = {
            "type": "call",
            "fn": fn,
            "args": encoded,
            "input": input_id,
            "op": "%>%",
        }
        if var:
            n["name"] = var
        if note:
            n["note"] = note
        return self.add(n)

    def build(self, result: str) -> dict[str, Any]:
        return {
            "version": 1,
            "packages": [],
            "nodes": self.nodes,
            "result": result,
            "template": self.template,
            "title": self.title,
            "type": self.type,
        }


# ---- Built-in v1 SDTM pipeline templates -----------------------------------------------------

def _timing_steps(g: "GraphBuilder", x: str, domain: str, dm: str) -> str:
    """The --DY and --SEQ steps of an AE / EX / LB lane (other domains derive them while mapping)."""
    if domain not in DY_VARS:
        return x
    x = g.call("sdtm.derive_dy", x, dm=Ref(dm), dy=DY_VARS[domain], note=f"{domain} study days against DM.RFSTDTC")
    return g.call("sdtm.derive_seq", x, seq=f"{domain}SEQ", by=SEQ_KEYS[domain])


def sdtm_dm_graph(
    study_id: str | None = None,
    template: str = "ZEAL_SDTM_DM",
    title: str = "SDTM DM: Demographics mapped from Raw EDC",
) -> dict[str, Any]:
    g = GraphBuilder(title, template)
    raw_dm = g.dataset("RAW_DM")
    kwargs: dict[str, Any] = {}
    if study_id is not None:
        kwargs["study_id"] = study_id
    x = g.call("sdtm.dm_from_raw", raw_dm, note="Map RAW_DM columns to CDISC SDTM DM", **kwargs)
    res = g.call("sdtm.validate_dm", x, var="dm")
    return g.build(res)


def sdtm_ae_graph(
    template: str = "ZEAL_SDTM_AE",
    title: str = "SDTM AE: Adverse Events mapped from Raw EDC and DM",
) -> dict[str, Any]:
    g = GraphBuilder(title, template)
    raw_ae = g.dataset("RAW_AE")
    dm = g.dataset("DM")
    x = g.call("sdtm.ae_from_raw", raw_ae, dm=Ref(dm), note="Map RAW_AE events linked to SDTM DM")
    x = _timing_steps(g, x, "AE", dm)
    res = g.call("sdtm.validate_ae", x, var="ae")
    return g.build(res)


def sdtm_study_graph(
    study_id: str | None = None,
    template: str = "ZEAL_SDTM_STUDY",
    title: str = "SDTM v1 Seed: Raw EDC to DM and AE",
) -> dict[str, Any]:
    """Two-lane v1 SDTM seed pipeline: RAW_DM -> DM, then RAW_AE + DM -> AE."""
    g = GraphBuilder(title, template)
    raw_dm = g.dataset("RAW_DM")
    raw_ae = g.dataset("RAW_AE")
    kwargs: dict[str, Any] = {}
    if study_id is not None:
        kwargs["study_id"] = study_id
    x_dm = g.call("sdtm.dm_from_raw", raw_dm, note="Map RAW_DM to SDTM DM", **kwargs)
    dm = g.call("sdtm.validate_dm", x_dm, var="dm")
    x_ae = g.call("sdtm.ae_from_raw", raw_ae, dm=Ref(dm), note="Map RAW_AE to SDTM AE using DM")
    x_ae = _timing_steps(g, x_ae, "AE", dm)
    ae = g.call("sdtm.validate_ae", x_ae, var="ae")
    return g.build(ae)


def sdtm_domain_graph(
    domain: str,
    template: str | None = None,
    title: str | None = None,
) -> dict[str, Any]:
    """One SDTM domain mapped from its raw EDC extract and an SDTM DM dataset (e.g. ``"CM"``)."""
    d = domain.upper()
    label = DOMAIN_TITLES.get(d, d)
    g = GraphBuilder(title or f"SDTM {d}: {label} mapped from Raw EDC and DM", template or f"ZEAL_SDTM_{d}")
    raw = g.dataset(f"RAW_{d}")
    dm = g.dataset("DM")
    x = g.call(f"sdtm.{d.lower()}_from_raw", raw, dm=Ref(dm), note=f"Map RAW_{d} records linked to SDTM DM")
    res = g.call(f"sdtm.validate_{d.lower()}", x, var=d.lower())
    return g.build(res)


def sdtm_ex_graph(
    template: str = "ZEAL_SDTM_EX",
    title: str = "SDTM EX: Exposure mapped from Raw EDC and DM",
) -> dict[str, Any]:
    g = GraphBuilder(title, template)
    raw_ex = g.dataset("RAW_EX")
    dm = g.dataset("DM")
    x = g.call("sdtm.ex_from_raw", raw_ex, dm=Ref(dm), note="Map RAW_EX dosing records linked to SDTM DM")
    x = _timing_steps(g, x, "EX", dm)
    res = g.call("sdtm.validate_ex", x, var="ex")
    return g.build(res)


def sdtm_lb_graph(
    template: str = "ZEAL_SDTM_LB",
    title: str = "SDTM LB: Laboratory results mapped from Raw EDC and DM",
) -> dict[str, Any]:
    g = GraphBuilder(title, template)
    raw_lb = g.dataset("RAW_LB")
    dm = g.dataset("DM")
    x = g.call("sdtm.lb_from_raw", raw_lb, dm=Ref(dm), note="Map RAW_LB results linked to SDTM DM")
    x = _timing_steps(g, x, "LB", dm)
    res = g.call("sdtm.validate_lb", x, var="lb")
    return g.build(res)


def _raw_sources(d: str) -> tuple[str, ...]:
    """Raw EDC extracts a domain lane reads (SUPPDM combines randomization and biomarkers)."""
    return ("RAW_RAND", "RAW_BIOMARKER") if d == "SUPPDM" else (f"RAW_{d}",)


def _sdtm_lanes(g: GraphBuilder, domains: tuple[str, ...] | list[str], study_id: str | None = None) -> dict[str, str]:
    """Add RAW_DM -> DM and one lane per domain linked to that DM; return ``{domain: validated node id}``."""
    doms = [d.upper() for d in domains if d.upper() != "DM"]
    raw = {name: g.dataset(name) for d in ("DM", *doms) for name in _raw_sources(d)}
    kwargs: dict[str, Any] = {}
    if study_id is not None:
        kwargs["study_id"] = study_id
    x = g.call("sdtm.dm_from_raw", raw["RAW_DM"], note="Map RAW_DM to SDTM DM", **kwargs)
    out = {"DM": g.call("sdtm.validate_dm", x, var="dm")}
    for d in doms:
        extra: dict[str, Any] = {"biomarkers": Ref(raw["RAW_BIOMARKER"])} if d == "SUPPDM" else {}
        note = ("Map RAW_RAND stratification and RAW_BIOMARKER results to SDTM SUPPDM" if d == "SUPPDM"
                else f"Map RAW_{d} to SDTM {d} using DM")
        x = g.call(f"sdtm.{d.lower()}_from_raw", raw[_raw_sources(d)[0]], dm=Ref(out["DM"]), note=note, **extra)
        x = _timing_steps(g, x, d, out["DM"])
        out[d] = g.call(f"sdtm.validate_{d.lower()}", x, var=d.lower())
    return out


def sdtm_lanes_graph(
    domains: tuple[str, ...] | list[str],
    *,
    study_id: str | None = None,
    template: str = "ZEAL_SDTM_LANES",
    title: str = "SDTM lanes from Raw EDC",
) -> dict[str, Any]:
    """Multi-lane SDTM pipeline: RAW_DM -> DM, then one lane per domain linked to that DM.

    The graph result is the last lane; every validated domain is a named node
    (``dm``, ``ae``, ``cm``, ...) in the runner values and in the compiled code.
    """
    g = GraphBuilder(title, template)
    lanes = _sdtm_lanes(g, domains, study_id)
    return g.build(list(lanes.values())[-1])


def sdtm_full_graph(
    study_id: str | None = None,
    template: str = "ZEAL_SDTM_FULL",
    title: str = "SDTM: Raw EDC to DM, AE, EX and LB",
) -> dict[str, Any]:
    """Four-lane SDTM pipeline: RAW_DM -> DM, then RAW_AE / RAW_EX / RAW_LB + DM -> AE / EX / LB (result: LB)."""
    return sdtm_lanes_graph(("AE", "EX", "LB"), study_id=study_id, template=template, title=title)


def sdtm_all_graph(
    study_id: str | None = None,
    template: str = "ZEAL_SDTM_ALL",
    title: str = "SDTM: Raw EDC to all 19 domains and SUPPDM",
) -> dict[str, Any]:
    """DM plus 19 lanes: SUPPDM, AE, EX, LB and the 15 extended domains (result: the last lane, SV)."""
    return sdtm_lanes_graph(("SUPPDM", "AE", "EX", "LB", *EXTENDED_DOMAINS), study_id=study_id, template=template, title=title)


#: SDTM datasets the ADSL and ADAE pipelines read.
ADAM_SOURCES: tuple[str, ...] = ("DM", "SUPPDM", "EX", "DS", "AE", "VS")


def raw_adsl_graph(
    age_cutoffs: Any = 45,
    death_days: int = 30,
    template: str = "ZEAL_RAW_ADSL",
    title: str = "Raw EDC to SDTM to ADSL",
    screen_failures: bool = False,
) -> dict[str, Any]:
    """End to end: raw EDC -> SDTM DM, SUPPDM, EX, DS, AE, VS -> ADSL (result: ADSL)."""
    g = GraphBuilder(title, template)
    sdtm_nodes = _sdtm_lanes(g, ADAM_SOURCES[1:])
    return g.build(_adsl_stack(g, age_cutoffs, death_days, screen_failures=screen_failures, sources=sdtm_nodes))


def raw_study_graph(
    age_cutoffs: Any = 45,
    window: int = 30,
    template: str = "ZEAL_RAW_STUDY",
    title: str = "Raw EDC to SDTM to ADSL and ADAE",
) -> dict[str, Any]:
    """End to end: raw EDC -> six SDTM datasets -> ADSL -> ADAE (result: ADAE)."""
    g = GraphBuilder(title, template)
    sdtm_nodes = _sdtm_lanes(g, ADAM_SOURCES[1:])
    adsl = _adsl_stack(g, age_cutoffs, sources=sdtm_nodes)
    return g.build(_adae_stack(g, adsl, window, ae=sdtm_nodes["AE"]))


#: SDTM lanes of the end-to-end pipeline: what ADSL / ADAE read, plus LB.
TLG_SOURCES: tuple[str, ...] = ("DM", "SUPPDM", "EX", "DS", "AE", "VS", "LB")


def raw_tlg_graph(
    age_cutoffs: Any = 45,
    window: int = 30,
    study_id: str | None = None,
    template: str = "ZEAL_RAW_TLG",
    title: str = "Raw EDC to SDTM to ADaM to tables (TLG)",
) -> dict[str, Any]:
    """The whole chain: raw EDC -> SDTM (DM, SUPPDM, EX, DS, AE, VS, LB, with --DY / --SEQ) -> ADSL -> ADAE
    -> the demographics table (``t_demog``) and the AE incidence table by SOC / PT (``t_ae``, the result).

    Every dataset is a named node (``dm``, ``ae``, ``ex``, ``lb``, ..., ``adsl``, ``adae``, ``t_demog``,
    ``t_ae``): the runner values, the compiled Python / R / SAS and the CLI outputs use these names.
    """
    from .tlg import DEMOG_LABELS, DEMOG_VARS

    g = GraphBuilder(title, template, "Table")
    sdtm_nodes = _sdtm_lanes(g, TLG_SOURCES[1:], study_id)
    adsl = _adsl_stack(g, age_cutoffs, sources=sdtm_nodes)
    adae = _adae_stack(g, adsl, window, ae=sdtm_nodes["AE"])
    g.call("tlg.demographics", adsl, var="t_demog", note="Table 14.1.1: demographics by arm, safety population",
           trt="TRT01A", pop="SAFFL", vars=list(DEMOG_VARS), labels={v: DEMOG_LABELS[v] for v in DEMOG_VARS},
           total=True, digits=1)
    t_ae = g.call("tlg.ae_incidence", adae, var="t_ae", note="Table 14.3.1: TEAEs by SOC and PT, safety population",
                  adsl=Ref(adsl), trt="TRT01A", pop="SAFFL", flag="TRTEMFL", total=True, sort="frequency")
    return g.build(t_ae)


def sdtm_group_graph(group: str, study_id: str | None = None) -> dict[str, Any]:
    """DM plus the lanes of one SDTM observation class: ``events``, ``interventions`` or ``findings``."""
    domains = DOMAIN_GROUPS[group]
    titles = {
        "events": "SDTM events & visits: " + ", ".join(domains),
        "interventions": "SDTM interventions: " + ", ".join(domains),
        "findings": "SDTM findings: " + ", ".join(domains),
    }
    return sdtm_lanes_graph(domains, study_id=study_id, template=f"ZEAL_SDTM_{group.upper()}", title=titles[group])


# ---- Built-in ADaM pipeline templates --------------------------------------------------------

def _adsl_stack(
    g: GraphBuilder,
    age_cutoffs: Any = 45,
    death_days: int = 30,
    regions: dict[str, str] | None = None,
    screen_failures: bool = False,
    sources: dict[str, str] | None = None,
) -> str:
    """ADSL blocks reading SDTM ``sources`` (node ids; bundled dataset nodes when omitted)."""
    d = dict(sources) if sources else {name: g.dataset(name) for name in ADAM_SOURCES}
    x = g.call(
        "adam.adsl_from_dm",
        d["DM"],
        note="ADSL: one row per randomised subject, from DM",
        screen_failures=bool(screen_failures),
    )
    x = g.call(
        "adam.merge_supp",
        x,
        supp=Ref(d["SUPPDM"]),
        qnams=["STRATA1", "STRATA2", "BMRKR1", "BMRKR2"],
        numeric=["BMRKR1"],
    )
    x = g.call("adam.derive_trt_vars", x)
    x = g.call("adam.derive_trt_dates", x, ex=Ref(d["EX"]))
    x = g.call("adam.derive_pop_flags", x, ds=Ref(d["DS"]))
    x = g.call("adam.derive_disposition", x, ds=Ref(d["DS"]))
    x = g.call("adam.derive_death", x, ae=Ref(d["AE"]), ds=Ref(d["DS"]), days=death_days)
    x = g.call("adam.derive_baseline_vitals", x, vs=Ref(d["VS"]))
    x = g.call("adam.derive_age_group", x, cutoffs=age_cutoffs)
    x = g.call("adam.derive_region", x, mapping=dict(regions or REGIONS))
    return g.call("adam.finalize", x, var="adsl", dataset="ADSL")


def _adae_stack(
    g: GraphBuilder, adsl_id: str, window: int = 30, queries: bool = True, ae: str | None = None,
    population: str = "SAFFL",
) -> str:
    """ADAE blocks from an SDTM AE node (the bundled AE dataset when omitted) and an ADSL node."""
    ae = ae or g.dataset("AE")
    x = g.call("adam.adae_from_ae", ae, note="ADAE: one row per adverse event, from AE")
    x = g.call("adam.merge_adsl", x, adsl=Ref(adsl_id), vars=list(ADSL_CARRY))
    x = g.call("adam.derive_trt_period", x)
    x = g.call("adam.derive_ae_dates", x)
    x = g.call("adam.keep_population", x, flag=population)
    x = g.call("adam.derive_trtemfl", x, window=window)
    x = g.call("adam.derive_anl01fl", x, flag="TRTEMFL")
    x = g.call("adam.derive_occurrence", x)
    if queries:
        for q in (SMQ01, SMQ02):
            x = g.call("adam.derive_smq", x, prefix=q["prefix"], name=q["name"], scope=q["scope"], terms=q["terms"])
        x = g.call("adam.derive_cq", x, prefix=CQ01["prefix"], name=CQ01["name"], terms=CQ01["terms"])
    return g.call("adam.finalize", x, var="adae", dataset="ADAE")


def adsl_graph(
    age_cutoffs: Any = 45,
    death_days: int = 30,
    regions: dict[str, str] | None = None,
    template: str = "ZEAL_ADSL",
    title: str = "ADSL: Subject-Level Analysis Dataset, from SDTM",
    screen_failures: bool = False,
) -> dict[str, Any]:
    g = GraphBuilder(title, template)
    return g.build(_adsl_stack(g, age_cutoffs, death_days, regions, screen_failures))


def adae_graph(
    window: int = 30,
    template: str = "ZEAL_ADAE",
    title: str = "ADAE: Adverse Events Analysis Dataset, from AE and ADSL",
    queries: bool = True,
) -> dict[str, Any]:
    g = GraphBuilder(title, template)
    adsl = g.dataset("ADSL")
    return g.build(_adae_stack(g, adsl, window, queries))


def study_graph(
    age_cutoffs: Any = 45,
    window: int = 30,
    template: str = "ZEAL_STUDY",
    title: str = "Safety study: ADSL and ADAE from SDTM",
    queries: bool = True,
    population: str = "SAFFL",
    death_days: int = 30,
) -> dict[str, Any]:
    g = GraphBuilder(title, template)
    adsl = _adsl_stack(g, age_cutoffs, death_days)
    adae = _adae_stack(g, adsl, window, queries, population=population)
    return g.build(adae)


def templates_catalog() -> list[dict[str, Any]]:
    """Return gallery templates metadata with full graph payloads for the web board."""
    from .blocks import all_blocks

    blocks = all_blocks()
    raw_lanes = ["DM", "SUPPDM", "EX", "DS", "AE", "VS"]
    # (id, category, title, description, icon, featured, lanes, graph)
    entries = [
        ("ZEAL_SDTM_STUDY", "Start here", "Raw EDC to SDTM (DM + AE)",
         "The smallest pipeline: raw synthetic EDC CSVs mapped to validated SDTM DM demographics and linked AE "
         "adverse events. Add a block from the palette to see how lanes grow.",
         "data", True, ["DM", "AE"], sdtm_study_graph()),
        ("ZEAL_SDTM_DM", "Start here", "SDTM DM from Raw EDC",
         "One lane: RAW_DM demographics mapped to CDISC SDTM DM with normalized controlled terms.",
         "subjects", False, ["DM"], sdtm_dm_graph()),
        ("ZEAL_RAW_STUDY", "End to end", "Raw EDC to ADSL and ADAE",
         "The whole chain in one board: six SDTM datasets mapped from raw EDC (DM, SUPPDM, EX, DS, AE, VS), then "
         "ADSL (population flags, treatment dates, disposition, death, baseline vitals) and ADAE (TEAE, first "
         "occurrences, SMQ / CQ) in the safety population.",
         "adam", True, [*raw_lanes, "ADSL", "ADAE"], raw_study_graph()),
        ("ZEAL_RAW_TLG", "End to end", "Raw EDC to tables: SDTM, ADaM and TLG",
         "Raw EDC to the tables of a clinical study report in one board: seven SDTM lanes (DM, SUPPDM, EX, DS, AE, VS "
         "and LB, with study days and sequence numbers), ADSL and ADAE, then Table 14.1.1 demographics and Table 14.3.1 "
         "TEAE incidence by system organ class and preferred term, by arm in the safety population.",
         "table", True, [*TLG_SOURCES, "ADSL", "ADAE", "T_DEMOG", "T_AE"], raw_tlg_graph()),
        ("ZEAL_RAW_ADSL", "End to end", "Raw EDC to ADSL",
         "Subject-level analysis dataset built from raw EDC through SDTM DM, SUPPDM (IRT strata, biomarkers), EX, DS, AE and VS.",
         "subjects", False, [*raw_lanes, "ADSL"], raw_adsl_graph()),
        ("ZEAL_RAW_ADSL_ALL", "End to end", "Raw EDC to ADSL with screen failures",
         "The same ADSL keeping screen-failed subjects (screen_failures = TRUE): useful for disposition and "
         "eligibility summaries over every consented subject.",
         "population", False, [*raw_lanes, "ADSL"],
         raw_adsl_graph(screen_failures=True, template="ZEAL_RAW_ADSL_ALL", title="Raw EDC to ADSL, screen failures kept")),
        ("ZEAL_SDTM_FULL", "SDTM", "Raw EDC to SDTM (DM + AE + EX + LB)",
         "Maps raw synthetic EDC CSVs into validated SDTM DM, then links AE adverse events, EX exposure "
         "(EXSEQ, study days) and LB laboratory results (standard units, LBNRIND, LBBLFL) to DM.",
         "lab", True, ["DM", "AE", "EX", "LB"], sdtm_full_graph()),
        ("ZEAL_SDTM_ALL", "SDTM", "Raw EDC to SDTM: all 19 domains and SUPPDM",
         "DM plus 19 linked lanes: SUPPDM, AE, EX, LB and DS, MH, DV, CE, HO, CM, SU, PR, VS, EG, PE, QS, SC, IE, SV, "
         "each mapped from its raw EDC extract and validated.",
         "grid", False, ["DM", "SUPPDM", "AE", "EX", "LB", *EXTENDED_DOMAINS], sdtm_all_graph()),
        ("ZEAL_SDTM_FLOW", "SDTM", "Subject flow: disposition, eligibility, deviations, visits",
         "What a CONSORT diagram or disposition table needs: DM, DS (milestones and disposition events), IE "
         "(criteria not met), DV (protocol deviations) and SV (visits, unscheduled ones described).",
         "disposition", False, ["DM", "DS", "IE", "DV", "SV"],
         sdtm_lanes_graph(("DS", "IE", "DV", "SV"), template="ZEAL_SDTM_FLOW", title="SDTM subject flow: DS, IE, DV, SV")),
        ("ZEAL_SDTM_SAFETY", "SDTM", "Safety review: AE, CM, HO, LB, VS, EG",
         "The SDTM domains of a safety review: adverse events with MedDRA coding and serious criteria, concomitant "
         "medications, hospital stays, and the lab, vital sign and ECG findings with baseline flags.",
         "ae", False, ["DM", "AE", "CM", "HO", "LB", "VS", "EG"],
         sdtm_lanes_graph(("AE", "CM", "HO", "LB", "VS", "EG"), template="ZEAL_SDTM_SAFETY",
                          title="SDTM safety review: AE, CM, HO, LB, VS, EG")),
        ("ZEAL_SDTM_BASELINE", "SDTM", "Baseline characteristics: SUPPDM, MH, SU, SC, VS",
         "The inputs of a demographics and baseline table: strata and biomarkers (SUPPDM), medical history, "
         "substance use, subject characteristics and baseline vital signs.",
         "groups", False, ["DM", "SUPPDM", "MH", "SU", "SC", "VS"],
         sdtm_lanes_graph(("SUPPDM", "MH", "SU", "SC", "VS"), template="ZEAL_SDTM_BASELINE",
                          title="SDTM baseline characteristics: SUPPDM, MH, SU, SC, VS")),
        ("ZEAL_SDTM_EVENTS", "SDTM", "SDTM events & visits",
         "Adverse events, disposition, medical history, protocol deviations, clinical events, healthcare "
         "encounters and subject visits, linked to DM.",
         "events", False, ["DM", *DOMAIN_GROUPS["events"]], sdtm_group_graph("events")),
        ("ZEAL_SDTM_INTERVENTIONS", "SDTM", "SDTM interventions",
         "Exposure, concomitant medications, substance use and procedures, linked to DM.",
         "treatment", False, ["DM", *DOMAIN_GROUPS["interventions"]], sdtm_group_graph("interventions")),
        ("ZEAL_SDTM_FINDINGS", "SDTM", "SDTM findings",
         "Labs, vital signs, ECG, physical exam, PHQ-9 questionnaire, subject characteristics and eligibility "
         "exceptions, with standard units and baseline flags.",
         "vitals", False, ["DM", *DOMAIN_GROUPS["findings"]], sdtm_group_graph("findings")),
        ("ZEAL_ADSL", "ADaM", "ADSL from SDTM",
         "Derives the Subject-Level Analysis Dataset (ADSL) from the bundled SDTM DM, SUPPDM, EX, DS, AE, and VS.",
         "adam", True, ["ADSL"], adsl_graph()),
        ("ZEAL_STUDY", "ADaM", "Safety study (ADSL + ADAE)",
         "Two-lane ADaM pipeline deriving ADSL and downstream ADAE adverse events with TEAE and SMQ/CQ flags.",
         "ae", False, ["ADSL", "ADAE"], study_graph()),
        ("ZEAL_ADSL_AGES", "ADaM", "ADSL: three age groups, 60-day death window",
         "ADSL with edited block arguments: AGEGR1 at 45 and 65 (<45, 45-<65, >=65) and deaths grouped within or "
         "after 60 days of the last dose. Open a block to see its arguments.",
         "age", False, ["ADSL"],
         adsl_graph(age_cutoffs=[45, 65], death_days=60, template="ZEAL_ADSL_AGES",
                    title="ADSL: age groups at 45 and 65, 60-day death window")),
        ("ZEAL_ADAE_STRICT", "ADaM", "ADAE: on-treatment events, ITT population",
         "ADAE with edited block arguments: a strict treatment-emergent window (no days after the last dose) and "
         "the ITT population instead of the safety population.",
         "flags", False, ["ADSL", "ADAE"],
         study_graph(window=0, population="ITTFL", template="ZEAL_ADAE_STRICT",
                     title="Safety study: on-treatment TEAEs, ITT population")),
    ]
    out: list[dict[str, Any]] = []
    for tid, category, title, desc, icon, featured, lanes, g in entries:
        stages: dict[str, int] = {}
        sources: list[str] = []
        call_count = 0
        for n in g["nodes"]:
            if n["type"] == "dataset":
                sources.append(n["dataset"])
            elif n["type"] == "call":
                call_count += 1
                b = blocks.get(n["fn"])
                if b:
                    st = b.spec["zeal"]["stage"]
                    stages[st] = stages.get(st, 0) + 1
        out.append({
            "id": tid,
            "category": category,
            "title": title,
            "description": desc,
            "icon": icon,
            "featured": featured,
            "lanes": lanes,
            "sources": sources,
            "blocks": call_count,
            "stages": stages,
            "graph": g,
            "default": tid == HOMEPAGE_TEMPLATE,
        })
    return out
