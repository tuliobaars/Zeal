# SPDX-License-Identifier: MIT
"""Canvas templates: every one runs; the empty boards say what is missing."""
import pytest

from zeal import graph, schema, templates
from zeal.registry import STAGE_IDS


@pytest.mark.parametrize("t", templates.templates(), ids=lambda t: t["id"])
def test_template(t, sdtm, adsl):
    assert schema.errors("zeal-graph", t["graph"]) == []
    res = graph.run(t["graph"], dict(sdtm, ADSL=adsl))
    st = res.status["nodes"]
    fin = [n["id"] for n in t["graph"]["nodes"] if n.get("fn") == "adam.finalize"]
    if t["id"].startswith("ZEAL_BLANK"):
        # the start runs; the output lists what is left to add
        assert all(st[i]["state"] == "error" and "not derived yet" in st[i]["error"] for i in fin)
    else:
        assert all(s["state"] == "ok" for s in st.values()), {k: v for k, v in st.items() if v["state"] != "ok"}
    zeal = [n for n in t["graph"]["nodes"] if n.get("type") == "call" and n["fn"].startswith("adam.")]
    assert sum(t["stages"].values()) == len(zeal) == (t["blocks"] if t["kind"] == "pipeline" else len(zeal))
    assert set(t["stages"]) == set(STAGE_IDS) - {"source"}
    assert t["board"] == (t["kind"] == "pipeline")


def test_older_population_template(sdtm):
    t = templates.by_id("ZEAL_ADSL_65")
    a = graph.run(t["graph"], sdtm).result
    assert set(a["AGEGR1"]) == {"<65", "65-<75", ">=75"}


def test_canvas_entries():
    e = templates.canvas_entries()
    kind = {t["id"]: t["kind"] for t in templates.templates()}
    assert all(x["type"] == "Dataset" and x["topic"] == templates.TOPIC for x in e if kind[x["id"]] == "pipeline")
    assert all(x["type"] in ("Table", "Listing") and x["topic"] == templates.FLOW_TOPIC for x in e if kind[x["id"]] == "flow")
    assert {x["id"] for x in e} == {t["id"] for t in templates.templates()}


@pytest.mark.parametrize("tid", [f[0] for f in templates.FLOWS])
def test_a_flow_from_sdtm_gives_the_outputs_own_result(tid, sdtm):
    """A flow (SDTM -> ADaM by Zeal's blocks -> a TLG output): its result is the output's template run on the
    ADSL and ADAE the flow built (the composition changes nothing but where the data come from)."""
    from zeal.tlg import run as tlgrun
    t = templates.by_id(tid)
    flow = graph.run(t["graph"], dict(sdtm))
    st = flow.status["nodes"]
    assert all(s["state"] == "ok" for s in st.values()), {k: v for k, v in st.items() if v["state"] != "ok"}
    built = {next(a["value"].strip('"') for a in n["args"] if a["name"] == "dataset"): flow.values[n["id"]]
             for n in t["graph"]["nodes"] if n.get("fn") == "adam.finalize"}
    built.update({ds: flow.values[i] for ds, i in t.get("provides", {}).items()})  # ADLB's analysis records (LBT01)
    ref = graph.run(templates.graph_of(t["output"]), dict(sdtm, **built))
    a, b = flow.values[t["graph"]["result"]], ref.values[ref.status["result"]]
    assert tlgrun.to_text(a) == tlgrun.to_text(b)
    # its ADaM part is Zeal's pipeline, its output part the template's blocks, all in one graph
    fns = [n.get("fn") for n in t["graph"]["nodes"]]
    assert "adam.finalize" in fns and not any(n.get("type") == "dataset" and n["dataset"] in ("ADSL", "ADAE") for n in t["graph"]["nodes"])


def test_templates_are_cached_but_not_shared():
    a = templates.templates()
    a[0]["graph"]["nodes"].clear()
    assert templates.templates()[0]["graph"]["nodes"]
