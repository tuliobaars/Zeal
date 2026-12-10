# SPDX-License-Identifier: MIT
"""Block registry, ADaM specification, and SDTM domain contract tests."""
from __future__ import annotations

import importlib
import inspect
import re
import warnings

import pytest

from zeal_sdtm import adam, blocks, contracts, graph, rlit
from zeal_sdtm.table import Table

BLOCKS = blocks.all_blocks()


def derives_of(spec, graph_node=None):
    d = spec["zeal"]["derives"]
    if isinstance(d, dict):
        a = next(a for a in graph_node["args"] if a["name"] == d["arg"])
        names = rlit.to_python(rlit.read(a["value"]))
        names = [names] if isinstance(names, str) else names
        return [n + s for n in names for s in d.get("suffixes", [""])]
    return list(d)


ADAM_PIPELINES = {"ADSL": graph.adsl_graph, "ADAE": graph.adae_graph}
ALL_PIPELINES = {
    "DM": graph.sdtm_dm_graph,
    "AE": graph.sdtm_ae_graph,
    "ADSL": graph.adsl_graph,
    "ADAE": graph.adae_graph,
}


def pipeline_derives(dataset):
    out = {}
    for n in ADAM_PIPELINES[dataset]()["nodes"]:
        if n.get("type") == "call":
            for v in derives_of(BLOCKS[n["fn"]].spec, n):
                out.setdefault(v, []).append(n["fn"])
    return out


@pytest.fixture(params=["ADSL", "ADAE"])
def ds_spec(request):
    return request.param, adam.spec_of(request.param)


def test_every_spec_variable_is_derived_by_its_declared_block(ds_spec):
    ds, spec = ds_spec
    who = pipeline_derives(ds)
    for v in spec["variables"]:
        want = v["derived_by"]
        got = who.get(v["name"])
        assert got and set(got) == {want} and len(got) == 1, (v["name"], got)


def test_every_derived_variable_is_in_the_spec(ds_spec):
    ds, spec = ds_spec
    names = {v["name"] for v in spec["variables"]}
    assert set(pipeline_derives(ds)) <= names


def test_spec_variables_are_well_formed(ds_spec):
    _, spec = ds_spec
    seen = set()
    for v in spec["variables"]:
        assert re.fullmatch(r"[A-Z][A-Z0-9]{0,7}", v["name"]), v["name"]
        assert len(v["label"]) <= 40, f"{v['name']}: label over 40 chars"
        assert v["type"] in ("text", "integer", "float", "date", "datetime")
        assert v["core"] in ("Req", "Cond", "Perm")
        assert v["rule"].strip()
        assert v["name"] not in seen
        seen.add(v["name"])


@pytest.mark.parametrize("fn", sorted(BLOCKS))
def test_block_matches_implementation_and_editors(fn):
    b = BLOCKS[fn]
    spec = b.spec
    mod, func = spec["zeal"]["impl"].split(":")
    assert getattr(importlib.import_module(mod), func) is b.impl
    params = list(inspect.signature(b.impl).parameters)
    assert spec["formals"] == params and params[0] == "data"
    arg_names = [a["name"] for a in spec["args"]]
    assert set(arg_names) == set(params[1:])
    for i in spec.get("insert", []):
        assert i["name"] in params
        if "value" in i:
            rlit.read(i["value"])
    wires = {a["name"] for a in spec["args"] if a["editor"] == "data"}
    read_wires = {r["arg"] for r in spec["zeal"]["reads"] if r["arg"] != "data"}
    assert wires == read_wires
    assert set(spec["zeal"]["dataset"]) <= {
        "DM", "SUPPDM", "AE", "EX", "LB",
        "DS", "MH", "DV", "CE", "HO", "CM", "SU", "PR", "VS", "EG", "PE", "QS", "SC", "IE", "SV",
        "ADSL", "ADAE", "T_DEMOG", "T_AE",
    }
    assert spec.get("icon") in blocks.icons()


def test_stages_never_go_backwards_in_any_pipeline():
    for make in ALL_PIPELINES.values():
        stages = [
            blocks.STAGE_IDS.index(BLOCKS[n["fn"]].spec["zeal"]["stage"])
            for n in make()["nodes"]
            if n.get("type") == "call"
        ]
        assert stages == sorted(stages)


@pytest.mark.parametrize("dataset", ["DM", "AE", "ADSL", "ADAE"])
def test_requires_are_met_in_pipeline_order(dataset):
    have = set()
    for n in ALL_PIPELINES[dataset]()["nodes"]:
        if n.get("type") != "call":
            continue
        spec = BLOCKS[n["fn"]].spec
        missing = set(spec["zeal"]["requires"]) - have
        assert not missing, f"{n['fn']} needs {missing}"
        have |= set(derives_of(spec, n))


def test_adam_and_sdtm_contract_validation(run_adsl, run_study, run_sdtm_study):
    assert contracts.validate_adam({"ADSL": run_adsl.result, "ADAE": run_study.result}, require_all=False)
    dm_id = next(n["id"] for n in graph.sdtm_study_graph()["nodes"] if n.get("fn") == "sdtm.validate_dm")
    dm = run_sdtm_study.value(dm_id)
    ae = run_sdtm_study.result
    assert contracts.validate_sdtm({"DM": dm, "AE": ae}, require_all=True)

    # Duplicate USUBJID in ADSL fails contract
    dup_adsl = Table.from_records([run_adsl.result.row(0), run_adsl.result.row(0)])
    with pytest.raises(contracts.ContractError, match="duplicated USUBJID"):
        contracts.validate_adam({"ADSL": dup_adsl}, require_all=False)

    # Missing required dataset fails when require_all=True
    with pytest.raises(contracts.ContractError, match="missing datasets"):
        contracts.validate_adam({"ADSL": run_adsl.result}, require_all=True)

    # Orphan AE subject triggers DataWarning
    bad_ae = Table.from_records([dict(ae.row(0), USUBJID="STUDY-001-SITE-99-SUBJ-9999")])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        contracts.validate_sdtm({"DM": dm, "AE": bad_ae}, require_all=True)
    assert any(issubclass(w.category, contracts.DataWarning) for w in caught)
