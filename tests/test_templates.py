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
    assert sum(t["stages"].values()) == t["blocks"]
    assert set(t["stages"]) == set(STAGE_IDS) - {"source"}


def test_older_population_template(sdtm):
    t = templates.by_id("ZEAL_ADSL_65")
    a = graph.run(t["graph"], sdtm).result
    assert set(a["AGEGR1"]) == {"<65", "65-<75", ">=75"}


def test_canvas_entries():
    e = templates.canvas_entries()
    assert all(x["type"] == "Dataset" and x["topic"] == templates.TOPIC for x in e)
    assert {x["id"] for x in e} == {t["id"] for t in templates.templates()}
