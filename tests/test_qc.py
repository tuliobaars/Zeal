# SPDX-License-Identifier: MIT
"""QC: the independent program agrees with production on every value, and
the compare catches what it must."""
import pandas as pd
import pytest

from zeal import qc
from zeal.paths import FIXTURES


@pytest.fixture(scope="module")
def qc_rows():
    return qc.qc_adsl(FIXTURES)


def names(spec):
    return [v["name"] for v in spec["variables"]]


def test_production_equals_qc(adsl, spec, qc_rows):
    r = qc.compare(qc.normalize_prod(adsl, spec), qc_rows, names(spec))
    assert r["verdict"] == "PASS", qc.compare_report(r)
    assert r["values_compared"] == 400 * 54


def test_qc_does_not_use_the_production_code():
    import ast
    import inspect
    tree = ast.parse(inspect.getsource(qc))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                for a in n.names} | {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert not imported & {"zeal", "adam", "graph", "numpy"}, imported
    src = inspect.getsource(qc.qc_adsl)
    assert "pandas" not in src and "pd." not in src


MUTATIONS = {
    "one BMI off by 0.05": (lambda d: d.assign(BMIBL=d["BMIBL"].where(d.index != 5, d["BMIBL"] + 0.05)), {"BMIBL": 1}),
    "a time one second late": (lambda d: d.assign(TRTSDTM=d["TRTSDTM"].where(d.index != 7, d["TRTSDTM"] + pd.Timedelta(seconds=1))), {"TRTSDTM": 1}),
    "the imputation flag lost": (lambda d: d.assign(DTHDTF=None), {"DTHDTF": 1}),
    "age cut-off as > 45": (lambda d: d.assign(AGEGR1=d["AGE"].map(lambda a: "<45" if a <= 45 else ">=45")), {"AGEGR1": None}),
    "SAFFL as booleans": (lambda d: d.assign(SAFFL=d["SAFFL"] == "Y"), {"SAFFL": 400}),
    "study day with a day 0": (lambda d: d.assign(EOSDY=d["EOSDY"] - 1), {"EOSDY": None}),
}


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_compare_catches(adsl, spec, qc_rows, name):
    mutate, expect = MUTATIONS[name]
    r = qc.compare(qc.normalize_prod(mutate(adsl.copy()), spec), qc_rows, names(spec))
    assert r["verdict"] == "FAIL"
    bad = {v: x.get("n_diff") for v, x in r["by_variable"].items() if x["status"] != "equal"}
    assert set(bad) == set(expect)
    for v, n in expect.items():
        if n is not None:
            assert bad[v] == n


def test_compare_catches_missing_subjects_and_variables(adsl, spec, qc_rows):
    r = qc.compare(qc.normalize_prod(adsl.iloc[1:], spec), qc_rows, names(spec))
    assert r["verdict"] == "FAIL" and r["subjects"]["only_qc"] == ["ZEAL-001-101-0001"]
    r = qc.compare(qc.normalize_prod(adsl.drop(columns=["BMIBL"]), spec), qc_rows, names(spec))
    assert r["by_variable"]["BMIBL"]["status"] == "missing in production"


def test_compare_tolerates_float_noise(adsl, spec, qc_rows):
    r = qc.compare(qc.normalize_prod(adsl.assign(BMRKR1=adsl["BMRKR1"] + 1e-12), spec), qc_rows, names(spec))
    assert r["verdict"] == "PASS"
