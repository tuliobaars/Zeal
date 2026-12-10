# SPDX-License-Identifier: MIT
"""Code generation: the same pipeline as a Python script, a base-R program and a SAS program.

R programs are executed (Rscript, or webR under Node when ``ZEAL_WEBR_DIR`` / ``node_modules/webr``
is available) and their datasets compared cell by cell with Python. SAS cannot run here: its programs
are checked statically (every block implemented, lint clean, structure) and through the same
comparison of outputs produced elsewhere.
"""
from __future__ import annotations

import csv
import json
import re
import shutil

import pytest

from zeal_sdtm import blocks, cli, compiler, fixtures, graph, runner, sdtm, server
from zeal_sdtm.codegen import LANGUAGES, to_code, to_python_script, to_r, to_sas
from zeal_sdtm.codegen.common import closure, library
from zeal_sdtm.codegen.rcode import r_lit, r_vec
from zeal_sdtm.codegen.rrun import r_engine, run_r
from zeal_sdtm.codegen.saslint import lint_sas
from zeal_sdtm.codegen.verify import compare_table, prepare_inputs, python_outputs, verify_outputs, verify_r
from zeal_sdtm.sdtm_domains import DOMAINS

BLOCKS = blocks.all_blocks()
TEMPLATES = {t["id"]: t for t in graph.templates_catalog()}
needs_r = pytest.mark.skipif(r_engine() is None, reason="no R engine: install R, or Node.js with `npm install webr`")


def _engine_domain(fn: str) -> str | None:
    m = re.fullmatch(r"sdtm\.(?:validate_)?([a-z]+)(?:_from_raw)?", fn)
    return m.group(1).upper() if m and m.group(1).upper() in DOMAINS else None


# ---- completeness --------------------------------------------------------------------------

@pytest.mark.parametrize("fn", sorted(BLOCKS))
def test_every_block_has_r_and_sas_implementations(fn):
    name = fn.replace(".", "_")
    if _engine_domain(fn):
        assert "zl_domain_engine" in library("zeal_lib.R", "#' @zeal")
        return
    assert name in library("zeal_lib.R", "#' @zeal"), f"no R section for {fn}"
    assert name in library("zeal_lib.sas", "/* @zeal"), f"no SAS section for {fn}"


def test_library_sections_and_dependencies_resolve():
    for lib, marker in (("zeal_lib.R", "#' @zeal"), ("zeal_lib.sas", "/* @zeal")):
        sections = library(lib, marker)
        for s in sections.values():
            assert s.text.strip(), s.name
            for d in s.needs:
                assert d in sections, f"{lib}: {s.name} needs unknown {d}"
        order = closure(sections, list(sections))
        assert set(order) == set(sections)


def test_r_literals():
    assert r_lit(None) == "NULL" and r_lit(True) == "TRUE" and r_lit(45) == "45" and r_lit(1.5) == "1.5"
    assert r_lit("a\"b") == '"a\\"b"'
    assert r_lit(["A", None]) == 'c("A", NA)' and r_lit([]) == "character(0)"
    assert r_lit({"k": 1, "v": "x"}) == 'list("k" = 1, "v" = "x")'
    assert r_vec({"USA": "North America"}) == 'c("USA" = "North America")'
    assert r_lit([{"a": 1}]) == 'list(list("a" = 1))'


def test_to_code_dispatch_and_runner_status():
    g = graph.sdtm_study_graph()
    assert to_code(g, "python") == compiler.to_python(g)
    assert to_code(g, "R") == to_r(g) and to_code(g, "sas") == to_sas(g)
    assert LANGUAGES == ("python", "r", "sas")
    with pytest.raises(ValueError, match="unknown language"):
        to_code(g, "julia")
    res = runner.run(g, fixtures.read_raw_edc_fixtures(), code=("r", "sas"))
    assert res.status["code_r"] == to_r(g) and res.status["code_sas"] == to_sas(g)
    assert "code_r" not in runner.run(g, fixtures.read_raw_edc_fixtures()).status
    state = server.RuntimeState()
    payload = state.run_payload({"graph": g, "rev": 3, "code": ["sas"]})
    assert payload["code_sas"].startswith("/* Zeal SDTM") and "code_r" not in payload


# ---- R -------------------------------------------------------------------------------------

@pytest.mark.parametrize("tid", sorted(TEMPLATES))
def test_r_program_is_standalone_base_r(tid):
    code = to_r(TEMPLATES[tid]["graph"])
    code_lines = "\n".join(ln for ln in code.splitlines() if not ln.lstrip().startswith("#"))
    assert not re.search(r"\b(library|require|requireNamespace)\s*\(|\b[A-Za-z][\w.]*::\w", code_lines), "base R only"
    assert "zl_read_csv(" in code and "zl_write_csv(" in code
    pl = compiler.plan(TEMPLATES[tid]["graph"])
    calls = [s for s in pl.steps if s.kind == "call"]
    body = code.split("# ---- pipeline ----", 1)[1]
    assert len(re.findall(r"^\w+ <- (?:sdtm|adam|tlg)_\w+\(", body, re.M)) == len(calls)
    for name, var in pl.named.items():
        assert f'zl_write_csv({var}, file.path(zl_out_dir, "{name}.csv"))' in code


@needs_r
@pytest.mark.parametrize("make", [
    graph.sdtm_all_graph,                                   # every SDTM mapping and validation block
    graph.raw_study_graph,                                  # raw EDC -> SDTM -> ADSL -> ADAE
    lambda: graph.study_graph(age_cutoffs=[45, 65], death_days=60, window=0, population="ITTFL"),  # bundled SDTM, edited arguments
    graph.adae_graph,                                       # ADSL read from CSV
], ids=["sdtm_all", "raw_study", "study_variants", "adae_from_csv_adsl"])
def test_r_program_reproduces_python_cell_by_cell(make):
    report = verify_r(make())
    assert report["ok"], report["problems"] or report["log"][-2000:]


HELPER_DATES = ["2025-03-05", "2025-03", "2025", "05MAR2025", "UNMAR2025", "UN-UNK-2015", "5-Mar-2025 14:05",
                "2025-03-05 09:30", "2025-02-30", "2024-02-29", "2025-13-01", "2025-01-01T24:00", "03/05/2025",
                "2025-03-05T08:00", "2025-03-05T10:00:30", " 2025-03-04 ", "", None]
HELPER_NUMBERS = [2.675, 0.125, -2.5, 1.005, 58.35, 68.25, 0.45, 1234.5, -0.05, 88.42 * 0.66, 0.1 + 0.2, 37.0, 150.4 * 0.45359237]


@needs_r
def test_r_helpers_match_python_on_edge_cases(tmp_path):
    """The shared helpers of every R program, on values the sample data rarely hits: exact halves, float
    representation traps, partial / invalid / DDMONYYYY dates, same-day times, missing values in sorts."""
    from zeal_sdtm.adam import round_half_away
    from zeal_sdtm.codegen.rcode import r_lit

    lib = library("zeal_lib.R", "#' @zeal")
    code = "\n\n".join(lib[n].text for n in closure(lib, ["zl_core", "zl_dates"]))
    dates = r_lit(HELPER_DATES)
    nums = r_lit(HELPER_NUMBERS)
    code += f"""
d <- {dates}
ref <- rep("2025-03-05T09:00", length(d))
out <- data.frame(iso = zl_iso(d), ok = zl_iso_ok(d), day = zl_study_day(zl_iso(d), ref), before = zl_on_or_before(zl_iso(d), ref))
write.csv(out, file.path(Sys.getenv("ZEAL_OUT_DIR"), "dates.csv"), row.names = FALSE, na = "")
x <- {nums}
r <- data.frame(r0 = zl_round(x, 0), r1 = zl_round(x, 1), r2 = zl_round(x, 2), f1 = zl_fmt_num(zl_round(x, 1)))
write.csv(r, file.path(Sys.getenv("ZEAL_OUT_DIR"), "numbers.csv"), row.names = FALSE, na = "")
o <- zl_order(list(c("b", NA, "a", "B", "a", NA), c(2, 1, NA, 1, 1, 3)))
writeLines(as.character(o), file.path(Sys.getenv("ZEAL_OUT_DIR"), "order.txt"))
"""
    ok, log = run_r(code, {"ZEAL_OUT_DIR": str(tmp_path)})
    assert ok, log
    got = list(csv.DictReader((tmp_path / "dates.csv").open()))
    for raw, row in zip(HELPER_DATES, got):
        iso = sdtm.to_iso8601(raw)
        assert row["iso"] == (iso or ""), raw
        assert row["ok"] == ("TRUE" if sdtm.iso8601_ok(raw) else "FALSE"), raw
        day = sdtm.sdtm_study_day(iso, "2025-03-05T09:00")
        assert row["day"] == ("" if day is None else str(day)), raw
        before = sdtm.dtc_on_or_before(iso, "2025-03-05T09:00")
        assert row["before"] == ("" if before is None else str(before).upper()), raw
    got = list(csv.DictReader((tmp_path / "numbers.csv").open()))
    for x, row in zip(HELPER_NUMBERS, got):
        for d in (0, 1, 2):
            assert float(row[f"r{d}"]) == round_half_away(x, d), (x, d)
        assert row["f1"] == sdtm._fmt_number(round_half_away(x, 1)), x
    keys = list(zip(["b", None, "a", "B", "a", None], [2, 1, None, 1, 1, 3]))
    expected = sorted(range(6), key=lambda i: sdtm._seq_key(*keys[i]))
    assert [int(v) - 1 for v in (tmp_path / "order.txt").read_text().split()] == expected


@needs_r
def test_r_program_on_another_study_and_failing_checks(tmp_path):
    raw = tmp_path / "raw"
    fixtures.write_raw_edc_fixtures(raw, n_subjects=7, seed=321)
    assert verify_r(graph.raw_study_graph(), raw_dir=raw)["ok"]
    # a broken input stops the R program with the same check as Python
    rows = list(csv.reader((raw / "raw_dm.csv").open()))
    rows[1][rows[0].index("AGE_YRS")] = "forty"
    csv.writer((raw / "raw_dm.csv").open("w", newline="")).writerows(rows)
    ok, log = run_r(to_r(graph.sdtm_dm_graph()), {"ZEAL_RAW_DIR": str(raw), "ZEAL_OUT_DIR": str(tmp_path / "out")})
    assert not ok and "invalid AGE_YRS" in log


# ---- SAS -----------------------------------------------------------------------------------

SAS_GRAPHS = {tid: t["graph"] for tid, t in TEMPLATES.items()}
SAS_GRAPHS.update({f"sdtm_{d.lower()}": graph.sdtm_domain_graph(d) for d in DOMAINS})
SAS_GRAPHS["adae_from_csv_adsl"] = graph.adae_graph()


@pytest.mark.parametrize("name", sorted(SAS_GRAPHS))
def test_sas_program_is_lint_clean_and_complete(name):
    g = SAS_GRAPHS[name]
    code = to_sas(g)
    assert lint_sas(code) == []
    pl = compiler.plan(g)
    calls = [s for s in pl.steps if s.kind == "call"]
    body = code.split("/* ---- pipeline ---- */", 1)[1]
    invoked = re.findall(r"^%((?:sdtm|adam|tlg)_\w+)\(", body, re.M)
    assert invoked == [s.fn.replace(".", "_") for s in calls]
    for m in set(invoked):
        assert re.search(rf"%macro {m}\(", code), f"{m} is not defined in the program"
    for name_, var in pl.named.items():
        assert f"%zl_write_csv(data={var}, file=&zl_out_dir/{name_}.csv);" in code
    for ds in pl.datasets:
        assert f"out={ds});" in code
    assert "%abort" not in body and not re.search(r"^\s*libname\s", code, re.I | re.M)


def test_sas_program_carries_the_rules_of_the_specification():
    code = to_sas(graph.raw_study_graph())
    # arguments as data: region mapping, SMQ terms, age cut-offs
    assert "arg = 'mapping'; key = 'USA'; value = 'North America'; output;" in code
    assert "arg = 'terms'; key = ''; value = 'PRURITUS'; output;" in code
    assert "arg = 'name'; key = ''; value = 'Severe cutaneous adverse reactions (SMQ)'; output;" in code
    # controlled terminology and variable order from specs/sdtm.json and the block constants
    assert "SEX not in ('F', 'M', 'U')" in code
    assert "%let zl_vars_ae = " + " ".join(sdtm.AE_VARIABLES) + ";" in code
    vs = DOMAINS["VS"]
    assert f"%zl_keep(data=_zl_m, out=&out, vars={' '.join(vs.variables)});" in code
    assert "when ('TEMP|F') do; _zunit = 'C'; _zfac = 0.5555555555555556; _zdec = 1; _zoff = -32.0; end;" in code
    assert "when ('BMRKR2') do; QLABEL = 'Categorical Level Biomarker 2'; QORIG = 'eDT'; QVAL = upcase(QVAL); end;" in code
    # ADaM finalize checks generated from specs/adsl.json
    assert "%zl_if(data=_zl_f, where=%str(not missing(ITTFL) and ITTFL not in ('Y', 'N')), text=ITTFL has values outside its codelist);" in code


def test_sas_lint_catches_structural_mistakes():
    code = to_sas(graph.sdtm_study_graph())
    broken = {
        "do without end": code.replace("when ('M', 'MALE') SEX = 'M';", "when ('M', 'MALE') do; SEX = 'M';", 1),
        "unterminated string": code.replace("DOMAIN = 'DM';", "DOMAIN = 'DM;", 1),
        "undefined macro": code.replace("%zl_keep(data=_zl_dm", "%zl_keepx(data=_zl_dm", 1),
        "parenthesis": code.replace("USUBJID = catx('-', STUDYID, SITEID, SUBJID);", "USUBJID = catx('-', STUDYID, SITEID, SUBJID;", 1),
        "undefined function": code.replace("AGE = zl_num(AGE_YRS);", "AGE = zl_numx(AGE_YRS);", 1),
        "undefined macro variable": code.replace("&zl_vars_dm", "&zl_vars_dmx", 1),
        "text without length": code.replace("    DOMAIN = 'DM';", "    _zflag = '';\n    DOMAIN = 'DM';", 1),
    }
    for what, bad in broken.items():
        assert bad != code, what
        assert lint_sas(bad), what


def test_sas_outputs_are_verified_like_r(tmp_path):
    """SAS runs elsewhere; its CSV outputs are compared with Python the same way (here: outputs of the
    standalone Python script stand in for them, then one cell is changed)."""
    g = graph.raw_study_graph()
    datasets, dirs = prepare_inputs(g, tmp_path / "work")
    out = tmp_path / "sas_out"
    for name, table in python_outputs(g, datasets).items():
        table.to_csv(out / f"{name}.csv")
    assert verify_outputs(g, out)["ok"]
    rows = list(csv.reader((out / "adsl.csv").open()))
    rows[3][rows[0].index("SAFFL")] = "N" if rows[3][rows[0].index("SAFFL")] == "Y" else "Y"
    csv.writer((out / "adsl.csv").open("w", newline="")).writerows(rows)
    report = verify_outputs(g, out)
    assert not report["ok"] and report["problems"] == [
        f"adsl.SAFFL: 1 cell(s) differ, e.g. row 3: expected {datasets and python_outputs(g, datasets)['adsl']['SAFFL'][2]!r}, got '{rows[3][rows[0].index('SAFFL')]}'"
    ]


def test_compare_table_reports_columns_rows_and_values(tmp_path):
    t = graph.sdtm_study_graph()
    exp = python_outputs(t, fixtures.read_raw_edc_fixtures())["dm"]
    exp.to_csv(tmp_path / "dm.csv")
    assert compare_table(exp, tmp_path / "dm.csv") == []
    assert compare_table(exp, tmp_path / "none.csv") == ["none: no output file none.csv"]
    exp.drop(["AGE"]).to_csv(tmp_path / "short.csv")
    assert compare_table(exp, tmp_path / "short.csv")[0] == "short: columns differ; missing AGE"
    exp.filter_indices(range(3)).to_csv(tmp_path / "few.csv")
    assert compare_table(exp, tmp_path / "few.csv") == [f"few: 3 rows, expected {exp.nrows}"]


# ---- Python script, CLI --------------------------------------------------------------------

def test_python_script_runs_from_folders(tmp_path, monkeypatch):
    g = graph.raw_study_graph()
    datasets, dirs = prepare_inputs(g, tmp_path / "work")
    monkeypatch.setenv("ZEAL_RAW_DIR", dirs["raw"])
    monkeypatch.setenv("ZEAL_OUT_DIR", str(tmp_path / "out"))
    exec(compile(to_python_script(g), "pipeline.py", "exec"), {"__name__": "__main__"})
    assert verify_outputs(g, tmp_path / "out")["ok"]


def test_cli_compile_verify_templates_and_init(tmp_path, capsys, monkeypatch):
    assert cli.main(["compile", "ZEAL_RAW_STUDY", "--lang", "sas", "--output", str(tmp_path / "p.sas")]) == 0
    assert (tmp_path / "p.sas").read_text().startswith("/* Zeal SDTM: Raw EDC to SDTM to ADSL and ADAE")
    assert cli.main(["compile", "sdtm_cm", "--lang", "r", "--output", str(tmp_path / "p.R")]) == 0
    assert "sdtm_cm_from_raw <- function(data, dm) zl_map_domain(ZL_DOMAIN_SPECS$CM, data, dm)" in (tmp_path / "p.R").read_text()

    assert cli.main(["templates", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert [r["id"] for r in rows] == list(TEMPLATES)

    assert cli.main(["verify", "ZEAL_SDTM_STUDY", "--lang", "sas"]) == 2
    capsys.readouterr()

    assert cli.main(["init", str(tmp_path / "study"), "--template", "ZEAL_RAW_ADSL", "--subjects", "6", "--seed", "4"]) == 0
    info = json.loads(capsys.readouterr().out)
    study = tmp_path / "study"
    assert info["template"] == "ZEAL_RAW_ADSL" and {"RAW_RAND", "RAW_BIOMARKER"} <= set(info["inputs"])
    for f in ("README.md", "pipeline.json", "pipeline.py", "pipeline.R", "pipeline.sas", "raw_edc/raw_rand.csv"):
        assert (study / f).is_file(), f
    assert lint_sas((study / "pipeline.sas").read_text()) == []
    assert json.loads((study / "pipeline.json").read_text()) == TEMPLATES["ZEAL_RAW_ADSL"]["graph"]
    with pytest.raises(ValueError, match="is not empty"):
        cli.init_project(study, "ZEAL_RAW_ADSL")
    with pytest.raises(ValueError, match="unknown template"):
        cli.init_project(tmp_path / "other", "NOPE")

    # run the scaffolded Python script, then verify its outputs from inside the study folder
    monkeypatch.chdir(study)
    monkeypatch.setenv("ZEAL_OUT_DIR", "out_py")
    exec(compile((study / "pipeline.py").read_text(), "pipeline.py", "exec"), {"__name__": "__main__"})
    assert cli.main(["verify", "pipeline.json", "--lang", "sas", "--outputs", "out_py"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert cli.main(["run", "pipeline.json"]) == 0


def test_adam_template_init_brings_its_sdtm_inputs(tmp_path, capsys):
    assert cli.main(["init", str(tmp_path / "adsl"), "--template", "ZEAL_ADSL"]) == 0
    files = {p.name for p in (tmp_path / "adsl" / "sdtm").glob("*.csv")}
    assert files == {"dm.csv", "suppdm.csv", "ex.csv", "ds.csv", "ae.csv", "vs.csv"}
    assert not (tmp_path / "adsl" / "raw_edc").exists()


@needs_r
def test_cli_verify_r(capsys):
    assert cli.main(["verify", "ZEAL_SDTM_STUDY", "--lang", "r"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_webr_runner_script_ships_with_the_package():
    from zeal_sdtm.codegen import rrun

    script = (rrun.HERE / "webr_run.mjs").read_text()
    assert "NODEFS" in script and "tryCatch" in script
    assert shutil.which("node") is None or "process.exit" in script
