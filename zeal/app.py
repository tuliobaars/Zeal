# SPDX-License-Identifier: MIT
"""The app: its menu of modules, each module's population, and the app of
a data configuration, built once and kept (the R app's R/app_modules.R,
R/app_filters.R and R/run_app.R, for Zeal's host).

Modules (``module_tree()``): the pipeline board, the free canvas, the TLG
Catalog, then the classic analyses, each one a TLG Catalog output that opens
on the canvas (``classic_tlg()``): the safety analyses (demographics,
adverse events, labs, exposure, vital signs, medications, ECG, line plot)
and the efficacy analyses (Kaplan-Meier, time to event, Cox, forest plots,
response, logistic regression, ANCOVA, MMRM).

Populations (``filters()``): every module can filter on ADSL's SEX and AGE;
the safety modules start on the safety population (SAFFL == "Y", and the
AVAL of ADLB, ADEX, ADEG), the efficacy modules on the intent-to-treat
population (ITTFL == "Y") when ADSL has ITTFL. The canvas and the TLG
Catalog start from all subjects: a template chooses its own population, as a
block.

``build_app()`` builds the app of a data configuration (its data with join
keys and code, its modules and filters, its label) and keeps the last few
(``pipeline.THE``): a relaunch, or a switch in the data dialog, is instant.
``fast_ui()`` keeps a page once built (per data key).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__, appdata, ingest, options, pipeline

log = logging.getLogger("zeal.data")
KEEP_APPS = 4


def _grp(label, *children):
    return {"label": label, "children": list(children)}


def module_tree() -> list:
    """The app's menu, as labels: a string per module, {label, children} per group."""
    return [
        "Pipeline board", "Free canvas", "TLG Catalog",
        _grp("Safety Analysis",
             "Demographic Table (Safety)",
             _grp("Adverse Events", "AE Summary", "AE by Term", "AE Table by Grade",
                  "AE Rates Adjusted for Patient-Years at Risk", "Adverse Events by SMQ Table"),
             _grp("Lab Tables", "Labs Summary", "Grade Laboratory Abnormality Table",
                  "Laboratory test results with highest grade post-baseline"),
             _grp("Exposure", "Exposure Summary", "Duration of Exposure Table"),
             "Vital Signs Abnormality", "Concomitant Medication", "ECG Shift Table by Arm", "Line Plot"),
        _grp("Efficacy Analysis",
             "Kaplan Meier Plot", "Time To Event Table", "Cox Reg",
             _grp("Forest Plots", "Survival Forest Plot", "Response Forest Plot"),
             "Response Table", "Logistic Regression", "ANCOVA Table", "MMRM"),
    ]


def module_paths(tree=None, path=()) -> list[list[str]]:
    """Every module with its path: [["Safety Analysis", "Adverse Events", "AE Summary"], ...]."""
    out = []
    for x in module_tree() if tree is None else tree:
        if isinstance(x, dict):
            out += module_paths(x["children"], path + (x["label"],))
        else:
            out.append(list(path) + [x])
    return out


def leaf_labels(x) -> list[str]:
    if isinstance(x, Group):
        return [l for c in x.children for l in leaf_labels(c)]
    if isinstance(x, list):
        return [l for c in x for l in leaf_labels(c)]
    return [x.label]


def classic_tlg() -> dict:
    """The TLG Catalog output each classic analysis shows (by module label)."""
    return {
        "Demographic Table (Safety)": "DMT01", "AE Summary": "AET01", "AE by Term": "AET02", "AE Table by Grade": "AET04",
        "AE Rates Adjusted for Patient-Years at Risk": "AET05", "Adverse Events by SMQ Table": "AET09_SMQ",
        "Labs Summary": "LBT01", "Grade Laboratory Abnormality Table": "LBT07",
        "Laboratory test results with highest grade post-baseline": "LBT14", "Exposure Summary": "EXT01",
        "Duration of Exposure Table": "RMPT01", "Vital Signs Abnormality": "VST02", "Concomitant Medication": "CMT01A",
        "ECG Shift Table by Arm": "EGT02", "Line Plot": "MNG01",
        "Kaplan Meier Plot": "KMG01", "Time To Event Table": "TTET01", "Cox Reg": "COXT01", "Survival Forest Plot": "FSTG02",
        "Response Forest Plot": "FSTG01", "Response Table": "RSPT01", "Logistic Regression": "LGRT02", "ANCOVA Table": "AOVT01",
        "MMRM": "MMRMT01",
    }


def slug(x: str) -> str:
    return re.sub(r"^-+|-+$", "", re.sub(r"[^a-z0-9]+", "-", x.lower()))


@dataclass
class Module:
    label: str
    kind: str                      # board, canvas, catalog, tlg
    path: list
    datanames: list
    href: str
    tlg: str | None = None
    population: list = field(default_factory=list)  # filter ids that start on

    @property
    def id(self):
        return slug(self.label)


@dataclass
class Group:
    label: str
    children: list


def _template_datasets(tid: str) -> list[str]:
    from . import templates
    g = templates.graph_of(tid) or {"nodes": []}
    return sorted({n["dataset"] for n in g["nodes"] if n.get("type") == "dataset"})


def modules(data=None) -> Group:
    """The app's modules (for its data: each refers only to datasets there)."""
    names = list(data.datasets) if data is not None else list(appdata.APP_DATASETS)
    tlg = classic_tlg()

    def leaf(label, path):
        if label == "Pipeline board":
            return Module(label, "board", path, [d for d in ("ADSL", "ADAE") if d in names] or ["all"], "/")
        if label == "Free canvas":
            return Module(label, "canvas", path, ["all"], "/canvas")
        if label == "TLG Catalog":
            return Module(label, "catalog", path, ["all"], "/catalog")
        tid = tlg[label]
        return Module(label, "tlg", path, [d for d in _template_datasets(tid) if d in names or d.startswith("AD")],
                      "/canvas?" + urllib.parse.urlencode({"template": tid}), tlg=tid)

    def build(tree, path):
        out = []
        for x in tree:
            if isinstance(x, dict):
                out.append(Group(x["label"], build(x["children"], path + [x["label"]])))
            else:
                out.append(leaf(x, path + [x]))
        return out
    root = Group("", build(module_tree(), []))
    labels = leaf_labels(root)
    dup = sorted({l for l in labels if labels.count(l) > 1})
    if dup:
        raise ValueError(f"Module labels must be unique: {', '.join(dup)}")
    return root


def module_tree_of(x: Group) -> list:
    """The tree of modules, as labels (it must equal module_tree())."""
    return [{"label": c.label, "children": module_tree_of(c)} if isinstance(c, Group) else c.label for c in x.children]


def leaves(x) -> list[Module]:
    if isinstance(x, Group):
        return [m for c in x.children for m in leaves(c)]
    return [x]


def child_group(x: Group, label: str) -> Group:
    return next(c for c in x.children if isinstance(c, Group) and c.label == label)


@dataclass
class Slice:
    id: str
    dataname: str
    varname: str
    selected: list | None = None


@dataclass
class Filters:
    slices: list
    mapping: dict  # module label (or "global_filters") -> [slice ids]
    module_specific: bool = True

    def ids(self):
        return [s.id for s in self.slices]

    def of(self, label: str) -> list[Slice]:
        """The slices a module starts with (the global ones and its own)."""
        want = set(self.mapping.get("global_filters", [])) | set(self.mapping.get(label, []))
        return [s for s in self.slices if s.id in want]


def filters(mods: Group, data=None) -> Filters:
    glob = ["ADSL SEX", "ADSL AGE"]
    safety_ids = ["ADSL SAFFL", "ADLB AVAL", "ADEX AVAL", "ADEG AVAL"]
    slices = [Slice("ADSL SEX", "ADSL", "SEX"), Slice("ADSL AGE", "ADSL", "AGE"),
              Slice("ADSL SAFFL", "ADSL", "SAFFL", ["Y"]), Slice("ADLB AVAL", "ADLB", "AVAL"),
              Slice("ADEX AVAL", "ADEX", "AVAL"), Slice("ADEG AVAL", "ADEG", "AVAL")]
    groups = [c for c in mods.children if isinstance(c, Group)]
    efficacy = [g for g in groups if g.label == "Efficacy Analysis"]
    itt = bool(efficacy) and (data is None or "ITTFL" in data.datasets.get("ADSL", {}).columns)
    mapping = {"global_filters": glob}
    for g in groups:
        if g.label == "Safety Analysis":
            mapping.update({l: list(safety_ids) for l in leaf_labels(g)})
    if itt:
        mapping.update({l: ["ADSL ITTFL"] for l in leaf_labels(efficacy[0])})
        slices.append(Slice("ADSL ITTFL", "ADSL", "ITTFL", ["Y"]))
    return Filters(slices, mapping)


def file_viewer_paths(source: dict) -> dict:
    """The files behind the data: the folder of the parquet or files source, else Zeal's own files."""
    if source.get("source") == "parquet":
        return {"Parquet data folder": source["parquet_dir"]}
    if source.get("source") == "files":
        return {"Data folder": source["data_dir"]}
    from .paths import ZEAL
    return {"Zeal's files": str(ZEAL)}


def data_label(source: dict, n_subjects: int | None = None, study: dict | None = None) -> str:
    """What the data are, for the header: "HORIZON-Lung (LUM-ONC-301) · 386 subjects"."""
    from . import data_source, studies
    kind = source.get("source")
    if kind == "bundled":
        what = "Zeal study (bundled)"
    elif kind == "synthetic":
        what = f"Synthetic data, seed {source['synthetic']['seed']}"
    elif kind == "parquet":
        what = f"Parquet: {Path(source['parquet_dir']).name}"
    else:
        what = "Uploaded files" if data_source.is_upload_dir(source["data_dir"]) else f"Files: {Path(source['data_dir']).name}"
    if source.get("study"):
        prof = studies.studies()[source["study"]["id"]]
        what = f"{(study or {}).get('title') or prof['title']} ({(study or {}).get('study_id') or prof['study_id']})"
    if n_subjects is not None:
        what = f"{what} \u00b7 {n_subjects:,} subjects"
    return what


# ---- the app of a data configuration -----------------------------------------------------------------

@dataclass
class App:
    key: str | None
    config: dict
    data: appdata.ZealData
    modules: Group
    filters: Filters
    label: str
    built_s: float = 0.0

    def module(self, label: str) -> Module:
        return next(m for m in leaves(self.modules) if m.label == label)


def app_key(source=None, synthetic=None, parquet_dir=None, data_dir=None, study=None) -> str | None:
    """The app cache's key: everything the app depends on (None: no caching,
    when option app_cache is off or a data refresh is asked for)."""
    o = options.get()
    if o["app_cache"] is not True or o["refresh_cache"]:
        return None
    try:
        config = ingest.source_config(source, synthetic, parquet_dir, data_dir, study)
    except Exception:  # noqa: BLE001 - settings that do not resolve: nothing to cache
        return None
    blob = json.dumps({"version": __version__, "data": pipeline.data_signature(config), "color_mode": o["color_mode"],
                       "canvas_height": options.canvas_height(), "data_dialog": options.dialog_kinds()}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


def build_app(source=None, synthetic=None, parquet_dir=None, data_dir=None, study=None, cache_global=None,
              require_all: bool = True, memory_env: dict | None = None) -> App:
    """The app of a data configuration: built once, then kept (the last few)."""
    mem = pipeline.THE if memory_env is None else memory_env
    t0 = time.perf_counter()
    key = app_key(source, synthetic, parquet_dir, data_dir, study)
    cached = mem.get("app_cache")
    if key is not None and not (isinstance(cached, dict) and cached.get("key") == key):
        cached = (mem.get("app_caches") or {}).get(key)
    if key is not None and isinstance(cached, dict) and cached.get("key") == key:
        if cache_global:
            pipeline.load_data(source, synthetic, parquet_dir, cache_global=True, data_dir=data_dir, study=study)
        log.info("App reused from this session in %.2fs", time.perf_counter() - t0)
        return cached["app"]
    data = appdata.build_data(source, synthetic, parquet_dir, cache_global, data_dir, study, require_all=require_all)
    mods = modules(data)
    label = data_label(data.source, len(data.datasets["ADSL"]) if "ADSL" in data.datasets else None, data.meta.get("study"))
    app = App(key, data.source, data, mods, filters(mods, data), label, round(time.perf_counter() - t0, 2))
    if key is not None:
        entry = {"key": key, "app": app}
        mem["app_cache"] = entry
        recent = dict(mem.get("app_caches") or {})
        recent.pop(key, None)
        recent[key] = entry
        mem["app_caches"] = dict(list(recent.items())[-KEEP_APPS:])
    log.info("App built in %.1fs", time.perf_counter() - t0)
    return app


def fast_ui(ui, data_entry=None):
    """A page function whose pages are kept once built: plain requests and
    ?data=<key> of data this session knows (one page per data, the last
    five); any other query (e.g. a state to restore) is built every time.
    `ui` is a function of the request ({"QUERY_STRING": ...}) or a fixed page."""
    if not callable(ui) or options.get()["app_cache"] is not True:
        return ui
    from . import data_source
    entry = data_entry or data_source.data_entry
    pages: dict = {}

    def page(request=None):
        query = str((request or {}).get("QUERY_STRING") or "").lstrip("?")
        params = urllib.parse.parse_qs(query)
        slot = (params.get("data") or ["(default)"])[0]
        keep = set(params) <= {"data"} and (slot == "(default)" or entry(slot) is not None)
        if keep and slot in pages:
            return pages[slot]
        out = ui(request)
        if keep:
            pages[slot] = out
            while len(pages) > 5:
                pages.pop(next(iter(pages)))
        return out
    page.pages = pages
    return page
