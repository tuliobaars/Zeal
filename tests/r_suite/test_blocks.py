# SPDX-License-Identifier: MIT
"""test-blocks.R: block graphs: code -> blocks -> code (zeal.r.graph),
evaluation block by block (zeal.graph with the R interpreter, zeal.tlg),
the registry."""
import re

import pandas as pd
import pytest

from zeal import graph as G
from zeal.codegen import common
from zeal.r import ast as A
from zeal.r.graph import (_clean, assigned_names, assignment_target, compile_r, fmt, graph_deps, graph_from_code,
                          graph_packages, node_defines)
from zeal.r.parse import parse, parse_one
from zeal.tlg import library
from zeal.tlg import run as tlgrun
from zeal.tlg.rfun import BUILTINS, r

CATALOG = library.templates()
REG = common.registry()


def strip_library(exprs):
    return [e for e in exprs if not (isinstance(e, A.Call) and e.fname == "library")]


def ids_of(g):
    return [n["id"] for n in g["nodes"]]


def node_of(g, i):
    return next(n for n in g["nodes"] if n["id"] == i)


def first_node(g, fn):
    return next(n for n in g["nodes"] if n.get("fn") == fn)


def named(g, name, k=0):
    return [n for n in g["nodes"] if n.get("name") == name][k]


# ---- code -> blocks -> code -----------------------------------------------------------------------

@pytest.mark.parametrize("t", CATALOG, ids=lambda t: t["id"])
def test_every_tlg_template_becomes_blocks_and_back_into_the_same_code(t):
    """R: test-blocks.R › every TLG template becomes blocks and back into the same code"""
    src = t.get("source") or t["code"]
    g = graph_from_code(src)
    out = compile_r(g)
    assert out["errors"] == {}
    assert strip_library(parse(out["code"]).exprs) == strip_library(parse(src).exprs)
    libs = [e.args[0].value.name for e in parse(src).exprs if isinstance(e, A.Call) and e.fname == "library"]
    assert g["packages"] == list(dict.fromkeys(libs))


def _expand(stmts):
    """Each variable replaced by its expression: what every named variable ends up being."""
    def subst(e, m):
        if isinstance(e, A.Sym):
            return m.get(e.name, e)
        if isinstance(e, A.Call):
            return A.Call(subst(e.fn, m), [A.Arg(a.name, a.value if a.value is A.MISSING else subst(a.value, m)) for a in e.args])
        return e
    m, trace = {}, []
    for s in strip_library(stmts):
        target = assignment_target(s)
        if target is not None:
            m[target] = subst(s.args[1].value, m)
            if not target.startswith(".bk_"):
                trace.append((target, m[target]))
        else:
            for v in assigned_names(s):
                m.pop(v, None)
            trace.append(("<code>", subst(s, m)))
    return trace


@pytest.mark.parametrize("t", CATALOG, ids=lambda t: t["id"])
def test_block_by_block_every_template_computes_the_same_values_as_its_code(t):
    """R: test-blocks.R › block by block, every template computes the same values as its code"""
    g = graph_from_code(t.get("source") or t["code"])
    clean = parse(compile_r(g)["code"]).exprs
    debug = [e for st in compile_r(g, mode="debug")["steps"] for e in st["exprs"]]
    assert _expand(debug) == _expand(clean)


def test_pipes_become_stacks_whole_argument_variables_become_wires_comments_become_notes():
    """R: test-blocks.R › pipes become stacks, whole-argument variables become wires, comments become notes"""
    g = graph_from_code('''
library(tern)

# the safety population
adsl <- ADSL %>% filter(SAFFL == "Y")
lyt <- basic_table() %>% split_cols_by("ARM") %>% analyze_vars(vars = c("AGE", "SEX"))
result <- build_table(lyt, df = adsl)
''')
    assert g["packages"] == ["tern"]
    assert [n["type"] for n in g["nodes"]] == ["dataset", "call", "call", "call", "call", "call"]
    adsl = first_node(g, "filter")
    assert node_of(g, adsl["input"])["dataset"] == "ADSL"
    assert adsl["name"] == "adsl" and adsl["note"] == "the safety population"
    assert adsl["args"] == [{"name": "", "value": 'SAFFL == "Y"'}]
    split = first_node(g, "split_cols_by")
    assert node_of(g, split["input"])["fn"] == "basic_table" and split["op"] == "%>%"
    assert first_node(g, "analyze_vars")["name"] == "lyt"
    bt = first_node(g, "build_table")
    assert bt["args"][0] == {"name": "", "ref": first_node(g, "analyze_vars")["id"]}
    assert bt["args"][1] == {"name": "df", "ref": adsl["id"]}
    assert g["result"] == bt["id"]


def test_ggplot2_layers_are_added_with_plus_other_statements_are_code_blocks():
    """R: test-blocks.R › ggplot2 layers are added with +; other statements are code blocks"""
    g = graph_from_code('''
p <- ggplot(ADSL, aes(AGE)) + geom_histogram(bins = 10) + theme_minimal()
if (nrow(ADSL) > 0) n <- nrow(ADSL)
m <- n + 1
''')
    hist = first_node(g, "geom_histogram")
    assert hist["op"] == "+" and node_of(g, hist["input"])["fn"] == "ggplot"
    assert first_node(g, "theme_minimal")["name"] == "p"
    code = next(n for n in g["nodes"] if n["type"] == "code")
    assert node_defines(code) == ["n"]
    m = named(g, "m")  # `n + 1` is not a chain: an expression block, which uses the code block
    assert m["type"] == "expr"
    assert graph_deps(g)[m["id"]]["implicit"] == [code["id"]]


def test_variables_resolve_to_their_last_assignment_before_the_block():
    """R: test-blocks.R › variables resolve to their last assignment before the block"""
    g = graph_from_code("x <- c(1, 2)\ny <- x[1] + 1\nx <- c(x, 3)\nz <- x[2] * 2\n")
    d = graph_deps(g)
    assert d[named(g, "y")["id"]]["implicit"] == [named(g, "x", 0)["id"]]
    assert d[named(g, "z")["id"]]["implicit"] == [named(g, "x", 1)["id"]]
    assert named(g, "x", 1)["args"][0] == {"name": "", "ref": named(g, "x", 0)["id"]}  # a whole argument: a wire


# ---- compiling edited graphs ---------------------------------------------------------------------------

def graph(*nodes):
    return {"version": 1, "packages": [], "nodes": list(nodes), "result": None}


def call_node(i, fn, *args, input=None, name=None, order=None, off=None):
    return _clean({"id": i, "type": "call", "fn": fn, "args": list(args), "input": input, "op": "%>%" if input else None,
                   "name": name, "order": order, "off": off})


def arg(value, name=""):
    return {"name": name, "value": value}


def wire(ref, name=""):
    return {"name": name, "ref": ref}


def test_stacked_blocks_become_one_chain_named_after_its_last_named_block_new_chains_get_a_name():
    """R: test-blocks.R › stacked blocks become one chain, named after its last named block; new chains get a name"""
    g = graph({"id": "d", "type": "dataset", "dataset": "ADAE", "order": 1},
              call_node("f", "filter", arg('AESER == "Y"'), input="d", order=2),
              call_node("m", "mutate", arg("TRUE", "X"), input="f", order=3, name="ae"),
              call_node("s", "head", arg("5"), input="m", order=4))
    assert strip_library(parse(compile_r(g)["code"]).exprs) == parse(
        'ae <- ADAE %>% filter(AESER == "Y") %>% mutate(X = TRUE)\nadae <- ae %>% head(5)').exprs


def test_a_bypassed_block_passes_its_input_through():
    """R: test-blocks.R › a bypassed block passes its input through"""
    g = graph({"id": "d", "type": "dataset", "dataset": "ADSL", "order": 1},
              call_node("f", "filter", arg("AGE > 40"), input="d", order=2, off=True),
              call_node("h", "head", arg("3"), input="f", order=3, name="x"))
    assert strip_library(parse(compile_r(g)["code"]).exprs) == parse("x <- ADSL %>% head(3)").exprs
    steps = compile_r(g, mode="debug")["steps"]
    assert steps[0]["exprs"][0] == parse_one(".bk_f <- ADSL")


def test_problems_are_reported_on_their_block_the_blocks_after_them_wait():
    """R: test-blocks.R › problems are reported on their block; the blocks after them wait"""
    g = graph({"id": "d", "type": "dataset", "dataset": "ADSL", "order": 1},
              call_node("f", "filter", arg("AGE > "), input="d", order=2),
              call_node("h", "head", arg("3"), input="f", order=3),
              call_node("lonely", "filter", arg("AGE > 1"), order=4),
              call_node("b", "build_table", wire("nowhere"), order=5),
              call_node("e", "mutate", arg(""), input="d", order=6),
              call_node("u", "build_table", {"name": "df", "value": None}, order=7))
    out = compile_r(g, mode="debug", registry=REG)
    assert "not valid R code" in out["errors"]["f"]
    assert "below another block" in out["errors"]["lonely"]
    assert "no longer exists" in out["errors"]["b"]
    assert "is empty" in out["errors"]["e"]
    assert "not connected" in out["errors"]["u"]
    assert "h" in out["failed"] and "h" not in out["errors"]


def test_a_loop_is_reported_not_followed():
    """R: test-blocks.R › a loop is reported, not followed"""
    g = graph(call_node("a", "head", input="b", order=1), call_node("b", "head", input="a", order=2))
    out = compile_r(g, mode="debug")
    assert set(out["errors"]) == {"a", "b"}
    assert "loop" in out["errors"]["a"]


def test_long_code_is_wrapped_readably_and_parses_to_the_same_expression():
    """R: test-blocks.R › long code is wrapped readably and parses to the same expression"""
    e = parse_one('result <- build_table(lyt, df = adae, alt_counts_df = adsl) %>% prune_table() %>% '
                  'sort_at_path(path = c("AEBODSYS", "*", "AEDECOD"), scorefun = score_occurrences, decreasing = TRUE)')
    txt = fmt(e, width=60)
    assert all(len(x) <= 70 for x in txt.split("\n"))
    assert "%>%\n  prune_table()" in txt
    assert parse_one(txt) == e
    assert fmt(parse_one("x <- f(1)")) == "x <- f(1)"
    # names that are not syntactic keep their backticks
    e2 = parse_one('g <- list(`- Any Grade -` = c("1", "2", "3", "4", "5"), `Grade 1-2` = c("1", "2"), `Grade 3-4` = c("3", "4"))')
    assert parse_one(fmt(e2, width=40)) == e2


# ---- running --------------------------------------------------------------------------------------------

DATASETS = {"ADSL": pd.DataFrame({"USUBJID": [f"S{i}" for i in range(1, 11)], "AGE": [25, 31, 38, 44, 47, 52, 58, 63, 67, 71]})}


def test_blocks_run_one_by_one_sizes_values_and_the_result():
    """R: test-blocks.R › blocks run one by one: sizes, values and the result"""
    g = graph_from_code("old <- ADSL %>% filter(AGE >= 50)\nn <- nrow(old)")
    res = G.run(g, DATASETS)
    st = res.status["nodes"]
    data_id = ids_of(g)[0]
    assert {k: st[data_id][k] for k in ("state", "kind", "rows", "cols")} == {"state": "ok", "kind": "data", "rows": 10, "cols": 2}
    assert st[named(g, "old")["id"]]["rows"] == 5
    n = named(g, "n")["id"]
    assert st[n]["kind"] == "value"
    assert tlgrun.as_pandas(res.values[n]).to_list() == [5]
    assert res.status["result"] == n
    # the columns of data blocks, for the column pickers
    assert [c["n"] for c in res.status["schemas"][st[named(g, "old")["id"]]["schema"]]] == ["USUBJID", "AGE"]


def test_a_failing_block_shows_its_error_the_blocks_after_it_wait_the_others_still_run():
    """R: test-blocks.R › a failing block shows its error; the blocks after it wait; the others still run"""
    g = graph_from_code("a <- ADSL %>% filter(NOPE > 1)\nb <- nrow(a)\nc <- nrow(ADSL)")
    st = G.run(g, DATASETS).status["nodes"]
    state = lambda name: st[named(g, name)["id"]]  # noqa: E731
    assert state("a")["state"] == "error" and "NOPE" in state("a")["error"]
    assert state("b")["state"] == "blocked"
    assert state("c")["state"] == "ok"


def test_values_are_cached_per_block_a_change_only_re_runs_the_blocks_after_it():
    """R: test-blocks.R › values are cached per block: a change only re-runs the blocks after it"""
    calls = {"n": 0}

    @r("counting")
    def counting(x):
        calls["n"] += 1
        return x
    try:
        cache = {}
        g = graph_from_code("a <- ADSL %>% counting()\nb <- a %>% head(3)")
        G.run(g, DATASETS, cache=cache)
        assert calls["n"] == 1
        G.run(g, DATASETS, cache=cache)
        assert calls["n"] == 1
        g2 = graph_from_code("a <- ADSL %>% counting()\nb <- a %>% head(4)")
        r2 = G.run(g2, DATASETS, cache=cache)
        assert calls["n"] == 1
        assert r2.status["nodes"][ids_of(g2)[2]]["rows"] == 4
    finally:
        BUILTINS.pop("counting", None)


def test_a_code_block_that_assigns_nothing_runs():
    """R: test-blocks.R › a code block that assigns nothing (e.g. set.seed) runs (regression)"""
    g = graph_from_code("set.seed(1)\nx <- sample(nrow(ADSL), 1)")
    res = G.run(g, DATASETS)
    assert all(s["state"] == "ok" for s in res.status["nodes"].values())
    code = next(n for n in g["nodes"] if n["type"] == "code")
    assert res.status["nodes"][code["id"]]["info"] == "no value"
    from zeal.tlg.vec import NULL
    assert res.values[code["id"]] is NULL
    # R's generator: set.seed(1); sample(10, 1) is 9 in R too
    assert tlgrun.as_pandas(res.values[named(g, "x")["id"]]).to_list() == [9]


def test_packages_the_code_needs_are_checked_first():
    """R: test-blocks.R › packages the code needs are checked first"""
    g = graph_from_code("library(notapackage123)\nx <- nrow(ADSL)")
    st = G.run(g, DATASETS).status["nodes"][named(g, "x")["id"]]
    assert st["state"] == "missing" and "notapackage123" in st["error"]


def test_the_result_the_graphs_choice_else_result_else_the_last_output_nobody_uses():
    """R: test-blocks.R › the result: the graph's choice, else `result`, else the last output nobody uses"""
    g = graph_from_code("a <- nrow(ADSL)\nresult <- a + 1\nz <- 3")
    assert G.run(g, DATASETS).status["result"] == named(g, "result")["id"]
    g["result"] = ids_of(g)[0]
    assert G.run(g, DATASETS).status["result"] == ids_of(g)[0]
    g2 = graph_from_code("a <- nrow(ADSL)\nb <- a + 1\nz <- 3")
    assert G.run(g2, DATASETS).status["result"] == named(g2, "z")["id"]


def test_values_are_described_for_the_blocks_status_line():
    """R: test-blocks.R › values are described for the blocks' status line"""
    ev = lambda code: tlgrun.run_code("result <- " + code, DATASETS)[1]  # noqa: E731
    d = tlgrun.describe(ev("data.frame(a = 1:3)"))
    assert {k: d[k] for k in ("kind", "rows", "cols")} == {"kind": "data", "rows": 3, "cols": 1}
    assert tlgrun.describe(ev('c("a", "b")'))["kind"] == "value"
    assert "'a', 'b'" in tlgrun.describe(ev('c("a", "b")'))["info"] or '"a", "b"' in tlgrun.describe(ev('c("a", "b")'))["info"] \
        or "a, b" in tlgrun.describe(ev('c("a", "b")'))["info"]
    assert "26 values" in tlgrun.describe(ev("letters"))["info"]
    assert tlgrun.describe(ev("list(a = 1)"))["info"] == "list: a"
    assert tlgrun.describe(ev("basic_table()"))["kind"] == "layout"
    assert tlgrun.describe(ev("ggplot(ADSL, aes(AGE, AGE)) + geom_point()"))["kind"] == "plot"
    schema = G.schema_of(pd.DataFrame({"f": pd.Categorical(["b", "a"]), "n": [1.5, 3], "l": pd.array([True, None], dtype="boolean"),
                                       "s": ["x", "y"], "i": pd.array([1, 2], dtype="Int64")}))
    assert [c["t"] for c in schema] == ["fct", "num", "lgl", "chr", "int"]
    assert schema[0]["v"] == ["a", "b"] and schema[1]["r"] == [1.5, 3.0] and schema[2]["v"] == ["TRUE"]


# ---- the registry -------------------------------------------------------------------------------------------

def test_the_registry_one_entry_per_function_valid_categories_and_editors():
    """R: test-blocks.R › the registry: one entry per function, valid categories and editors"""
    reg = library.registry()
    fns = [b["fn"] for b in reg["blocks"]]
    assert len(fns) == len(set(fns))
    cats = {c["id"] for c in reg["categories"]}
    editors = {"column", "columns", "symbols", "conditions", "assign", "labels", "text", "number", "bool", "choice", "strings",
               "named", "aes", "data", "code"}
    for b in reg["blocks"]:
        assert b["cat"] in cats and b["label"] and b["help"], b["fn"]
        for a in b.get("args") or []:
            assert a["editor"] in editors, (b["fn"], a["name"])
        keys = [re.sub(r"^\{\??|[?}].*$", "", k) for k in re.findall(r"\{[^}]+\}", b.get("summary") or "")]
        known = set(b.get("formals") or []) | {a["name"] for a in b.get("args") or []} | {"..."} | {str(i + 1) for i in range(len(b.get("formals") or []))}
        assert set(keys) <= known, b["fn"]


def test_every_palette_block_can_be_added_and_compiled():
    """R: test-blocks.R › every palette block can be added and compiled"""
    for b in [b for b in library.registry()["blocks"] if b.get("palette")]:
        args = [({"name": a["name"], "ref": "d"} if "ref" in a else a) for a in b.get("insert") or []]
        n = _clean({"id": "n", "type": "call", "fn": b["fn"], "args": args, "input": "d" if b.get("input") else None,
                    "op": b.get("op") or "%>%", "order": 2})
        g = graph({"id": "d", "type": "dataset", "dataset": "ADSL", "order": 1}, n)
        out = compile_r(g, registry=REG)
        # a block may need settings (e.g. a column) before it runs, but its code is valid R
        if out["errors"]:
            assert "empty" in out["errors"]["n"], b["fn"]
        else:
            parse(out["code"])


def test_a_canvas_built_from_scratch_attaches_the_packages_its_blocks_need():
    """R: test-blocks.R › a canvas built from scratch attaches the packages its blocks need"""
    g = graph(call_node("t", "basic_table", order=1, name="lyt"), {"id": "d", "type": "dataset", "dataset": "ADSL", "order": 2},
              call_node("p", "ggplot", arg("aes(x = AGE)"), input="d", order=3))
    assert graph_packages(g, REG) == ["tern", "ggplot2"]
    assert re.match(r"^library\(tern\)\nlibrary\(ggplot2\)", compile_r(g, registry=REG)["code"])
    for t in CATALOG:  # the templates already attach what they use
        g = graph_from_code(t.get("source") or t["code"])
        assert graph_packages(g, REG) == g["packages"], t["id"]


def test_every_templates_blocks_compile_without_problems_against_the_registry():
    """R: test-blocks.R › every template's blocks compile without problems against the registry"""
    for t in CATALOG:
        assert compile_r(graph_from_code(t.get("source") or t["code"]), mode="debug", registry=REG)["errors"] == {}, t["id"]


@pytest.fixture(scope="module")
def study():
    from zeal.tlg import data
    return data.study()


@pytest.mark.parametrize("t", CATALOG, ids=lambda t: t["id"])
def test_on_the_canvas_every_template_gives_the_same_result_as_in_the_tlg_catalog(t, study):
    """R: test-blocks.R › on the canvas, every template gives the same result as in the TLG Catalog"""
    _, reference = tlgrun.run_code(t["code"], study)
    g = graph_from_code(t["code"])
    res = G.run(g, study)
    bad = {k: v.get("error") for k, v in res.status["nodes"].items() if v["state"] != "ok"}
    assert bad == {}
    value = res.values[res.status["result"]]
    assert type(value) is type(reference)
    if tlgrun.kind_of(reference) == "table":
        assert tlgrun.to_text(value) == tlgrun.to_text(reference)
    elif tlgrun.kind_of(reference) in ("listing", "data"):
        assert tlgrun.describe(value).get("rows") == tlgrun.describe(reference).get("rows")
