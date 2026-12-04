# SPDX-License-Identifier: MIT
"""The runtime's budgets (Gen 4's test-speed.R, for Zeal): a template
runs in seconds, an unchanged graph comes from the cache, data are read once."""
import time

from zeal import graph
from zeal.tlg import data, library
from zeal.tlg import run as tlgrun


def test_templates_run_within_budget():
    ds = data.study()
    for tid, budget in (("AET02", 3.0), ("DMT01", 2.0), ("TTET01", 3.0), ("MMRMT01", 4.0)):
        t0 = time.perf_counter()
        tlgrun.run_code(library.template(tid)["code"], ds)
        assert time.perf_counter() - t0 < budget, tid


def test_an_unchanged_graph_comes_from_the_cache():
    ds = data.study()
    cache = {}
    g = library.template("AET02")["graph"]
    graph.run(g, ds, cache=cache)
    t0 = time.perf_counter()
    res = graph.run(g, ds, cache=cache)
    assert time.perf_counter() - t0 < 0.5
    assert all(s.get("cached") for s in res.status["nodes"].values())


def test_the_study_is_built_once():
    t0 = time.perf_counter()
    data.study()
    assert time.perf_counter() - t0 < 0.05  # cached
