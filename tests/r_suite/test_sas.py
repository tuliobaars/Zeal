# SPDX-License-Identifier: MIT
"""test-sas.R: the canvas as SAS code (zeal.codegen.sas): a translation, not a compiler."""
import re

import pytest

from zeal.codegen import sas
from zeal.codegen.deck import template_graph
from zeal.r.graph import graph_from_code
from zeal.r.parse import parse_one
from zeal.tlg import library

CATALOG = {t["id"]: t for t in library.templates()}


def sas_of(code, status=None):
    return sas.sas_code(graph_from_code(code), status=status)


def lines(x):
    return x.split("\n")


def tpl(tid):
    return template_graph(CATALOG[tid])


def test_r_expressions_become_sas_expressions():
    """R: test-sas.R › R expressions become SAS expressions"""
    e = lambda x: sas.expr(parse_one(x))  # noqa: E731
    assert e('AESER == "Y" & AGE >= 65') == 'AESER = "Y" and AGE >= 65'
    assert e('SEX != "F" | is.na(AGE)') == 'SEX ne "F" or missing(AGE)'
    assert e("!is.na(AENDY)") == "not missing(AENDY)"
    assert e('ARM %in% c("A: Drug X", "B: Placebo")') == 'ARM in ("A: Drug X" "B: Placebo")'
    assert e('!(ARM %in% c("A", "B"))') == 'not ((ARM in ("A" "B")))'
    assert e('!AEDECOD %in% c("X")') == 'AEDECOD not in ("X")'
    assert e('ifelse(AESER == "Y", "Yes", "No")') == 'ifc(AESER = "Y", "Yes", "No")'
    assert e("ifelse(AGE > 65, 1, 0)") == "ifn(AGE > 65, 1, 0)"
    assert e('paste(SITEID, SUBJID, sep = "/")') == 'catx("/", SITEID, SUBJID)'
    assert e("paste0(A, B)") == "cats(A, B)"
    assert e("substr(x, 1, 3)") == "substr(x, 1, 3)"
    assert e("round(AVAL, 1)") == "round(AVAL, 0.1)"
    assert e("as.Date(TRTSDTM)") == "datepart(TRTSDTM)"
    assert e("`Age group`") == '"Age group"n'
    assert sas.expr(parse_one("mean(AVAL)"), agg=True) == "mean(AVAL)"
    assert sas.expr(parse_one("n()"), agg=True) == "count(*)"
    assert sas.expr(parse_one("n_distinct(USUBJID)"), agg=True) == "count(distinct USUBJID)"
    # no translation: None (the step becomes a TODO)
    assert e("mean(AVAL)") is None
    assert e("some_function(x)") is None


def test_new_columns_conditions_case_when_and_cut():
    """R: test-sas.R › new columns: conditions, case_when and cut"""
    assert sas.assign("SER", parse_one('AESER == "Y"')) == ['  SER = (AESER = "Y");']
    assert sas.assign("GRP", parse_one('case_when(AGE < 18 ~ "child", AGE < 65 ~ "adult", TRUE ~ "senior")')) == [
        "  select;", '    when (AGE < 18) GRP = "child";', '    when (AGE < 65) GRP = "adult";', '    otherwise GRP = "senior";', "  end;"]
    ct = sas.assign("AGEGR", parse_one('cut(AGE, breaks = c(0, 18, 65, Inf), right = FALSE, labels = c("<18", "18-64", ">=65"))'))
    assert ct[1] == '    when (not missing(AGE) and 0 <= AGE and AGE < 18) AGEGR = "<18";'
    assert ct[3] == '    when (not missing(AGE) and 65 <= AGE) AGEGR = ">=65";'


def test_data_steps_filter_mutate_select_order_count_joins():
    """R: test-sas.R › data steps: filter, mutate, select, order, count, joins"""
    s = sas_of('''
adsl <- ADSL %>% filter(SAFFL == "Y", AGE >= 65 | SEX == "F") %>% mutate(OLD = AGE >= 65) %>% select(USUBJID, ARM, OLD)
adae <- ADAE %>% filter(AESER == "Y") %>% select(-AETERM) %>% arrange(USUBJID, desc(ASTDY))
n_arm <- adsl %>% count(ARM, name = "N")
anl <- adae %>% left_join(adsl, by = "USUBJID") %>% left_join(count(adsl, ARM, name = "N_ARM"), by = "ARM")
''')
    l = lines(s)
    assert 'libname adam "path/to/adam";  /* TODO: the folder of the ADaM datasets */' in l
    assert "  set adam.adsl;" in l
    assert '  if SAFFL = "Y" and (AGE >= 65 or SEX = "F");' in l
    assert "  OLD = (AGE >= 65);" in l
    assert "data work.adsl(keep=USUBJID ARM OLD);" in l
    assert "data work.adae(drop=AETERM);" in l
    assert "  by USUBJID descending ASTDY;" in l
    assert "  select ARM, count(*) as N" in l
    assert "  from work.adae as a left join work.adsl as b on a.USUBJID = b.USUBJID;" in l
    # count() written inside the join: a table of its own
    assert any(re.match(r"^  create table work\._count[0-9]+ as$", x) for x in l)
    assert "  select ARM, count(*) as N_ARM" in l


def test_tables_columns_the_total_column_row_groups_and_their_counts():
    """R: test-sas.R › tables: columns, the total column, row groups and their counts"""
    l = lines(sas.sas_code(tpl("AET02")))
    assert '  ACTARM = "All Patients";' in l
    assert "  from work._result_n_src group by ACTARM;" in l
    assert "  group by a.AEBODSYS, a.AEDECOD, a.ACTARM, b.N;" in l
    assert ("  select a.ACTARM, count(distinct a.USUBJID) as patients, calculated patients / b.N * 100 as pct_patients "
            "format=5.1, count(*) as records") in l
    assert any(x.startswith("proc transpose") for x in l)
    assert not any(re.search(r"a\.,|select ,|by ,|, ,", x) for x in l)  # never an empty column list
    # DMT01: numbers with PROC MEANS, categories with counts
    g = tpl("DMT01")
    bt = next(n for n in g["nodes"] if n.get("fn") == "build_table")
    df_id = next(a["ref"] for a in bt["args"] if a.get("name") == "df")
    status = {df_id: {"schema": [{"n": "AGE", "t": "num"}, {"n": "SEX", "t": "fct"}]}}
    d = lines(sas.sas_code(g, status=status))
    assert any(x.startswith("proc means data=work._result_rows") for x in d)
    assert "  var AGE;" in d
    assert "/* SEX: counts and percentages */" in d
    # without the run's column types: counts for every variable
    assert not any(x.startswith("proc means") for x in lines(sas.sas_code(g)))
    assert not any(re.search(r"a\.,|select ,|by ,", x) for x in d)
    # LBT01: statistics of two variables side by side
    b = lines(sas.sas_code(tpl("LBT01")))
    assert "  class PARAM AVISIT ACTARM;" in b
    assert "  var AVAL CHG;" in b


def test_listings_plots_and_survival_curves():
    """R: test-sas.R › listings, plots and survival curves"""
    l = lines(sas.sas_code(tpl("AEL02")))
    assert any(x.startswith("proc report data=work.out") for x in l)
    assert "  define ACTARM / order;" in l
    k = lines(sas.sas_code(tpl("KMG01")))
    assert "proc lifetest data=work.anl plots=survival(atrisk);" in k
    assert "  strata ARM;" in k
    b = lines(sas.sas_code(tpl("BRG01")))
    assert "proc sgplot data=work.anl;" in b
    assert any(x.startswith("  hbar AEBODSYS / response=pct group=ACTARM") for x in b)
    assert any("SAS names ignore case, so n and N" in x for x in b)  # n and N are one name in SAS: said so


def test_what_has_no_sas_equivalent_is_a_todo_with_its_r_code_never_dropped():
    """R: test-sas.R › what has no SAS equivalent is a TODO with its R code, never dropped"""
    s = sas_of('x <- ADSL %>% filter(SAFFL == "Y") %>% my_step(AGE) %>% mutate(B = strange(AGE))')
    assert "/* TODO: my_step() has no SAS translation" in s
    assert "R: my_step(AGE)" in s
    assert "/* TODO: a new column without SAS translation" in s
    code = sas_of("set.seed(1)\nx <- ADSL %>% head(5)")
    assert "R: set.seed(1)" in code
    assert "set adam.adsl(obs=5);" in code


@pytest.mark.parametrize("tid", list(CATALOG))
def test_every_template_translates_without_failing(tid):
    """R: test-sas.R › every template translates without failing"""
    s = sas.sas_code(tpl(tid))
    assert isinstance(s, str) and "could not be translated" not in s
