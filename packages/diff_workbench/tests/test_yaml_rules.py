# SPDX-License-Identifier: MIT
"""Tests for the pure-stdlib YAML rules engine (diff_workbench.rules)."""
from __future__ import annotations

import ast
import json
import math
import random
import re
from pathlib import Path

import pytest

from diff_workbench.cli import main
from diff_workbench.fixtures import generate_adlb_diff_scenario, generate_diff_scenario
from diff_workbench.ingest import write_dataset_csv
from diff_workbench.models import ContractReport, DatasetTable
from diff_workbench.parity import run_bundle_parity, run_parity_check
from diff_workbench.report import render_markdown
from diff_workbench.rules import (
    RulesError,
    YamlError,
    compile_expression,
    evaluate_rules,
    format_rules_report,
    load_rule_pack,
    load_rule_packs,
    merge_rules_into_contract,
    parse_yaml,
)

REPO = Path(__file__).resolve().parent.parent
RULES_DIR = REPO / "fixtures" / "rules"


def ev(expr: str, **row):
    return compile_expression(expr).evaluate(row)


def pack(*rules, name="test pack", **top):
    return load_rule_pack({"name": name, "rules": list(rules), **top})


# ---------------------------------------------------------------------------
# YAML parser
# ---------------------------------------------------------------------------


class TestYamlParser:
    def test_block_structures_comments_and_same_indent_sequences(self):
        doc = """
# comment
name: ADLB checks   # trailing comment
rules:
- id: R1
  where: AVISITN > 0
  tags: [a, b]
-   id: R2
    nested:
      - x
      - - y
        - z
empty:
"""
        assert parse_yaml(doc) == {
            "name": "ADLB checks",
            "rules": [
                {"id": "R1", "where": "AVISITN > 0", "tags": ["a", "b"]},
                {"id": "R2", "nested": ["x", ["y", "z"]]},
            ],
            "empty": None,
        }

    def test_yaml_1_2_core_scalars_keep_clinical_flags_as_text(self):
        doc = "flags: [Y, N, yes, no, on, off, y]\nnums: [1, -2, 0x1F, 0o17, 1.5, 1e-5, 2E+3, .inf, -.inf]\n" \
              "nulls: [~, null, Null, NULL]\nbools: [true, False, TRUE]\ndate: 2024-05-01\nver: 1.0.0"
        out = parse_yaml(doc)
        assert out["flags"] == ["Y", "N", "yes", "no", "on", "off", "y"]
        assert out["nums"][:7] == [1, -2, 31, 15, 1.5, 1e-5, 2000.0]
        assert out["nums"][7] == math.inf and out["nums"][8] == -math.inf
        assert out["nulls"] == [None] * 4
        assert out["bools"] == [True, False, True]
        assert out["date"] == "2024-05-01" and out["ver"] == "1.0.0"
        assert math.isnan(parse_yaml("x: .nan")["x"])

    def test_quoted_scalars_and_escapes(self):
        out = parse_yaml(
            "a: 'it''s # not a comment'\nb: \"tab\\tnl\\n\\u00e9 \\\"q\\\"\"\nc: \"x: y\"\n'quoted key': 1\nd: value#nohash"
        )
        assert out == {"a": "it's # not a comment", "b": 'tab\tnl\né "q"', "c": "x: y", "quoted key": 1,
                       "d": "value#nohash"}

    def test_block_scalars_literal_folded_and_chomping(self):
        doc = (
            "lit: |\n  line1\n   line2\n\n  line4\n"
            "fold: >\n  a\n  b\n\n  c\n"
            "strip: |-\n  x\n"
            "keep: |+\n  x\n\n"
            "more: >-\n  a\n    indented\n  b\n"
            "ind: |2\n    two\n  base\n"
        )
        out = parse_yaml(doc)
        assert out["lit"] == "line1\n line2\n\nline4\n"
        assert out["fold"] == "a b\nc\n"
        assert out["strip"] == "x"
        assert out["keep"] == "x\n\n"
        assert out["more"] == "a\n  indented\nb"
        assert out["ind"] == "  two\nbase\n"

    def test_multiline_plain_and_flow_collections(self):
        doc = "text: a long\n  plain value\n\n  continues\nflow: [a, b,\n  c, # comment\n  d]\n" \
              "map: {a: [1, 2], \"e f\": {g: h}, url: http://x.y/z}"
        out = parse_yaml(doc)
        assert out["text"] == "a long plain value\ncontinues"
        assert out["flow"] == ["a", "b", "c", "d"]
        assert out["map"] == {"a": [1, 2], "e f": {"g": "h"}, "url": "http://x.y/z"}

    def test_documents_markers_and_empty(self):
        assert parse_yaml("") is None
        assert parse_yaml("# only a comment\n") is None
        assert parse_yaml("---\na: 1\n...\n") == {"a": 1}
        assert parse_yaml("- 1\n- 2") == [1, 2]
        assert parse_yaml("just text") == "just text"
        # an over-indented "- y" continues the plain scalar (as PyYAML does)
        assert parse_yaml("a:\n  - x\n   - y") == {"a": ["x - y"]}

    @pytest.mark.parametrize(
        "doc, message",
        [
            ("a: 1\na: 2", "duplicate key"),
            ("a: &anchor 1", "anchors"),
            ("a: *alias", "anchors"),
            ("a: !tag x", "tags"),
            ("a:\n\t- x", "tabs"),
            ("a: b: c", "wrap the value in quotes"),
            ("a: 'unterminated", "unterminated quoted"),
            ("a: \"x\" trailing", "unexpected text after value"),
            ("a: 1\n  b: 2", "wrap the value in quotes"),  # PyYAML: "mapping values are not allowed here"
            ("a:\n  b: 1\n    c: 2", "wrap the value in quotes"),
            ("---\na: 1\n---\nb: 2", "multiple YAML documents"),
            ("? complex\n: key", "complex mapping keys"),
            ("%YAML 1.2\n---\na: 1", "directives"),
            ("a: [1, 2", "unterminated flow"),
            ("a: \"\\q\"", "unknown escape"),
        ],
    )
    def test_unsupported_or_invalid_yaml_raises_with_line(self, doc, message):
        with pytest.raises(YamlError, match=message) as err:
            parse_yaml(doc)
        assert re.search(r"line \d+", str(err.value))

    def test_differential_against_pyyaml_core_schema(self):
        yaml = pytest.importorskip("yaml")

        class Core12(yaml.SafeLoader):
            pass

        Core12.yaml_implicit_resolvers = {}
        Core12.add_implicit_resolver("tag:yaml.org,2002:bool",
                                     re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$"), list("tTfF"))
        Core12.add_implicit_resolver("tag:yaml.org,2002:null", re.compile(r"^(?:~|null|Null|NULL|)$"),
                                     ["~", "n", "N", ""])
        Core12.add_implicit_resolver("tag:yaml.org,2002:int",
                                     re.compile(r"^(?:[-+]?[0-9]+|0o[0-7]+|0x[0-9a-fA-F]+)$"), list("-+0123456789"))
        Core12.add_implicit_resolver(
            "tag:yaml.org,2002:float",
            re.compile(r"^(?:[-+]?(?:\.[0-9]+|[0-9]+(?:\.[0-9]*)?)(?:[eE][-+]?[0-9]+)?|[-+]?\.(?:inf|Inf|INF))$"),
            list("-+0123456789."),
        )
        for pack_file in sorted(RULES_DIR.glob("*.yaml")):
            text = pack_file.read_text(encoding="utf-8")
            assert parse_yaml(text) == yaml.load(text, Loader=Core12), pack_file.name

    def test_fuzz_roundtrip_of_pyyaml_emitted_documents(self):
        """300 random documents x 3 emitter styles (PyYAML emits, our parser must read them back)."""
        yaml = pytest.importorskip("yaml")
        for seed in range(300):
            self._fuzz_one(yaml, seed)

    @staticmethod
    def _fuzz_one(yaml, seed):

        class Dumper(yaml.SafeDumper):
            pass

        Dumper.add_representer(str, lambda d, s: d.represent_scalar(
            "tag:yaml.org,2002:str", s, style="|" if "\n" in s else None))
        frags = ["a", "B", "x y", ": ", " #", "#", "'", '"', "-", "- ", "[", "]", "{", "}", ",", "?", "&", "*",
                 "!", "|", ">", "%", "@", "`", "Y", "N", "yes", "null", "~", "true", "1", "0.5", "é", "\\", "\n"]
        rng = random.Random(seed)

        def text():
            return "".join(rng.choice(frags) for _ in range(rng.randint(0, 5)))

        def node(depth):
            r = rng.random()
            if depth <= 0 or r < 0.35:
                return rng.choice([None, True, False, rng.randint(-999, 999), 0.25, -1.5, 1e-5, text(), text()])
            if r < 0.65:
                return [node(depth - 1) for _ in range(rng.randint(0, 4))]
            return {(text().replace("\n", "") or "k"): node(depth - 1) for _ in range(rng.randint(0, 4))}

        obj = node(4)
        for flow in (False, None, True):
            doc = yaml.dump(obj, Dumper=Dumper, default_flow_style=flow, width=10**6, allow_unicode=True,
                            sort_keys=False)
            assert parse_yaml(doc) == obj, doc


# ---------------------------------------------------------------------------
# Expression language
# ---------------------------------------------------------------------------


class TestExpressions:
    def test_null_semantics(self):
        assert ev("X == 'Y'", X=None) is False  # null is not equal to a value
        assert ev("X == Z", X=None, Z=None) is True
        assert ev("X != 'Y'", X=None) is True
        assert ev("X > 1", X=None) is None  # ordering with null is unknown
        assert ev("X + 1", X="") is None  # blank counts as null
        assert ev("not (X > 1)", X=None) is None
        assert ev("X > 1 or Y", X=None, Y=True) is True
        assert ev("X > 1 and Y", X=None, Y=False) is False
        assert ev("X > 1 and Y", X=None, Y=True) is None
        assert ev("X is None and Z is not None", X=None, Z=1) is True
        assert ev("A / B", A=1, B=0) is None  # division by zero -> null

    def test_numeric_string_coercion_and_dates(self):
        assert ev("ANRLO <= ANRHI", ANRLO="7", ANRHI="45") is True  # numeric, not lexicographic
        assert ev("AVAL == 1", AVAL="1.0") is True
        assert ev("A == B", A="1.0", B="1") is False  # two strings compare as text
        assert ev("ADT >= TRTSDT", ADT="2024-05-10", TRTSDT="2024-05-01") is True
        assert ev("days(ADT, TRTSDT)", ADT="2024-05-10", TRTSDT="2024-05-01") == 9
        assert ev("study_day(ADT, TRTSDT)", ADT="2024-04-30", TRTSDT="2024-05-01") == -1
        assert ev("study_day(ADT, TRTSDT)", ADT="2024-05-01T08:00:00", TRTSDT="2024-05-01") == 1
        assert ev("date(X) > date(Y)", X="2024-05-02", Y="2024-05-01T23:00") is True
        assert ev("date(X)", X="2024-05") is None  # partial dates are unknown

    def test_operators_functions_and_membership(self):
        row = {"AVAL": 10.0, "BASE": 4.0, "AVISIT": "BASELINE", "C": "abc"}
        assert ev("AVAL - BASE == 6", **row) is True
        assert ev("1 < AVAL < 20", **row) is True
        assert ev("AVISIT in ('BASELINE', 'SCREENING')", **row) is True
        assert ev("AVISIT not in ['BASELINE']", **row) is False
        assert ev("'b' in C", **row) is True
        assert ev("-AVAL", **row) == -10.0 and ev("+AVAL", **row) == 10.0
        assert ev("AVAL if C is None else -1", **row) == -1
        assert ev("round(2.345, 2)") == 2.35  # half away from zero
        assert ev("round(-2.5)") == -3.0
        assert ev("min(3, None, 1)") == 1 and ev("max(None, None)") is None
        assert ev("coalesce(X, 'x')", X="") == "x"  # blank column values are null
        assert ev("coalesce(None, '', 'x')") == ""  # ...but a literal '' is a value (SQL semantics)
        assert ev("len(C) + 1", **row) == 4
        assert ev("upper(C) == 'ABC' and lower('X') == 'x' and strip(' a ') == 'a'", **row) is True
        assert ev("is_null(X) and not_null(C)", X=None, C=1) is True
        assert ev("num('2.5') * 2") == 5.0
        assert ev("text(AESEQ) + '|' + text(2.5)", AESEQ=3.0) == "3|2.5"
        assert ev("isclose(1.0, 1.0000001, 1e-6)") is True
        assert ev("matches(USUBJID, 'STUDY-[0-9]+')", USUBJID="STUDY-12") is True
        assert ev("col('ODD NAME') * 2", **{"ODD NAME": 2}) == 4
        assert compile_expression("AVAL - BASE > col('X Y')").columns == ("AVAL", "BASE", "X Y")

    @pytest.mark.parametrize(
        "expr",
        [
            "__import__('os').system('x')", "AVAL.real", "X[0]", "lambda: 1", "[x for x in X]", "open('f')",
            "f(1)", "abs(x=1)", "abs(*X)", "X is 1", "(X := 1)", "b'bytes'", "{1: 2}", "{1}", "f'{X}'",
            "round(1, 2, 3)", "col(X)", "", "   ",
        ],
    )
    def test_disallowed_expressions_are_rejected_at_compile_time(self, expr):
        with pytest.raises(RulesError):
            compile_expression(expr)

    def test_runtime_type_errors_are_row_errors_not_crashes(self):
        tbl = DatasetTable(name="T", columns=["A"], rows=[{"A": "text"}, {"A": 2}])
        rep = evaluate_rules(pack({"id": "R", "type": "cross_column", "assert": "A + 1 > 0"}), {"T": tbl})
        f = rep.findings[0]
        assert (f.status, f.errors, f.checked) == ("error", 1, 2)
        assert f.effective_severity == "error" and "could not be evaluated" in f.message
        assert "cannot compute" in f.examples[0]["error"]

    def test_expressions_never_use_eval(self):
        tree = ast.parse((REPO / "diff_workbench" / "rules.py").read_text(encoding="utf-8"))
        names = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
        assert not names & {"eval", "exec", "compile", "__import__"}


# ---------------------------------------------------------------------------
# Rule packs
# ---------------------------------------------------------------------------


class TestRulePacks:
    @pytest.mark.parametrize(
        "raw, message",
        [
            ({"rules": [{"id": "R", "type": "nope"}]}, "'type' must be one of"),
            ({"rules": [{"type": "cross_column", "assert": "A"}]}, "'id' is required"),
            ({"rules": [{"id": "R", "type": "cross_column"}]}, "'assert' is required"),
            ({"rules": [{"id": "R", "type": "cross_column", "assert": "A", "asert": "B"}]}, "unknown key"),
            ({"rules": [{"id": "R", "type": "cross_column", "assert": "A", "severity": "fatal"}]}, "severity"),
            ({"rules": [{"id": "R", "type": "cross_column", "assert": "A +"}]}, "invalid expression"),
            ({"rules": [{"id": "R", "type": "tolerance", "actual": "A", "expected": "B", "abs_tol": -1}]}, "abs_tol"),
            ({"rules": [{"id": "R", "type": "drift", "metric": "mean"}]}, "'column' is required"),
            ({"rules": [{"id": "R", "type": "drift", "metric": "mean", "column": "A"}]}, "max_abs_change"),
            ({"rules": [{"id": "R", "type": "drift", "metric": "median2", "column": "A"}]}, "metric"),
            ({"rules": [{"id": "R", "type": "drift", "metric": "category_share", "column": "A",
                         "max_rel_change": 0.1}]}, "max_abs_change only"),
            ({"rules": [{"id": "R", "type": "cross_column", "assert": "A"},
                        {"id": "R", "type": "cross_column", "assert": "B"}]}, "duplicate rule id"),
            ({"rules": []}, "non-empty list"),
            ({"rules": [{"id": "R", "type": "cross_column", "assert": "A"}], "extra": 1}, "unknown top-level"),
            ({"defaults": {"sev": "x"}, "rules": [{"id": "R", "type": "cross_column", "assert": "A"}]},
             "unknown default"),
            ({"rules": [{"id": "R", "type": "cross_column", "assert": "A", "dataset": "X", "datasets": ["Y"]}]},
             "either 'dataset' or 'datasets'"),
            ({"rules": [{"id": "R", "type": "cross_column", "assert": "A", "max_failures": -1}]}, "max_failures"),
        ],
    )
    def test_schema_errors_name_the_problem(self, raw, message):
        with pytest.raises(RulesError, match=message):
            load_rule_pack(raw)

    def test_defaults_disabled_rules_and_dataset_case(self):
        p = pack(
            {"id": "A", "type": "cross_column", "assert": "X > 0"},
            {"id": "B", "type": "cross_column", "assert": "X > 0", "severity": "info", "dataset": "adlb"},
            {"id": "C", "type": "cross_column", "assert": "X > 0", "enabled": False},
            defaults={"severity": "warning", "datasets": ["ADSL", "ADAE"]},
        )
        assert [r.id for r in p.rules] == ["A", "B"]
        assert p.rules[0].severity == "warning" and p.rules[0].datasets == ("ADSL", "ADAE")
        assert p.rules[1].severity == "info" and p.rules[1].datasets == ("ADLB",)

    def test_load_directory_and_cross_pack_duplicate_ids(self, tmp_path: Path):
        (tmp_path / "a.yaml").write_text("rules:\n- {id: R1, type: cross_column, assert: A}\n", encoding="utf-8")
        (tmp_path / "b.yml").write_text("rules:\n- {id: R2, type: cross_column, assert: A}\n", encoding="utf-8")
        (tmp_path / "notes.txt").write_text("ignored", encoding="utf-8")
        rs = load_rule_packs(tmp_path)
        assert [r.id for r in rs.rules] == ["R1", "R2"] and rs.names == ["a", "b"]
        (tmp_path / "c.yaml").write_text("rules:\n- {id: R1, type: cross_column, assert: B}\n", encoding="utf-8")
        with pytest.raises(RulesError, match="defined in both"):
            load_rule_packs(tmp_path)
        with pytest.raises(RulesError, match="not found"):
            load_rule_packs(tmp_path / "missing.yaml")
        (tmp_path / "bad.yaml").write_text("rules: [\n", encoding="utf-8")
        with pytest.raises(RulesError, match="Invalid YAML"):
            load_rule_pack(tmp_path / "bad.yaml")

    def test_every_shipped_pack_loads(self):
        rs = load_rule_packs(RULES_DIR)
        assert len(rs.packs) >= 10
        assert {r.type for r in rs.rules} == {"cross_column", "conditional", "tolerance", "drift"}


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------


def _table(name="ADLB"):
    return DatasetTable(name=name, columns=["USUBJID", "PARAMCD", "AVISIT", "AVAL", "BASE", "CHG", "ABLFL"], rows=[
        {"USUBJID": "S1", "PARAMCD": "ALT", "AVISIT": "BASELINE", "AVAL": 10.0, "BASE": 10.0, "CHG": None, "ABLFL": "Y"},
        {"USUBJID": "S1", "PARAMCD": "ALT", "AVISIT": "WEEK 4", "AVAL": 12.0, "BASE": 10.0, "CHG": 2.0, "ABLFL": None},
        {"USUBJID": "S2", "PARAMCD": "ALT", "AVISIT": "WEEK 4", "AVAL": 15.0, "BASE": 10.0, "CHG": 4.0, "ABLFL": None},
        {"USUBJID": "S3", "PARAMCD": "ALT", "AVISIT": "WEEK 4", "AVAL": None, "BASE": 10.0, "CHG": None, "ABLFL": None},
    ])


class TestEvaluation:
    def test_cross_column_with_where_examples_and_on_null(self):
        rule = {"id": "CHG", "type": "cross_column", "where": "AVISIT != 'BASELINE'", "assert": "CHG == AVAL - BASE"}
        f = evaluate_rules(pack(rule), {"ADLB": _table()}).findings[0]
        # S3: AVAL null -> AVAL - BASE null; CHG null -> null == null is true (== treats null as a value)
        assert (f.status, f.checked, f.failed) == ("fail", 3, 1)
        assert f.examples[0] == {"row": 2, "USUBJID": "S2", "PARAMCD": "ALT", "AVISIT": "WEEK 4", "CHG": 4.0,
                                 "AVAL": 15.0, "BASE": 10.0}

        unknown = {"id": "GT", "type": "cross_column", "assert": "AVAL > 11"}
        for on_null, status, failed, skipped in (("skip", "fail", 1, 1), ("fail", "fail", 2, 0), ("pass", "fail", 1, 0)):
            f = evaluate_rules(pack({**unknown, "on_null": on_null}), {"ADLB": _table()}).findings[0]
            assert (f.status, f.failed, f.skipped) == (status, failed, skipped), on_null

        f = evaluate_rules(pack({**unknown, "max_failures": 1}), {"ADLB": _table()}).findings[0]
        assert f.status == "pass" and f.failed == 1

    def test_conditional_when_then_otherwise(self):
        rule = {"id": "ABLFL", "type": "conditional", "when": "AVISIT == 'BASELINE'", "then": "ABLFL == 'Y'",
                "otherwise": "ABLFL is None"}
        t = _table()
        assert evaluate_rules(pack(rule), {"ADLB": t}).findings[0].status == "pass"
        t.rows[1]["ABLFL"] = "Y"
        f = evaluate_rules(pack(rule), {"ADLB": t}).findings[0]
        assert (f.status, f.checked, f.failed) == ("fail", 4, 1)
        # without otherwise, rows outside `when` are not checked
        f = evaluate_rules(pack({k: v for k, v in rule.items() if k != "otherwise"}), {"ADLB": t}).findings[0]
        assert (f.status, f.checked) == ("pass", 1)

    def test_tolerance_rule(self):
        rule = {"id": "TOL", "type": "tolerance", "actual": "CHG", "expected": "AVAL - BASE", "abs_tol": 0.5}
        t = _table()
        t.rows[2]["CHG"] = 5.4
        f = evaluate_rules(pack(rule), {"ADLB": t}).findings[0]
        # BASELINE row: CHG null vs 0 -> unknown (skipped); S3: both null -> pass
        assert f.status == "pass" and f.checked == 4 and f.skipped == 1
        t.rows[2]["CHG"] = 5.6
        f = evaluate_rules(pack(rule), {"ADLB": t}).findings[0]
        assert f.status == "fail" and f.examples[0]["delta"] == pytest.approx(0.6)
        t.rows[1]["CHG"] = None  # one side null -> unknown -> skipped
        f = evaluate_rules(pack(rule), {"ADLB": t}).findings[0]
        assert f.skipped == 2
        rel = evaluate_rules(pack({**rule, "abs_tol": 0, "rel_tol": 0.2}), {"ADLB": t}).findings[0]
        assert rel.status == "pass"  # |5.6 - 5| <= 0.2 * 5.6

    def test_dataset_targeting_missing_columns_and_sides(self):
        rs = pack(
            {"id": "EXPLICIT", "type": "cross_column", "dataset": "ADLB", "assert": "NOPE > 0"},
            {"id": "WILDCARD", "type": "cross_column", "assert": "NOPE > 0"},
            {"id": "ABSENT", "type": "cross_column", "dataset": "ADVS", "assert": "AVAL > 0"},
        )
        by = {f.rule_id: f for f in evaluate_rules(rs, {"ADLB": _table()}).findings}
        assert by["EXPLICIT"].status == "error" and by["EXPLICIT"].details["missing_columns"] == ["NOPE"]
        assert by["WILDCARD"].status == "not_applicable"
        assert by["ABSENT"].status == "not_applicable"

        both = evaluate_rules(pack({"id": "R", "type": "cross_column", "assert": "AVAL > 11"}),
                              {"ADLB": _table()}, baseline={"ADLB": _table()})
        assert sorted(f.side for f in both.findings) == ["baseline", "candidate"]
        only_cand = evaluate_rules(pack({"id": "R", "type": "cross_column", "assert": "AVAL > 11"}),
                                   {"ADLB": _table()}, baseline={"ADLB": _table()}, check_baseline=False)
        assert [f.side for f in only_cand.findings] == ["candidate"]

    def test_drift_metrics(self):
        base, cand = _table(), _table()
        cand.rows.append({"USUBJID": "S4", "PARAMCD": "CRP", "AVISIT": "WEEK 4", "AVAL": 100.0, "BASE": 1.0,
                          "CHG": 99.0, "ABLFL": None})

        def run(**rule):
            rule = {"id": "D", "type": "drift", **rule}
            return evaluate_rules(pack(rule), {"ADLB": cand}, baseline={"ADLB": base}).findings[0]

        rc = run(metric="row_count", max_rel_change=0.2)
        assert rc.status == "fail" and rc.examples[0]["rel_change"] == pytest.approx(0.25)
        assert run(metric="row_count", max_abs_change=1).status == "pass"
        by = run(metric="mean", column="AVAL", by=["PARAMCD"], max_rel_change=0.01)
        assert (by.checked, by.failed) == (2, 1)  # CRP exists only in the candidate
        assert by.examples[0]["group"] == {"PARAMCD": "CRP"} and by.examples[0]["baseline"] is None
        assert run(metric="mean", column="AVAL", where="PARAMCD == 'ALT'", max_rel_change=0.01).status == "pass"
        assert run(metric="null_rate", column="AVAL", max_abs_change=0.05).status == "pass"  # 0.25 -> 0.20
        assert run(metric="null_rate", column="AVAL", max_abs_change=0.04).status == "fail"
        assert run(metric="category_share", column="PARAMCD", max_abs_change=0.1).status == "fail"
        assert run(metric="distinct_count", column="USUBJID", max_abs_change=0).status == "fail"
        assert run(metric="std", column="AVAL", max_rel_change=10).status == "fail"  # 2.5 -> 43.8
        assert run(metric="std", column="AVAL", max_rel_change=20).status == "pass"
        for metric in ("median", "min", "max", "sum"):
            assert run(metric=metric, column="AVAL", max_abs_change=1000).status == "pass", metric
        text_col = run(metric="mean", column="AVISIT", max_abs_change=1)
        assert text_col.status == "error" and "numeric" in text_col.message

        no_base = evaluate_rules(pack({"id": "D", "type": "drift", "metric": "row_count", "max_rel_change": 0}),
                                 {"ADLB": cand})
        assert no_base.findings[0].status == "not_applicable"

    def test_report_verdicts_contract_merge_and_text(self):
        rs = pack(
            {"id": "E", "type": "cross_column", "assert": "AVAL > 11"},
            {"id": "W", "type": "cross_column", "assert": "AVAL > 11", "severity": "warning"},
            {"id": "I", "type": "cross_column", "assert": "AVAL > 11", "severity": "info"},
        )
        rep = evaluate_rules(rs, {"ADLB": _table()})
        assert rep.verdict == "FAIL" and rep.status_counts()["fail"] == 3
        assert evaluate_rules(pack({"id": "W", "type": "cross_column", "assert": "AVAL > 11", "severity": "warning"}),
                              {"ADLB": _table()}).verdict == "WARN"
        assert evaluate_rules(pack({"id": "I", "type": "cross_column", "assert": "AVAL > 11", "severity": "info"}),
                              {"ADLB": _table()}).verdict == "PASS"

        contract = ContractReport(verdict="PASS", checked_datasets=["ADLB"],
                                  dataset_summaries={"ADLB": {"errors": 0, "warnings": 0, "verdict": "PASS"}})
        merged = merge_rules_into_contract(contract, rep)
        assert merged.verdict == "FAIL"
        assert {i.rule for i in merged.issues} == {"rule:E", "rule:W", "rule:I"}
        assert merged.dataset_summaries["ADLB"] == {"errors": 1, "warnings": 1, "verdict": "FAIL"}
        assert contract.issues == []  # original untouched

        text = format_rules_report(rep)
        assert "rules [FAIL]" in text and "[ERROR] ADLB (dataset) E:" in text
        json.dumps(rep.to_dict())


# ---------------------------------------------------------------------------
# Shipped packs on the synthetic fixtures + parity / CLI integration
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def study():
    base, cand = generate_diff_scenario(n_subjects=24)
    base["ADLB"], cand["ADLB"] = generate_adlb_diff_scenario(base["ADSL"])
    return base, cand


def test_shipped_packs_pass_clean_data_and_catch_injected_errors(study):
    base, cand = study
    rs = load_rule_packs(RULES_DIR)
    clean = evaluate_rules(rs, base)
    assert clean.violations == [] and clean.verdict == "PASS"
    comparison = evaluate_rules(rs, cand, baseline=base)
    got = {(f.dataset, f.rule_id, f.side) for f in comparison.violations}
    assert got == {
        ("ADSL", "ADSL-AGEGR1", "candidate"),  # age-45 boundary bug
        ("ADSL", "ADSL-BMIBL", "candidate"),  # BMIBL rounding change
        ("ADLB", "ADLB-AVISIT", "candidate"),  # re-windowed to UNSCHEDULED
        ("ADAE", "DRIFT-ROWCOUNT", "comparison"),  # one extra AE out of 36
        ("ADLB", "DRIFT-ADLB-MEAN", "comparison"),  # CRP transcription error shifts the mean
    }
    assert comparison.verdict == "FAIL"


def test_run_parity_check_and_bundle_attach_rules(study, tmp_path: Path):
    base, cand = study
    rs = load_rule_packs(RULES_DIR)
    res = run_parity_check(base["ADSL"], cand["ADSL"], key_column="USUBJID", rules=rs)
    assert res.rules is not None and res.verdict == "FAIL"
    assert {f.rule_id for f in res.rules.violations} == {"ADSL-AGEGR1", "ADSL-BMIBL"}
    assert all(f.dataset == "ADSL" for f in res.rules.findings)
    assert "2 rule violation(s)." in res.notes
    assert res.to_dict()["rules"]["violation_count"] == 2

    # Rules alone can drive the verdict: identical data, violated rule -> FAIL
    same = run_parity_check(cand["ADSL"], cand["ADSL"].copy(), key_column="USUBJID", rules=rs)
    assert same.diff.verdict == "PASS" and same.verdict == "FAIL"
    warn_only = run_parity_check(
        cand["ADLB"], cand["ADLB"].copy(), key_column=("USUBJID", "PARAMCD", "AVISIT"),
        rules=load_rule_pack(RULES_DIR / "adlb.yaml"),
    )
    assert warn_only.verdict == "WARN"

    report = run_bundle_parity(base, cand, rules=rs)
    assert report.summary_metrics()["rule_violations"] == 5
    assert report.metadata["rule_packs"] and "rule_datasets_not_compared" in report.metadata
    md = render_markdown(report)
    assert "### Rules (`FAIL`)" in md and "`ADSL-AGEGR1`" in md


def test_cli_rules_on_validate_diff_and_parity(study, tmp_path: Path):
    base, cand = study
    for folder, bundle in (("base", base), ("cand", cand)):
        for name, tbl in bundle.items():
            write_dataset_csv(tbl, tmp_path / folder / f"{name.lower()}.csv")

    # validate: rule violations are merged into the contract report
    out = tmp_path / "validate.json"
    assert main(["validate", str(tmp_path / "base" / "adsl.csv"), "--dataset", "ADSL",
                 "--rules", str(RULES_DIR / "adsl.yaml"), "--json", str(out)]) == 0
    assert main(["validate", str(tmp_path / "cand" / "adsl.csv"), "--dataset", "ADSL",
                 "--rules", str(RULES_DIR / "adsl.yaml"), "--json", str(out)]) == 1
    issues = json.loads(out.read_text(encoding="utf-8"))["baseline_contract"]["issues"]
    assert {i["rule"] for i in issues if i["rule"].startswith("rule:")} == {"rule:ADSL-AGEGR1", "rule:ADSL-BMIBL"}
    assert main(["validate", str(tmp_path / "base"), "--rules", str(RULES_DIR), "--json", str(out)]) == 0

    # diff: rules on both sides + drift
    out = tmp_path / "diff.json"
    rc = main(["diff", str(tmp_path / "base" / "adae.csv"), str(tmp_path / "cand" / "adae.csv"), "--key", "RECORD_ID",
               "--rules", str(RULES_DIR / "adae.yaml"), "--rules", str(RULES_DIR / "drift.yaml"), "--json", str(out)])
    assert rc == 1
    rules = json.loads(out.read_text(encoding="utf-8"))["datasets"]["ADAE"]["rules"]
    assert [f["rule_id"] for f in rules["findings"] if f["status"] == "fail"] == ["DRIFT-ROWCOUNT"]

    # parity: folder of packs
    out = tmp_path / "parity.json"
    assert main(["parity", str(tmp_path / "base"), str(tmp_path / "cand"), "--rules", str(RULES_DIR),
                 "--json", str(out)]) == 1
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["summary"]["rule_violations"] == 5

    # bad pack -> exit 2
    bad = tmp_path / "bad.yaml"
    bad.write_text("rules:\n- {id: X, type: cross_column, assert: 'A +'}\n", encoding="utf-8")
    assert main(["validate", str(tmp_path / "base" / "adsl.csv"), "--rules", str(bad)]) == 2
    assert main(["diff", str(tmp_path / "base" / "adsl.csv"), str(tmp_path / "cand" / "adsl.csv"),
                 "--rules", str(tmp_path / "missing.yaml")]) == 2


def test_rules_module_is_stdlib_only():
    tree = ast.parse((REPO / "diff_workbench" / "rules.py").read_text(encoding="utf-8"))
    imported = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {n.module.split(".")[0] for n in ast.walk(tree)
                 if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module}
    assert "yaml" not in imported and "ruamel" not in imported
    _stdlib = getattr(__import__("sys"), "stdlib_module_names", None)
    if _stdlib is None:
        import pkgutil, sys as _sys
        _stdlib = set(_sys.builtin_module_names) | {m.name for m in pkgutil.iter_modules()} | {"__future__"}
    assert imported <= set(_stdlib)


def test_adsl_rules_against_sdtm_derived_qc_adsl():
    from diff_workbench.fixtures import bundled_sdtm_dir
    from diff_workbench.parity import derive_qc_adsl

    adsl = derive_qc_adsl(bundled_sdtm_dir())
    rep = evaluate_rules(load_rule_pack(RULES_DIR / "adsl.yaml"), {"ADSL": adsl})
    assert rep.violations == [], [f.message for f in rep.violations]
    assert {f.status for f in rep.findings} == {"pass"}
