# SPDX-License-Identifier: MIT
"""Raw EDC -> SDTM -> ADaM -> TLG: the end-to-end pipeline, the table blocks, their R / SAS
programs, the compiled Python, the CLI, and what happens when an input is broken."""
from __future__ import annotations

import csv
import json
import math
import statistics

import pytest

from zeal_sdtm import adam, blocks, cli, compiler, e2e, fixtures, graph, runner, tlg
from zeal_sdtm.codegen import to_r, to_sas
from zeal_sdtm.codegen.rrun import r_engine
from zeal_sdtm.codegen.saslint import lint_sas
from zeal_sdtm.codegen.verify import verify_r
from zeal_sdtm.graph import GraphBuilder, Ref
from zeal_sdtm.table import Table

needs_r = pytest.mark.skipif(r_engine() is None, reason="no R engine: install R, or Node.js with `npm install webr`")
E2E = graph.raw_tlg_graph()
NAMED = {n["name"]: n["id"] for n in E2E["nodes"] if n.get("name")}


def _collect(fn, *args, **kwargs):
    tok, sink = adam.collecting()
    try:
        return fn(*args, **kwargs), sink
    finally:
        adam.stop_collecting(tok)


@pytest.fixture(scope="module")
def run(raw_edc):
    return e2e.run_study(raw_edc)


# ---- the graph ---------------------------------------------------------------------------------

def test_graph_chains_every_layer():
    assert E2E["template"] == "ZEAL_RAW_TLG" and E2E["type"] == "Table" and E2E["version"] == 1
    assert list(NAMED) == ["dm", "suppdm", "ex", "ds", "ae", "vs", "lb", "adsl", "adae", "t_demog", "t_ae"]
    assert E2E["result"] == NAMED["t_ae"]
    fns = [n.get("fn") for n in E2E["nodes"] if n["type"] == "call"]
    for dom in ("ae", "ex", "lb"):  # the --DY / --SEQ steps of the AE, EX and LB lanes
        i = fns.index(f"sdtm.{dom}_from_raw")
        assert fns[i + 1:i + 4] == ["sdtm.derive_dy", "sdtm.derive_seq", f"sdtm.validate_{dom}"]
    nodes = {n["id"]: n for n in E2E["nodes"]}
    demog, ae_t = nodes[NAMED["t_demog"]], nodes[NAMED["t_ae"]]
    assert demog["input"] == NAMED["adsl"] and ae_t["input"] == NAMED["adae"]
    assert {a["name"]: a.get("ref") for a in ae_t["args"] if "ref" in a} == {"adsl": NAMED["adsl"]}
    sources = sorted(n["dataset"] for n in E2E["nodes"] if n["type"] == "dataset")
    assert sources == sorted(["RAW_DM", "RAW_RAND", "RAW_BIOMARKER", "RAW_EX", "RAW_DS", "RAW_AE", "RAW_VS", "RAW_LB"])


def test_registered_as_template_and_cli_pipeline():
    t = {t["id"]: t for t in graph.templates_catalog()}["ZEAL_RAW_TLG"]
    assert t["category"] == "End to end" and t["featured"] and t["graph"] == E2E
    assert t["lanes"] == ["DM", "SUPPDM", "EX", "DS", "AE", "VS", "LB", "ADSL", "ADAE", "T_DEMOG", "T_AE"]
    assert t["blocks"] == 45 and t["stages"]["start"] == 11
    assert {"raw_tlg", "e2e", "raw_study", "raw_adsl"} <= set(cli.PIPELINES)
    assert cli._select_graph("raw_tlg") == cli._select_graph("e2e") == cli._select_graph("ZEAL_RAW_TLG") == E2E
    assert blocks.DATASET_LABELS["T_DEMOG"] and blocks.DATASET_LABELS["T_AE"]


def test_every_block_runs_and_tables_are_table_outputs(run):
    assert run.failed_nodes == {} and run.ok
    st = run.result.status["nodes"]
    assert {st[NAMED["t_demog"]]["kind"], st[NAMED["t_ae"]]["kind"]} == {"table"}
    assert {st[NAMED[n]]["kind"] for n in ("dm", "lb", "adsl", "adae")} == {"data"}
    assert {n: t.nrows for n, t in run.datasets.items()} == {
        "dm": 24, "suppdm": 91, "ex": 86, "ds": 90, "ae": 50, "vs": 469, "lb": 267, "adsl": 23, "adae": 49,
        "t_demog": 33, "t_ae": 19}


def test_sdtm_of_the_pipeline_has_seq_and_dy_and_conforms(run):
    for dom, seq, dys in (("ae", "AESEQ", ("AESTDY", "AEENDY")), ("ex", "EXSEQ", ("EXSTDY", "EXENDY")), ("lb", "LBSEQ", ("LBDY",))):
        t = run.datasets[dom]
        assert None not in t[seq] and not any(t.duplicated(["USUBJID", seq]))
        for dy in dys:
            assert 0 not in t[dy]
    rep = run.conformance
    assert rep.ok and rep.complete and rep.errors == 0 and rep.datasets == {"DM": 24, "AE": 50, "EX": 86, "LB": 267}


@pytest.mark.parametrize("subjects,seed", [(24, 2026), (9, 3), (1, 1), (40, 77)])
def test_compiled_python_matches_the_runner(tmp_path, subjects, seed):
    """``compiler.to_python`` of the end-to-end graph, executed, gives every named dataset of ``runner.run``."""
    if (subjects, seed) == (24, 2026):
        raw = fixtures.read_raw_edc_fixtures()
    else:
        fixtures.write_raw_edc_fixtures(tmp_path, n_subjects=subjects, seed=seed)
        raw = fixtures.read_raw_edc_fixtures(tmp_path)
    res = runner.run(E2E, raw)
    env = dict(raw)
    exec(compile(compiler.to_python(E2E), "<e2e>", "exec"), env)
    compared = 0
    for name, nid in NAMED.items():
        want = res.value(nid)
        if want is None:  # a lane that fails on this study fails the same way in the script
            continue
        assert env[name].equals(want), name
        compared += 1
    assert compared >= 9
    assert compiler.to_python(E2E) == res.status["code_python"]


def test_verify_compiled_catches_a_difference(run, raw_edc):
    assert e2e.verify_compiled(run, raw_edc) == []
    changed = e2e.StudyRun(graph=run.graph, result=run.result, datasets=dict(run.datasets))
    t = run.datasets["t_ae"].copy()
    t["TOTAL"] = ["x"] * t.nrows
    changed.datasets["t_ae"] = t
    assert e2e.verify_compiled(changed, raw_edc) == ["t_ae: the compiled script's dataset differs from the runner's"]
    broken = dict(raw_edc)
    del broken["RAW_LB"]
    assert e2e.verify_compiled(run, broken)[0].startswith("the compiled script failed: NameError")


def test_write_study(run, tmp_path):
    m = e2e.write_study(run, tmp_path / "out")
    out = tmp_path / "out"
    expected = {f"sdtm/{d}.csv" for d in e2e.LAYERS["sdtm"]} | {"adam/adsl.csv", "adam/adae.csv"}
    expected |= {f"tlg/{n}.{x}" for n in e2e.LAYERS["tlg"] for x in ("csv", "txt", "html")}
    expected |= {"conformance.json", "conformance.txt", "pipeline.json", "pipeline.py", "pipeline.R", "pipeline.sas"}
    assert set(m["files"]) == expected
    assert json.loads((out / "study.json").read_text())["files"] == m["files"]
    assert Table.from_csv(out / "tlg" / "t_ae.csv").nrows == 19
    assert (out / "tlg" / "t_demog.txt").read_text().startswith("Table 14.1.1 Demographics")
    assert json.loads((out / "pipeline.json").read_text()) == run.graph
    assert json.loads((out / "conformance.json").read_text())["summary"]["errors"] == 0


# ---- tlg.demographics --------------------------------------------------------------------------

def _adsl(rows):
    cols = ["USUBJID", "TRT01A", "SAFFL", "AGE", "SEX", "RACE", "WEIGHTBL"]
    return Table.from_records([dict(zip(cols, r)) for r in rows], cols, dataset="ADSL")


ADSL = _adsl([
    ("S-01", "B: Placebo", "Y", 30, "F", "ASIAN", "70.5"),
    ("S-02", "A: Drug", "Y", 41, "M", "WHITE", "81"),
    ("S-03", "A: Drug", "Y", 52, "F", "WHITE", None),
    ("S-04", "B: Placebo", "Y", 63, "M", None, "66.25"),
    ("S-05", "A: Drug", "Y", 75, "F", "ASIAN", "90.1"),
    ("S-06", "A: Drug", "N", 99, "M", "WHITE", "100"),      # not in the population
    ("S-07", None, "Y", 20, "F", "WHITE", "50"),             # no treatment: not counted
])


def test_demographics_statistics_by_hand():
    out, sink = _collect(tlg.demographics, ADSL, vars=["AGE", "SEX", "RACE", "WEIGHTBL"], labels={"AGE": "Age (years)"})
    assert out.columns == ["ROW", "VARNAME", "GROUP", "STAT", "TRT1", "TRT2", "TOTAL"]
    lab = out.attrs["labels"]
    assert (lab["TRT1"], lab["TRT2"], lab["TOTAL"]) == ("A: Drug (N=3)", "B: Placebo (N=2)", "Total (N=5)")
    assert sink == ["1 subject(s) of the population without TRT01A are not counted"]
    rows = {(r["VARNAME"], r["STAT"]): r for r in out.rows()}
    assert out.row(0) == {"ROW": 1, "VARNAME": "", "GROUP": "Subjects, N", "STAT": "N", "TRT1": "3", "TRT2": "2", "TOTAL": "5"}
    ages = [41, 52, 75]
    m, sd = statistics.mean(ages), statistics.stdev(ages)
    assert rows[("AGE", "Mean (SD)")]["TRT1"] == f"{m:.1f} ({sd:.2f})" == "56.0 (17.35)"
    assert rows[("AGE", "Median")]["TRT1"] == "52.0" and rows[("AGE", "Min, Max")]["TRT1"] == "41, 75"
    assert rows[("AGE", "Q1, Q3")]["TRT1"] == "46.5, 63.5"           # type 7: 41 + .5 * 11, 52 + .5 * 23
    assert rows[("AGE", "Q1, Q3")]["TOTAL"] == "41.0, 63.0"
    assert rows[("AGE", "n")]["GROUP"] == "Age (years)" and rows[("SEX", "F")]["GROUP"] == "SEX"  # label or name
    assert rows[("SEX", "F")]["TRT1"] == "2 (66.7)" and rows[("SEX", "F")]["TRT2"] == "1 (50.0)" and rows[("SEX", "F")]["TOTAL"] == "3 (60.0)"
    assert rows[("RACE", "ASIAN")]["TRT1"] == "1 (33.3)" and rows[("RACE", "Missing")]["TRT2"] == "1"
    assert rows[("RACE", "Missing")]["TRT1"] == "0"
    assert [k[1] for k in rows if k[0] == "RACE"] == ["ASIAN", "WHITE", "Missing"]
    # numeric text is numeric; a subject without a value is not counted in n
    assert rows[("WEIGHTBL", "n")]["TRT1"] == "2" and rows[("WEIGHTBL", "Min, Max")]["TRT2"] == "66.25, 70.5"
    assert rows[("WEIGHTBL", "Mean (SD)")]["TRT2"] == "68.4 (3.01)"  # 68.375 -> 68.4 (half away from zero)
    assert [r["ROW"] for r in out.rows()] == list(range(1, out.nrows + 1))


@pytest.mark.parametrize("values,q", [
    ([1, 2, 3, 4], (1.75, 2.5, 3.25)),
    ([5], (5, 5, 5)),
    ([1, 2], (1.25, 1.5, 1.75)),
    ([3, 1, 2, 10, 7], (2, 3, 7)),
])
def test_type7_quantiles(values, q):
    x = sorted(values)
    assert tuple(tlg.quantile(x, p) for p in (0.25, 0.5, 0.75)) == q
    assert tlg.quantile(x, 0.5) == statistics.median(x)


def test_demographics_edge_cases():
    one = _adsl([("S-1", "A", "Y", 40, "F", "X", None)])
    out = tlg.demographics(one, vars=["AGE", "WEIGHTBL"], total=False, digits=2)
    rows = {(r["VARNAME"], r["STAT"]): r for r in out.rows()}
    assert out.columns == ["ROW", "VARNAME", "GROUP", "STAT", "TRT1"]
    assert rows[("AGE", "Mean (SD)")]["TRT1"] == "40.00 (-)"            # one value: no SD
    assert rows[("WEIGHTBL", "Missing")]["TRT1"] == "1"                  # no value at all: categorical, Missing
    two = _adsl([("S-1", "A", "Y", 40, "F", "X", "60"), ("S-2", "B", "Y", 50, "M", "X", None)])
    rows = {(r["VARNAME"], r["STAT"]): r for r in tlg.demographics(two, vars=["WEIGHTBL"]).rows()}
    assert rows[("WEIGHTBL", "n")]["TRT2"] == "0" and rows[("WEIGHTBL", "Mean (SD)")]["TRT2"] == "-"
    assert rows[("WEIGHTBL", "Median")]["TRT2"] == "-"
    everyone = tlg.demographics(ADSL, pop=None, vars=["SEX"])
    assert everyone.attrs["labels"]["TOTAL"] == "Total (N=6)"           # S-06 counted without the flag
    mixed = _adsl([("S-1", "A", "Y", "40", "F", "X", None), ("S-2", "A", "Y", "forty", "M", "X", None)])
    assert {r["STAT"] for r in tlg.demographics(mixed, vars=["AGE"]).rows()} == {"N", "40", "forty"}  # not all numeric


def test_demographics_errors():
    with pytest.raises(adam.BlockError, match="ADSL has no column HEIGHT"):
        tlg.demographics(ADSL, vars=["AGE", "HEIGHT"])
    with pytest.raises(adam.BlockError, match="choose the variables"):
        tlg.demographics(ADSL, vars=[])
    with pytest.raises(adam.BlockError, match="decimals must be between 0 and 4"):
        tlg.demographics(ADSL, vars=["AGE"], digits=7)
    with pytest.raises(adam.BlockError, match="decimals must be a whole number"):
        tlg.demographics(ADSL, vars=["AGE"], digits="two")
    with pytest.raises(adam.BlockError, match="ADSL has no column TRT01P"):
        tlg.demographics(ADSL, trt="TRT01P", vars=["AGE"])
    dup = Table.from_records(ADSL.rows() + [ADSL.row(0)], ADSL.columns)
    with pytest.raises(adam.BlockError, match="more than one record for S-01"):
        tlg.demographics(dup, vars=["AGE"])
    nobody = ADSL.assign(SAFFL=["N"] * ADSL.nrows)
    with pytest.raises(adam.BlockError, match=r"no subject in the population \(SAFFL = Y\) has a TRT01A"):
        tlg.demographics(nobody, vars=["AGE"])


# ---- tlg.ae_incidence --------------------------------------------------------------------------

ADAE = Table.from_records([
    {"USUBJID": u, "TRTEMFL": f, "AEBODSYS": s, "AEDECOD": p} for u, f, s, p in [
        ("S-02", "Y", "GASTRO", "NAUSEA"),
        ("S-02", "Y", "GASTRO", "NAUSEA"),      # the same subject twice: counted once
        ("S-03", "Y", "GASTRO", "DIARRHOEA"),
        ("S-01", "Y", "NERVOUS", "HEADACHE"),
        ("S-04", "Y", "NERVOUS", "HEADACHE"),
        ("S-05", "Y", "SKIN", "RASH"),
        ("S-05", None, "SKIN", "PRURITUS"),     # not treatment-emergent
        ("S-03", "Y", None, None),              # not coded
        ("S-06", "Y", "SKIN", "RASH"),          # outside the population
    ]
])


def test_ae_incidence_by_hand():
    out, sink = _collect(tlg.ae_incidence, ADAE, ADSL)
    assert sink[-1] == "events of 1 subject(s) outside the population are not counted"
    assert out.columns == ["ROW", "SOC", "PT", "LABEL", "TRT1", "TRT2", "TOTAL"]
    got = [(r["LABEL"], r["TRT1"], r["TRT2"], r["TOTAL"]) for r in out.rows()]
    assert got == [
        ("Subjects, N", "3", "2", "5"),
        ("Subjects with at least one TEAE", "3 (100.0)", "2 (100.0)", "5 (100.0)"),
        ("GASTRO", "2 (66.7)", "0", "2 (40.0)"),     # 2 subjects; tie with NERVOUS broken by name
        ("DIARRHOEA", "1 (33.3)", "0", "1 (20.0)"),  # tie of PTs broken by name
        ("NAUSEA", "1 (33.3)", "0", "1 (20.0)"),
        ("NERVOUS", "0", "2 (100.0)", "2 (40.0)"),
        ("HEADACHE", "0", "2 (100.0)", "2 (40.0)"),
        ("SKIN", "1 (33.3)", "0", "1 (20.0)"),
        ("RASH", "1 (33.3)", "0", "1 (20.0)"),
        ("UNCODED", "1 (33.3)", "0", "1 (20.0)"),
        ("UNCODED", "1 (33.3)", "0", "1 (20.0)"),
    ]
    assert [(r["SOC"], r["PT"]) for r in out.rows()][2:4] == [("GASTRO", ""), ("GASTRO", "DIARRHOEA")]


def test_ae_incidence_options():
    alpha = tlg.ae_incidence(ADAE, ADSL, sort="alpha", total=False)
    assert alpha.columns[-1] == "TRT2"
    assert [r["LABEL"] for r in alpha.rows() if not r["PT"]][2:] == ["GASTRO", "NERVOUS", "SKIN", "UNCODED"]
    every = tlg.ae_incidence(ADAE, ADSL, flag=None)
    labels = [r["LABEL"] for r in every.rows()]
    assert labels[1] == "Subjects with at least one adverse event" and "PRURITUS" in labels
    nopop = tlg.ae_incidence(ADAE, ADSL, pop=None)
    assert nopop.row(0)["TOTAL"] == "6" and nopop.row(1)["TOTAL"] == "6 (100.0)"
    empty = tlg.ae_incidence(ADAE.filter(lambda r: False), ADSL)
    assert [r["LABEL"] for r in empty.rows()] == ["Subjects, N", "Subjects with at least one TEAE"]
    assert empty.row(1)["TOTAL"] == "0"
    with pytest.raises(adam.BlockError, match="order is frequency or alpha"):
        tlg.ae_incidence(ADAE, ADSL, sort="size")
    with pytest.raises(adam.BlockError, match="ADAE has no column AESOC"):
        tlg.ae_incidence(ADAE, ADSL, soc="AESOC")


def test_rendering(run):
    t = run.datasets["t_ae"]
    text = tlg.render_text(t)
    lines = text.splitlines()
    assert lines[0] == tlg.TABLES["T_AE"] and lines[1] == "Population: SAFFL = Y"
    assert any(ln.startswith("  ") and "RASH" in ln for ln in lines)        # preferred terms indented
    assert lines[3].endswith("Total (N=22)")
    html = tlg.render_html(t)
    assert html.startswith('<table class="zeal-tlg"><caption>') and html.count("<tr") == t.nrows + 1
    d = tlg.display(run.datasets["t_demog"])
    assert d["header"][:2] == ["Characteristic", "Statistic"] and d["rows"][1]["cells"][0] == "Age (years)"
    assert d["rows"][2]["cells"][0] == ""  # the characteristic is printed once per group
    odd = ADSL.assign(RACE=["<b>&"] * ADSL.nrows)
    assert "&lt;b&gt;&amp;" in tlg.render_html(tlg.demographics(odd, vars=["RACE"]))


# ---- R and SAS ---------------------------------------------------------------------------------

def _variant_graph():
    """ADSL / ADAE from the bundled SDTM (400 subjects), then the tables with other arguments."""
    g = GraphBuilder("TLG variants", "ZEAL_TEST_TLG", "Table")
    adsl = graph._adsl_stack(g, [45, 65])
    adae = graph._adae_stack(g, adsl)
    g.call("tlg.demographics", adsl, var="t_demog", trt="TRT01P", pop=None, vars=["AGE", "AGEGR1", "COUNTRY", "HEIGHTBL"],
           labels={"AGE": "Age"}, total=False, digits=2)
    t = g.call("tlg.ae_incidence", adae, var="t_ae", adsl=Ref(adsl), trt="TRT01A", pop="SAFFL", flag=None,
               total=True, sort="alpha")
    return g.build(t)


def test_variant_graph_runs():
    res = runner.run(_variant_graph(), fixtures.read_sdtm_fixtures())
    assert {s["state"] for s in res.status["nodes"].values()} == {"ok"}
    assert res.result.row(0)["TOTAL"] == "399"


@needs_r
def test_r_reproduces_the_end_to_end_pipeline():
    report = verify_r(E2E)
    assert report["ok"], report["problems"] or report["log"][-2000:]


@needs_r
def test_r_reproduces_the_tables_on_another_study_and_variants(tmp_path):
    fixtures.write_raw_edc_fixtures(tmp_path / "raw", n_subjects=40, seed=77)
    assert verify_r(E2E, raw_dir=tmp_path / "raw")["ok"]
    report = verify_r(_variant_graph())
    assert report["ok"], report["problems"] or report["log"][-2000:]


def test_sas_programs_are_lint_clean_and_call_the_table_macros():
    for g in (E2E, _variant_graph()):
        code = to_sas(g)
        assert lint_sas(code) == []
        assert "%macro tlg_demographics(" in code and "%macro tlg_ae_incidence(" in code
        assert "%tlg_ae_incidence(data=adae, adsl=adsl, args=" in code
    r = to_r(E2E)
    assert "tlg_ae_incidence <- function(" in r and "t_ae <- tlg_ae_incidence(\n  adae,\n  adsl = adsl," in r


# ---- CLI ---------------------------------------------------------------------------------------

def test_cli_e2e(tmp_path, capsys):
    assert cli.main(["e2e", "--output", str(tmp_path / "a")]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok" and out["compiled_python_matches_runner"] is True and out["failed"] == {}
    assert out["datasets"]["tlg"] == {"t_demog": 33, "t_ae": 19} and out["conformance"]["errors"] == 0
    assert (tmp_path / "a" / "tlg" / "t_ae.txt").is_file() and (tmp_path / "a" / "pipeline.sas").is_file()
    assert cli.main(["e2e", "--output", str(tmp_path / "b"), "--fail-on", "warning", "--no-verify"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "failed" and out["compiled_python_matches_runner"] is None
    assert cli.main(["e2e", "--generate", "--subjects", "9", "--seed", "3", "--output", str(tmp_path / "c"), "--show-tables"]) == 0
    captured = capsys.readouterr()
    assert json.loads(captured.out)["datasets"]["adam"]["adsl"] <= 9 and "Table 14.3.1" in captured.err
    assert len(list((tmp_path / "c" / "raw_edc").glob("raw_*.csv"))) == 21


def test_cli_run_compile_templates(tmp_path, capsys):
    assert cli.main(["run", "raw_tlg", "--output", str(tmp_path / "t.csv")]) == 0
    assert json.loads(capsys.readouterr().out)["rows"] == 19
    assert Table.from_csv(tmp_path / "t.csv").columns[:4] == ["ROW", "SOC", "PT", "LABEL"]
    for lang, marker in (("python", "t_ae = tlg.ae_incidence("), ("r", "tlg_ae_incidence <- function"), ("sas", "%macro tlg_ae_incidence")):
        assert cli.main(["compile", "e2e", "--lang", lang, "--output", str(tmp_path / f"p.{lang}")]) == 0
        assert marker in (tmp_path / f"p.{lang}").read_text()
    assert cli.main(["templates"]) == 0
    assert "ZEAL_RAW_TLG" in capsys.readouterr().out


# ---- negative: a broken input ------------------------------------------------------------------

def _broken(tmp_path):
    raw = tmp_path / "raw"
    fixtures.write_raw_edc_fixtures(raw)
    p = raw / "raw_lb.csv"
    rows = list(csv.reader(p.open()))
    rows[1][rows[0].index("VISIT_NUM")] = "second"
    csv.writer(p.open("w", newline="")).writerows(rows)
    return raw


def test_broken_lab_extract_fails_its_lane_only(tmp_path):
    run = e2e.run_study(raw_dir=_broken(tmp_path))
    failed = run.failed_nodes
    assert failed and all(v.startswith(("sdtm.lb_from_raw", "sdtm.derive_dy", "sdtm.derive_seq", "sdtm.validate_lb")) for v in failed.values())
    assert "invalid VISIT_NUM" in failed[NAMED["lb"] if NAMED["lb"] in failed else next(iter(failed))] or any(
        "invalid VISIT_NUM" in v for v in failed.values())
    assert {"t_demog", "t_ae", "adsl", "adae"} <= set(run.datasets)    # the other lanes and the tables still ran
    assert not run.ok and not run.conformance.complete
    assert run.conformance.input_problems == ["not produced by the pipeline, so not checked: LB"]


def test_cli_e2e_fails_on_a_broken_input(tmp_path, capsys):
    assert cli.main(["e2e", "--raw-edc", str(_broken(tmp_path)), "--output", str(tmp_path / "o")]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "failed" and out["failed"] and (tmp_path / "o" / "tlg" / "t_ae.csv").is_file()
    assert cli.main(["e2e", "--raw-edc", str(tmp_path / "missing"), "--output", str(tmp_path / "p")]) == 2
    assert capsys.readouterr().err.startswith("error: Raw EDC folder not found")


def test_numbers_are_finite():
    assert all(math.isfinite(v) for v in (tlg.quantile([1.0, 2.0], 0.3), 0.0))
