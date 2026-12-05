# SPDX-License-Identifier: MIT
"""Zeal's own contract: the blocks (registry), the ADSL spec and the code
agree, in both directions, as a define.xml must agree with its programs."""
import importlib
import inspect
import re

import pytest

from zeal import pipelines, registry, rlit
from zeal.registry import zeal_blocks

BLOCKS = zeal_blocks()


def derives_of(spec, graph_node=None):
    d = spec["zeal"]["derives"]
    if isinstance(d, dict):
        a = next(a for a in graph_node["args"] if a["name"] == d["arg"])
        names = rlit.to_python(rlit.read(a["value"]))
        names = [names] if isinstance(names, str) else names
        return [n + s for n in names for s in d.get("suffixes", [""])]
    return list(d)


PIPELINES = {"ADSL": pipelines.adsl_graph, "ADAE": pipelines.adae_graph, "ADLB": pipelines.adlb_graph}


def pipeline_derives(dataset):
    """variable -> the blocks deriving it, in the dataset's pipeline."""
    out = {}
    for n in PIPELINES[dataset]()["nodes"]:
        if n.get("type") == "call":
            for v in derives_of(BLOCKS[n["fn"]].spec, n):
                out.setdefault(v, []).append(n["fn"])
    return out


@pytest.fixture(params=["ADSL", "ADAE", "ADLB"])
def ds_spec(request):
    from zeal import adam
    return request.param, adam.spec_of(request.param)


def test_every_spec_variable_is_derived_by_exactly_its_block(ds_spec):
    ds, spec = ds_spec
    who = pipeline_derives(ds)
    for v in spec["variables"]:
        want = v["derived_by"]
        got = who.get(v["name"])
        # SMQ01 and SMQ02 come from two blocks of the same function
        assert got and set(got) == {want} and (len(got) == 1), (v["name"], got)


def test_every_derived_variable_is_in_the_spec(ds_spec):
    ds, spec = ds_spec
    names = {v["name"] for v in spec["variables"]}
    assert set(pipeline_derives(ds)) <= names


def test_spec_names_blocks_that_exist(ds_spec):
    _, spec = ds_spec
    assert {v["derived_by"] for v in spec["variables"]} <= set(BLOCKS)


def test_spec_variables_are_well_formed(ds_spec):
    _, spec = ds_spec
    seen = set()
    for v in spec["variables"]:
        assert re.fullmatch(r"[A-Z][A-Z0-9]{0,7}", v["name"]), v["name"]
        assert len(v["label"]) <= 40, f"{v['name']}: label over 40 characters (SAS XPT)"
        assert v["type"] in ("text", "integer", "float", "date", "datetime")
        assert v["core"] in ("Req", "Cond", "Perm")
        assert v["rule"].strip()
        assert v["name"] not in seen
        seen.add(v["name"])


@pytest.mark.parametrize("fn", sorted(BLOCKS))
def test_block_matches_its_implementation(fn):
    b = BLOCKS[fn]
    spec = b.spec
    mod, func = spec["zeal"]["impl"].split(":")
    assert getattr(importlib.import_module(mod), func) is b.impl
    params = list(inspect.signature(b.impl).parameters)
    assert spec["formals"] == params and params[0] == "data"
    arg_names = [a["name"] for a in spec["args"]]
    assert set(arg_names) <= set(params[1:]), "an editor for an argument the function does not take"
    assert set(params[1:]) <= set(arg_names), "an argument without an editor"
    for i in spec.get("insert", []):
        assert i["name"] in params
    # every wire (editor "data") is an SDTM input it declares, and back
    wires = {a["name"] for a in spec["args"] if a["editor"] == "data"}
    reads = {r["arg"] for r in spec["zeal"]["reads"] if r["arg"] != "data"}
    assert wires == reads
    # the summary only names its arguments
    for key in re.findall(r"\{\??([^{}?]+)", spec.get("summary", "")):
        assert key in params or key.isdigit() or key == "...", key
    # insert values are readable literals (or wires)
    for i in spec.get("insert", []):
        if "value" in i:
            rlit.read(i["value"])
    assert set(spec["zeal"]["dataset"]) <= {"ADSL", "ADAE", "ADLB"}
    assert spec.get("icon") in registry.icons()


def test_no_clash_with_the_r_blocks_and_they_come_first():
    from zeal import r_build
    td = r_build.registry()
    merged = registry.registry_client(td)
    fns = [b["fn"] for b in merged["blocks"]]
    assert len(fns) == len(set(fns))
    assert fns[:68] == [b["fn"] for b in td["blocks"]]
    assert [c["id"] for c in merged["categories"]][:8] == [c["id"] for c in td["categories"]]
    assert merged["datasets"]["ADSL"] == td["datasets"]["ADSL"]
    assert merged["datasets"]["DM"].startswith("Demographics")


def test_stages_never_go_backwards():
    """The pipelines read left to right on the board: stage order = pipe order."""
    from zeal.registry import STAGE_IDS
    for make in PIPELINES.values():
        st = [STAGE_IDS.index(BLOCKS[n["fn"]].spec["zeal"]["stage"]) for n in make()["nodes"] if n.get("type") == "call"]
        assert st == sorted(st)


@pytest.mark.parametrize("dataset", ["ADSL", "ADAE", "ADLB"])
def test_requires_are_met_in_pipeline_order(dataset):
    """Each block's required columns exist when it runs: derived by a block
    above it or read from the source by the first block."""
    have = set()
    for n in PIPELINES[dataset]()["nodes"]:
        if n.get("type") != "call":
            continue
        spec = BLOCKS[n["fn"]].spec
        missing = set(spec["zeal"]["requires"]) - have
        assert not missing, f"{n['fn']} needs {missing}"
        have |= set(derives_of(spec, n))
