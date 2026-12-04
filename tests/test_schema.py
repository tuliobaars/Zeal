# SPDX-License-Identifier: MIT
"""The JSON Schemas describe what Gen 4 really sends (its registry, its 139
template graphs, the statuses R computed) and what Zeal adds; and they
reject what they must."""
import copy

import pytest

from zeal import registry, schema, r_build

pytestmark = pytest.mark.r_contract


def test_every_r_block_is_a_valid_zeal_block():
    """The block schema's core is Gen 4's: all 68 blocks, as R sends them."""
    blocks = r_build.registry()["blocks"]
    assert len(blocks) == 68
    problems = {b["fn"]: schema.errors("zeal-block", b) for b in blocks}
    assert {k: v for k, v in problems.items() if v} == {}


def test_r_registry_and_the_merged_one_are_valid():
    assert schema.errors("zeal-registry", r_build.registry()) == []
    merged = registry.registry_client(r_build.registry())
    assert schema.errors("zeal-registry", merged) == []
    assert len(merged["blocks"]) == 68 + len(registry.zeal_blocks())


def test_zeal_blocks_are_valid():
    for fn, b in registry.zeal_blocks().items():
        assert schema.errors("zeal-block", b.spec) == [], fn


def test_every_r_template_graph_is_valid():
    tpl = r_build.payload()["canvas"]["templates"]
    assert len(tpl) == 139
    bad = {k: schema.errors("zeal-graph", t["graph"]) for k, t in tpl.items()}
    assert {k: v for k, v in bad.items() if v} == {}


def test_every_status_r_computed_is_valid():
    """1,863 block statuses computed by R when the page was built."""
    p = r_build.payload()["canvas"]
    n = 0
    for k, t in p["templates"].items():
        msg = dict(t["status"], schemas={})
        assert schema.errors("zeal-status", msg) == [], k
        n += len(t["status"]["nodes"])
    assert n == 1863
    for key, cols in list(p["schemas"].items())[:40]:
        assert schema.errors("zeal-status", {"nodes": {}, "schemas": {key: cols}}) == []


def test_zeal_graph_and_status_are_valid(run_adsl):
    from zeal import pipelines
    assert schema.errors("zeal-graph", pipelines.adsl_graph()) == []
    assert schema.errors("zeal-status", run_adsl.status) == []


def _block():
    return copy.deepcopy(registry.zeal_blocks()["adam.derive_trt_dates"].spec)


@pytest.mark.parametrize("mutate,expect", [
    (lambda b: b.pop("zeal"), "'zeal' is a required property"),
    # derives is oneOf(list of names, {arg}): a bad name fails both branches
    (lambda b: b["zeal"]["derives"].append("trtsdtm"), "is not valid under any of the given schemas"),
    (lambda b: b["zeal"]["derives"].append("TRTSDTMXX"), "is not valid under any of the given schemas"),
    (lambda b: b["args"][0].update(editor="slider"), "is not one of"),
    (lambda b: b.update(cat="sdtm"), "is not one of"),
    (lambda b: b["zeal"].update(rows="many"), "is not one of"),
    (lambda b: b["zeal"].update(impl="no colon"), "does not match"),
    (lambda b: b["zeal"]["reads"][0].update(domain="exposure"), "does not match"),
    (lambda b: b.update(input=False), "True was expected"),
    (lambda b: b.update(formals=["x", "ex"]), "'data' was expected"),
    (lambda b: b.update(extra=1), "Additional properties"),
    (lambda b: b["insert"].append({"name": "x", "value": "1", "ref": None}), "is valid under each of"),
])
def test_schema_rejects(mutate, expect):
    b = _block()
    mutate(b)
    errs = schema.errors("zeal-block", b)
    assert errs and any(expect in e for e in errs), errs


def test_graph_schema_rejects():
    from zeal import pipelines
    g = pipelines.adsl_graph()
    g["nodes"][0]["id"] = "x1"
    assert schema.errors("zeal-graph", g)
    g = pipelines.adsl_graph()
    g["nodes"][7]["args"][0] = {"name": "supp"}  # neither value nor ref
    assert schema.errors("zeal-graph", g)
    g = pipelines.adsl_graph()
    del g["nodes"][6]["fn"]
    assert schema.errors("zeal-graph", g)
