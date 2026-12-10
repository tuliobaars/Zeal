# SPDX-License-Identifier: MIT
"""SDTM conformance rule engine: a rule catalog and a findings report (ERROR / WARNING).

Covers DM, AE, EX and LB: required and expected variables, DOMAIN values, key
uniqueness, ISO 8601 dates, date ordering, controlled terminology, study days,
cross-domain USUBJID integrity, fatal / serious consistency, and value checks.

The engine is error resilient: it never raises. Inputs that are not tables are
reported, rules whose domain or variables are absent are skipped (with the
reason), and a rule that fails is recorded as a rule error while every other
rule still runs (``Report.complete`` tells whether all rules ran).

    from zeal_sdtm import conformance
    report = conformance.check(datasets)           # {"DM": Table, "AE": Table, ...}
    report.ok, report.errors, report.warnings
    print(report.to_text())
"""
from __future__ import annotations

import csv
import io
import json
import traceback
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

from . import iso8601
from .table import Table, is_missing

ERROR = "ERROR"
WARNING = "WARNING"
SEVERITIES = (ERROR, WARNING)
DOMAINS = ("DM", "AE", "EX", "LB")

#: SDTMIG Required variables (must be present and never missing); other specification variables are Expected.
REQUIRED: dict[str, list[str]] = {
    "DM": ["STUDYID", "DOMAIN", "USUBJID", "SUBJID", "SITEID", "SEX", "ARMCD", "ARM", "ACTARMCD", "ACTARM", "COUNTRY"],
    "AE": ["STUDYID", "DOMAIN", "USUBJID", "AESEQ", "AETERM", "AEDECOD"],
    "EX": ["STUDYID", "DOMAIN", "USUBJID", "EXSEQ", "EXTRT"],
    "LB": ["STUDYID", "DOMAIN", "USUBJID", "LBSEQ", "LBTESTCD", "LBTEST"],
}
UNTREATED_ARMCD = {"SCRNFAIL", "NOTTRT", "NOTASSGN"}
MAX_FINDINGS_PER_RULE = 1000


# ---- findings and report --------------------------------------------------------------------

@dataclass(frozen=True)
class Finding:
    rule: str
    severity: str
    domain: str
    message: str
    variable: str | None = None
    record: int | None = None  # 1-based row of the dataset
    usubjid: str | None = None
    seq: Any = None
    value: str | None = None


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    severity: str
    category: str
    domains: tuple[str, ...]
    needs: dict[str, tuple[str, ...]]
    check: Callable[["Context"], Iterable[Finding]]
    description: str = ""

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "severity": self.severity, "category": self.category,
                "domains": list(self.domains), "needs": {k: list(v) for k, v in self.needs.items()},
                "description": self.description}


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    rules_run: list[str] = field(default_factory=list)
    rules_skipped: dict[str, str] = field(default_factory=dict)
    rule_errors: dict[str, str] = field(default_factory=dict)
    input_problems: list[str] = field(default_factory=list)
    truncated: dict[str, int] = field(default_factory=dict)
    datasets: dict[str, int] = field(default_factory=dict)

    @property
    def errors(self) -> int:
        return sum(1 for f in self.findings if f.severity == ERROR)

    @property
    def warnings(self) -> int:
        return sum(1 for f in self.findings if f.severity == WARNING)

    @property
    def ok(self) -> bool:
        """No ERROR finding (warnings allowed)."""
        return self.errors == 0

    @property
    def complete(self) -> bool:
        """Every applicable rule ran without failing."""
        return not self.rule_errors and not self.input_problems

    def by_rule(self) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for f in self.findings:
            e = out.setdefault(f.rule, {"severity": f.severity, "count": 0, "domains": set()})
            e["count"] += 1
            e["domains"].add(f.domain)
        return {k: dict(v, domains=sorted(v["domains"])) for k, v in sorted(out.items())}

    def summary(self) -> dict[str, Any]:
        return {
            "ok": self.ok, "complete": self.complete, "errors": self.errors, "warnings": self.warnings,
            "datasets": dict(self.datasets), "rules_run": len(self.rules_run), "rules_skipped": len(self.rules_skipped),
            "rule_errors": len(self.rule_errors), "by_rule": self.by_rule(),
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "summary": self.summary(),
            "findings": [asdict(f) for f in self.findings],
            "rules_skipped": dict(self.rules_skipped),
            "rule_errors": dict(self.rule_errors),
            "input_problems": list(self.input_problems),
            "truncated": dict(self.truncated),
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, default=str)

    def to_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator="\n")
        cols = ["rule", "severity", "domain", "record", "usubjid", "seq", "variable", "value", "message"]
        w.writerow(cols)
        for f in self.findings:
            d = asdict(f)
            w.writerow(["" if d[c] is None else d[c] for c in cols])
        return buf.getvalue()

    def to_text(self, examples: int = 3) -> str:
        rules = {r.id: r for r in RULES}
        lines = [
            f"SDTM conformance: {'PASS' if self.ok else 'FAIL'} - {self.errors} error(s), {self.warnings} warning(s)"
            + ("" if self.complete else " (INCOMPLETE: see rule errors)"),
            "Datasets: " + (", ".join(f"{k} ({v} rows)" for k, v in self.datasets.items()) or "none"),
            f"Rules: {len(self.rules_run)} run, {len(self.rules_skipped)} skipped, {len(self.rule_errors)} failed",
        ]
        for p in self.input_problems:
            lines.append(f"  input problem: {p}")
        for sev in SEVERITIES:
            for rid, e in self.by_rule().items():
                if e["severity"] != sev:
                    continue
                title = rules[rid].title if rid in rules else rid
                lines.append(f"\n{sev:<7} {rid}  {title}  ({e['count']} finding(s) in {', '.join(e['domains'])})")
                for f in [f for f in self.findings if f.rule == rid][:examples]:
                    where = ", ".join(x for x in (
                        f"row {f.record}" if f.record else "", f.usubjid or "",
                        f"{f.variable}={f.value!r}" if f.variable and f.value is not None else (f.variable or ""),
                    ) if x)
                    lines.append(f"        - {f.message}" + (f"  [{where}]" if where else ""))
                if self.truncated.get(rid):
                    lines.append(f"        (+ {self.truncated[rid]} more not listed)")
        if self.rule_errors:
            lines.append("\nRule errors (the rule could not run; the other rules did):")
            lines += [f"  {rid}: {msg.splitlines()[0]}" for rid, msg in self.rule_errors.items()]
        if self.rules_skipped:
            lines.append("\nSkipped rules: " + ", ".join(f"{k} ({v})" for k, v in sorted(self.rules_skipped.items())))
        return "\n".join(lines) + "\n"

    def write(self, path: str | Path) -> Path:
        """Write the report as JSON (``.json``), CSV (``.csv``) or text (anything else)."""
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        text = self.to_json() if p.suffix == ".json" else self.to_csv() if p.suffix == ".csv" else self.to_text()
        p.write_text(text, encoding="utf-8")
        return p


# ---- context: safe access to the datasets ---------------------------------------------------

def _text(v: Any) -> str | None:
    if is_missing(v):
        return None
    return str(v).strip()


def _num(v: Any) -> float | None:
    if is_missing(v) or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


class Context:
    """Datasets being checked, with helpers that never raise."""

    def __init__(self, datasets: dict[str, Table], spec: dict[str, Any]):
        self.data = datasets
        self.spec = spec
        self._dm: dict[str, dict[str, Any]] | None = None

    def table(self, domain: str) -> Table:
        return self.data[domain]

    def rows(self, domain: str) -> Iterator[tuple[int, dict[str, Any]]]:
        t = self.data.get(domain)
        if t is None:
            return iter(())
        return enumerate(t.rows(), 1)

    def dm(self) -> dict[str, dict[str, Any]]:
        """DM records by USUBJID (first record wins)."""
        if self._dm is None:
            self._dm = {}
            for _, r in self.rows("DM"):
                u = _text(r.get("USUBJID"))
                if u is not None and u not in self._dm:
                    self._dm[u] = r
        return self._dm

    def finding(self, rule: "Rule", domain: str, message: str, *, row: dict[str, Any] | None = None, record: int | None = None,
                variable: str | None = None, value: Any = None) -> Finding:
        seq = row.get(f"{domain}SEQ") if row is not None and domain != "DM" else None
        return Finding(
            rule=rule.id, severity=rule.severity, domain=domain, message=message, variable=variable, record=record,
            usubjid=_text(row.get("USUBJID")) if row is not None else None, seq=None if is_missing(seq) else seq,
            value=None if value is None else str(value),
        )


# ---- the rule catalog -----------------------------------------------------------------------

RULES: list[Rule] = []


def rule(id: str, title: str, severity: str, category: str, domains: tuple[str, ...],
         needs: dict[str, tuple[str, ...]] | None = None, description: str = ""):
    def deco(fn: Callable[[Rule, Context], Iterable[Finding]]):
        r = Rule(id, title, severity, category, domains, needs or {},
                 lambda ctx, _fn=fn, _id=id: _fn(_RULES_BY_ID[_id], ctx), description or (fn.__doc__ or "").strip())
        RULES.append(r)
        _RULES_BY_ID[id] = r
        return fn
    return deco


_RULES_BY_ID: dict[str, Rule] = {}


def _dtc_vars(t: Table) -> list[str]:
    return [c for c in t.columns if c.endswith("DTC")]


# -- structure

@rule("ZC-STR-001", "Required variables are present", ERROR, "structure", DOMAINS)
def _required_present(r: Rule, ctx: Context) -> Iterator[Finding]:
    """Every SDTMIG Required variable of the domain is in the dataset."""
    for d in DOMAINS:
        if d in ctx.data:
            for v in REQUIRED[d]:
                if v not in ctx.table(d):
                    yield ctx.finding(r, d, f"Required variable {v} is missing from {d}", variable=v)


@rule("ZC-STR-002", "Expected variables are present", WARNING, "structure", DOMAINS)
def _expected_present(r: Rule, ctx: Context) -> Iterator[Finding]:
    """Every Expected variable of the specification (specs/sdtm.json) is in the dataset."""
    for d in DOMAINS:
        if d in ctx.data:
            for v in ctx.spec.get(d, {}).get("vars", []):
                if v not in REQUIRED[d] and v not in ctx.table(d):
                    yield ctx.finding(r, d, f"Expected variable {v} is missing from {d}", variable=v)


@rule("ZC-STR-003", "Required variables have a value", ERROR, "structure", DOMAINS)
def _required_values(r: Rule, ctx: Context) -> Iterator[Finding]:
    """Required variables are never missing."""
    for d in DOMAINS:
        if d not in ctx.data:
            continue
        present = [v for v in REQUIRED[d] if v in ctx.table(d)]
        for i, row in ctx.rows(d):
            for v in present:
                if is_missing(row.get(v)):
                    yield ctx.finding(r, d, f"{v} is missing", row=row, record=i, variable=v)


@rule("ZC-STR-004", "DOMAIN holds the dataset name", ERROR, "structure", DOMAINS)
def _domain_value(r: Rule, ctx: Context) -> Iterator[Finding]:
    for d in DOMAINS:
        if d in ctx.data and "DOMAIN" in ctx.table(d):
            for i, row in ctx.rows(d):
                if _text(row["DOMAIN"]) != d:
                    yield ctx.finding(r, d, f"DOMAIN is {row['DOMAIN']!r}, not {d!r}", row=row, record=i, variable="DOMAIN", value=row["DOMAIN"])


@rule("ZC-STR-005", "--SEQ is a positive whole number", ERROR, "structure", ("AE", "EX", "LB"))
def _seq_values(r: Rule, ctx: Context) -> Iterator[Finding]:
    for d in ("AE", "EX", "LB"):
        var = f"{d}SEQ"
        if d not in ctx.data or var not in ctx.table(d):
            continue
        for i, row in ctx.rows(d):
            v = row[var]
            n = _num(v)
            if not is_missing(v) and (n is None or n < 1 or n != int(n)):
                yield ctx.finding(r, d, f"{var} {v!r} is not a positive whole number", row=row, record=i, variable=var, value=v)


# -- keys

@rule("ZC-KEY-001", "Records are unique by their keys", ERROR, "keys", DOMAINS)
def _keys_unique(r: Rule, ctx: Context) -> Iterator[Finding]:
    """STUDYID + USUBJID in DM; STUDYID + USUBJID + --SEQ in AE, EX and LB."""
    for d in DOMAINS:
        keys = ctx.spec.get(d, {}).get("keys", [])
        if d not in ctx.data or not keys or any(k not in ctx.table(d) for k in keys):
            continue
        seen: dict[tuple[Any, ...], int] = {}
        for i, row in ctx.rows(d):
            k = tuple(_text(row[c]) for c in keys)
            if any(x is None for x in k):
                continue
            if k in seen:
                yield ctx.finding(r, d, f"duplicate {' + '.join(keys)} {'/'.join(map(str, k))} (first at row {seen[k]})",
                                  row=row, record=i, variable=keys[-1], value=k[-1])
            else:
                seen[k] = i


@rule("ZC-KEY-002", "One STUDYID across the domains", ERROR, "keys", DOMAINS, needs={"DM": ("STUDYID",)})
def _one_study(r: Rule, ctx: Context) -> Iterator[Finding]:
    studies = {_text(v) for v in ctx.table("DM")["STUDYID"] if _text(v)}
    for d in DOMAINS:
        if d not in ctx.data or "STUDYID" not in ctx.table(d):
            continue
        for i, row in ctx.rows(d):
            s = _text(row["STUDYID"])
            if s and studies and s not in studies:
                yield ctx.finding(r, d, f"STUDYID {s} is not a study of DM ({', '.join(sorted(studies))})",
                                  row=row, record=i, variable="STUDYID", value=s)
        if d == "DM" and len(studies) > 1:
            yield ctx.finding(r, "DM", f"DM holds more than one STUDYID: {', '.join(sorted(studies))}", variable="STUDYID")


# -- ISO 8601

@rule("ZC-ISO-001", "Dates are ISO 8601", ERROR, "format", DOMAINS)
def _iso_format(r: Rule, ctx: Context) -> Iterator[Finding]:
    """Every --DTC is a valid complete or partial ISO 8601 date / datetime (calendar checked)."""
    for d in DOMAINS:
        if d not in ctx.data:
            continue
        cols = _dtc_vars(ctx.table(d))
        for i, row in ctx.rows(d):
            for c in cols:
                why = iso8601.problem(row[c])
                if why:
                    yield ctx.finding(r, d, f"{c} {row[c]!r} {why}", row=row, record=i, variable=c, value=row[c])


@rule("ZC-ISO-002", "Reference start dates are complete", WARNING, "format", ("DM",), needs={"DM": ("RFSTDTC",)})
def _rfstdtc_complete(r: Rule, ctx: Context) -> Iterator[Finding]:
    """A partial RFSTDTC leaves every study day of the subject missing."""
    for i, row in ctx.rows("DM"):
        p = iso8601.parse_or_none(row["RFSTDTC"])
        if p is not None and not p.has_date:
            yield ctx.finding(r, "DM", f"RFSTDTC {row['RFSTDTC']!r} is partial: no study day can be derived",
                              row=row, record=i, variable="RFSTDTC", value=row["RFSTDTC"])


# -- date ordering

def _order_rule(r: Rule, ctx: Context, d: str, start: str, end: str) -> Iterator[Finding]:
    for i, row in ctx.rows(d):
        if iso8601.on_or_before(row[start], row[end]) is False:
            yield ctx.finding(r, d, f"{end} {row[end]} is before {start} {row[start]}", row=row, record=i, variable=end, value=row[end])


@rule("ZC-DAT-001", "AE ends on or after it starts", ERROR, "dates", ("AE",), needs={"AE": ("AESTDTC", "AEENDTC")})
def _ae_order(r: Rule, ctx: Context) -> Iterator[Finding]:
    yield from _order_rule(r, ctx, "AE", "AESTDTC", "AEENDTC")


@rule("ZC-DAT-002", "Exposure ends on or after it starts", ERROR, "dates", ("EX",), needs={"EX": ("EXSTDTC", "EXENDTC")})
def _ex_order(r: Rule, ctx: Context) -> Iterator[Finding]:
    yield from _order_rule(r, ctx, "EX", "EXSTDTC", "EXENDTC")


@rule("ZC-DAT-003", "Reference period ends on or after it starts", ERROR, "dates", ("DM",), needs={"DM": ("RFSTDTC", "RFENDTC")})
def _rf_order(r: Rule, ctx: Context) -> Iterator[Finding]:
    yield from _order_rule(r, ctx, "DM", "RFSTDTC", "RFENDTC")


@rule("ZC-DAT-004", "Informed consent comes before the reference start", WARNING, "dates", ("DM",),
      needs={"DM": ("RFICDTC", "RFSTDTC")})
def _consent_first(r: Rule, ctx: Context) -> Iterator[Finding]:
    for i, row in ctx.rows("DM"):
        if iso8601.on_or_before(row["RFICDTC"], row["RFSTDTC"]) is False:
            yield ctx.finding(r, "DM", f"RFSTDTC {row['RFSTDTC']} is before informed consent RFICDTC {row['RFICDTC']}",
                              row=row, record=i, variable="RFSTDTC", value=row["RFSTDTC"])


@rule("ZC-DAT-005", "No records after death", WARNING, "dates", ("AE", "EX", "LB"), needs={"DM": ("USUBJID", "DTHDTC")})
def _after_death(r: Rule, ctx: Context) -> Iterator[Finding]:
    """AE starts, exposure and lab collections are not after DM.DTHDTC."""
    dm = ctx.dm()
    for d, var in (("AE", "AESTDTC"), ("EX", "EXSTDTC"), ("LB", "LBDTC")):
        if d not in ctx.data or var not in ctx.table(d):
            continue
        for i, row in ctx.rows(d):
            death = (dm.get(_text(row.get("USUBJID")) or "") or {}).get("DTHDTC")
            if iso8601.on_or_before(row[var], death) is False:
                yield ctx.finding(r, d, f"{var} {row[var]} is after the death date {death}", row=row, record=i, variable=var, value=row[var])


@rule("ZC-DAT-006", "Exposure does not start before the reference start", WARNING, "dates", ("EX",),
      needs={"EX": ("USUBJID", "EXSTDTC"), "DM": ("USUBJID", "RFSTDTC")})
def _ex_before_rf(r: Rule, ctx: Context) -> Iterator[Finding]:
    dm = ctx.dm()
    for i, row in ctx.rows("EX"):
        rf = (dm.get(_text(row["USUBJID"]) or "") or {}).get("RFSTDTC")
        day = iso8601.study_day(row["EXSTDTC"], rf)
        if day is not None and day < 1:
            yield ctx.finding(r, "EX", f"EXSTDTC {row['EXSTDTC']} is before RFSTDTC {rf} (study day {day})",
                              row=row, record=i, variable="EXSTDTC", value=row["EXSTDTC"])


@rule("ZC-DAT-007", "RFSTDTC is the first exposure date", WARNING, "dates", ("DM", "EX"),
      needs={"EX": ("USUBJID", "EXSTDTC"), "DM": ("USUBJID", "RFSTDTC")})
def _rf_first_dose(r: Rule, ctx: Context) -> Iterator[Finding]:
    first: dict[str, Any] = {}
    for _, row in ctx.rows("EX"):
        u, d = _text(row["USUBJID"]), iso8601.complete_date(row["EXSTDTC"])
        if u and d and (u not in first or d < first[u]):
            first[u] = d
    for i, row in ctx.rows("DM"):
        u = _text(row["USUBJID"])
        rf = iso8601.complete_date(row["RFSTDTC"])
        if u in first and rf is not None and rf != first[u]:
            yield ctx.finding(r, "DM", f"RFSTDTC {row['RFSTDTC']} differs from the first EXSTDTC {first[u].isoformat()}",
                              row=row, record=i, variable="RFSTDTC", value=row["RFSTDTC"])


# -- study days

@rule("ZC-DY-001", "Study days match their dates", ERROR, "dates", ("AE", "EX", "LB"), needs={"DM": ("USUBJID", "RFSTDTC")})
def _dy_values(r: Rule, ctx: Context) -> Iterator[Finding]:
    """--DY = date - RFSTDTC (+1 on or after it), never 0, missing when a date is partial."""
    dm = ctx.dm()
    for d in ("AE", "EX", "LB"):
        if d not in ctx.data:
            continue
        t = ctx.table(d)
        pairs = [(c, c[:-3] + "DY") for c in _dtc_vars(t) if c[:-3] + "DY" in t]
        for i, row in ctx.rows(d):
            rf = (dm.get(_text(row.get("USUBJID")) or "") or {}).get("RFSTDTC")
            for dtc, dy in pairs:
                got = row[dy]
                want = iso8601.study_day(row[dtc], rf)
                g = _num(got)
                if g == 0:
                    yield ctx.finding(r, d, f"{dy} is 0: study days have no day 0", row=row, record=i, variable=dy, value=got)
                elif (g is None) != (want is None) or (g is not None and g != want):
                    yield ctx.finding(r, d, f"{dy} is {got!r} but {dtc} {row[dtc]!r} against RFSTDTC {rf!r} gives {want!r}",
                                      row=row, record=i, variable=dy, value=got)


# -- controlled terminology

@rule("ZC-CT-001", "Values are in the controlled terminology", ERROR, "terminology", DOMAINS)
def _ct(r: Rule, ctx: Context) -> Iterator[Finding]:
    """Each variable with a code list in specs/sdtm.json holds only its terms."""
    for d in DOMAINS:
        if d not in ctx.data:
            continue
        t = ctx.table(d)
        for col, allowed in ctx.spec.get(d, {}).get("ct", {}).items():
            if col not in t:
                continue
            ok = set(allowed)
            for i, row in ctx.rows(d):
                v = row[col]
                if not is_missing(v) and str(v) not in ok:
                    yield ctx.finding(r, d, f"{col} {v!r} is not a term of its code list", row=row, record=i, variable=col, value=v)


@rule("ZC-CT-002", "Codes and names correspond one to one", WARNING, "terminology", ("DM", "LB"))
def _code_pairs(r: Rule, ctx: Context) -> Iterator[Finding]:
    """ARMCD / ARM, ACTARMCD / ACTARM and LBTESTCD / LBTEST pair up one to one."""
    for d, code, name in (("DM", "ARMCD", "ARM"), ("DM", "ACTARMCD", "ACTARM"), ("LB", "LBTESTCD", "LBTEST")):
        if d not in ctx.data or code not in ctx.table(d) or name not in ctx.table(d):
            continue
        names: dict[str, set[str]] = {}
        codes: dict[str, set[str]] = {}
        for _, row in ctx.rows(d):
            c, n = _text(row[code]), _text(row[name])
            if c and n:
                names.setdefault(c, set()).add(n)
                codes.setdefault(n, set()).add(c)
        for c, ns in sorted(names.items()):
            if len(ns) > 1:
                yield ctx.finding(r, d, f"{code} {c} has several {name} values: {', '.join(sorted(ns))}", variable=code, value=c)
        for n, cs in sorted(codes.items()):
            if len(cs) > 1:
                yield ctx.finding(r, d, f"{name} {n!r} has several {code} values: {', '.join(sorted(cs))}", variable=name, value=n)


# -- cross-domain integrity

@rule("ZC-XD-001", "Every subject is in DM", ERROR, "integrity", ("AE", "EX", "LB"), needs={"DM": ("USUBJID",)})
def _in_dm(r: Rule, ctx: Context) -> Iterator[Finding]:
    dm = ctx.dm()
    for d in ("AE", "EX", "LB"):
        if d not in ctx.data or "USUBJID" not in ctx.table(d):
            continue
        for i, row in ctx.rows(d):
            u = _text(row["USUBJID"])
            if u is not None and u not in dm:
                yield ctx.finding(r, d, f"USUBJID {u} has no DM record", row=row, record=i, variable="USUBJID", value=u)


@rule("ZC-XD-002", "No exposure for subjects not treated", WARNING, "integrity", ("EX",),
      needs={"EX": ("USUBJID",), "DM": ("USUBJID", "ACTARMCD")})
def _ex_untreated(r: Rule, ctx: Context) -> Iterator[Finding]:
    dm = ctx.dm()
    flagged: set[str] = set()
    for i, row in ctx.rows("EX"):
        u = _text(row["USUBJID"]) or ""
        arm = _text((dm.get(u) or {}).get("ACTARMCD"))
        if arm in UNTREATED_ARMCD and u not in flagged:
            flagged.add(u)
            yield ctx.finding(r, "EX", f"{u} has exposure records but ACTARMCD is {arm}", row=row, record=i, variable="USUBJID", value=u)


@rule("ZC-XD-003", "Treated subjects have exposure", WARNING, "integrity", ("DM", "EX"),
      needs={"EX": ("USUBJID",), "DM": ("USUBJID", "RFSTDTC")})
def _treated_without_ex(r: Rule, ctx: Context) -> Iterator[Finding]:
    exposed = {_text(u) for u in ctx.table("EX")["USUBJID"]}
    for i, row in ctx.rows("DM"):
        u = _text(row["USUBJID"])
        if u and not is_missing(row["RFSTDTC"]) and u not in exposed:
            yield ctx.finding(r, "DM", f"{u} has RFSTDTC {row['RFSTDTC']} but no EX record", row=row, record=i, variable="RFSTDTC", value=row["RFSTDTC"])


# -- fatal / serious consistency

@rule("ZC-AE-001", "Fatal adverse events are serious", ERROR, "consistency", ("AE",), needs={"AE": ("AESDTH", "AESER")})
def _fatal_serious(r: Rule, ctx: Context) -> Iterator[Finding]:
    for i, row in ctx.rows("AE"):
        if _text(row["AESDTH"]) == "Y" and _text(row["AESER"]) != "Y":
            yield ctx.finding(r, "AE", f"AESDTH is Y but AESER is {row['AESER']!r}", row=row, record=i, variable="AESER", value=row["AESER"])


@rule("ZC-AE-002", "Fatal adverse events have outcome FATAL, and only they", ERROR, "consistency", ("AE",),
      needs={"AE": ("AESDTH", "AEOUT")})
def _fatal_outcome(r: Rule, ctx: Context) -> Iterator[Finding]:
    for i, row in ctx.rows("AE"):
        dth, out = _text(row["AESDTH"]), _text(row["AEOUT"])
        if dth == "Y" and out != "FATAL":
            yield ctx.finding(r, "AE", f"AESDTH is Y but AEOUT is {out!r}", row=row, record=i, variable="AEOUT", value=out)
        elif out == "FATAL" and dth != "Y":
            yield ctx.finding(r, "AE", f"AEOUT is FATAL but AESDTH is {dth!r}", row=row, record=i, variable="AESDTH", value=dth)


@rule("ZC-AE-003", "Subjects with a fatal adverse event died", ERROR, "consistency", ("AE", "DM"),
      needs={"AE": ("USUBJID", "AESDTH"), "DM": ("USUBJID", "DTHFL")})
def _fatal_dm(r: Rule, ctx: Context) -> Iterator[Finding]:
    dm = ctx.dm()
    for i, row in ctx.rows("AE"):
        u = _text(row["USUBJID"]) or ""
        if _text(row["AESDTH"]) == "Y" and u in dm and _text(dm[u].get("DTHFL")) != "Y":
            yield ctx.finding(r, "AE", f"{u} has a fatal AE but DM.DTHFL is not Y", row=row, record=i, variable="AESDTH", value="Y")


@rule("ZC-AE-004", "Serious adverse events have a seriousness criterion", ERROR, "consistency", ("AE",),
      needs={"AE": ("AESER", "AESCONG", "AESDISAB", "AESDTH", "AESHOSP", "AESLIFE", "AESMIE")})
def _serious_criteria(r: Rule, ctx: Context) -> Iterator[Finding]:
    """AESER = Y exactly when one of AESCONG, AESDISAB, AESDTH, AESHOSP, AESLIFE, AESMIE is Y (when collected)."""
    crit = ("AESCONG", "AESDISAB", "AESDTH", "AESHOSP", "AESLIFE", "AESMIE")
    if not any(_text(v) for c in crit if c != "AESDTH" for v in ctx.table("AE")[c]):
        return
    for i, row in ctx.rows("AE"):
        any_y = any(_text(row[c]) == "Y" for c in crit)
        ser = _text(row["AESER"])
        if ser == "Y" and not any_y:
            yield ctx.finding(r, "AE", "AESER is Y but no seriousness criterion is Y", row=row, record=i, variable="AESER", value=ser)
        elif ser == "N" and any_y:
            yield ctx.finding(r, "AE", "AESER is N but a seriousness criterion is Y", row=row, record=i, variable="AESER", value=ser)


@rule("ZC-AE-005", "Death flag and death date agree", WARNING, "consistency", ("DM",), needs={"DM": ("DTHFL", "DTHDTC")})
def _death_flag_date(r: Rule, ctx: Context) -> Iterator[Finding]:
    for i, row in ctx.rows("DM"):
        fl, dtc = _text(row["DTHFL"]), _text(row["DTHDTC"])
        if fl == "Y" and dtc is None:
            yield ctx.finding(r, "DM", "DTHFL is Y but DTHDTC is missing", row=row, record=i, variable="DTHDTC")
        elif dtc is not None and fl != "Y":
            yield ctx.finding(r, "DM", f"DTHDTC {dtc} is set but DTHFL is not Y", row=row, record=i, variable="DTHFL", value=fl)


# -- values

@rule("ZC-EX-001", "Doses are non-negative numbers with a unit", ERROR, "values", ("EX",), needs={"EX": ("EXDOSE",)})
def _doses(r: Rule, ctx: Context) -> Iterator[Finding]:
    has_u = "EXDOSU" in ctx.table("EX")
    for i, row in ctx.rows("EX"):
        v = row["EXDOSE"]
        if is_missing(v):
            continue
        n = _num(v)
        if n is None or n < 0:
            yield ctx.finding(r, "EX", f"EXDOSE {v!r} is not a non-negative number", row=row, record=i, variable="EXDOSE", value=v)
        elif has_u and is_missing(row["EXDOSU"]):
            yield ctx.finding(r, "EX", "EXDOSU is missing for a dose", row=row, record=i, variable="EXDOSU")


@rule("ZC-DM-001", "Age is a whole number of years", ERROR, "values", ("DM",), needs={"DM": ("AGE",)})
def _age(r: Rule, ctx: Context) -> Iterator[Finding]:
    has_u = "AGEU" in ctx.table("DM")
    for i, row in ctx.rows("DM"):
        v = row["AGE"]
        if is_missing(v):
            continue
        n = _num(v)
        if n is None or n < 0 or n != int(n):
            yield ctx.finding(r, "DM", f"AGE {v!r} is not a non-negative whole number", row=row, record=i, variable="AGE", value=v)
        elif has_u and is_missing(row["AGEU"]):
            yield ctx.finding(r, "DM", "AGEU is missing for an AGE", row=row, record=i, variable="AGEU")


@rule("ZC-LB-001", "Results and their status agree", ERROR, "values", ("LB",), needs={"LB": ("LBORRES", "LBSTAT")})
def _lb_status(r: Rule, ctx: Context) -> Iterator[Finding]:
    """A test NOT DONE has no result; a result is missing only for tests NOT DONE."""
    for i, row in ctx.rows("LB"):
        nd = _text(row["LBSTAT"]) == "NOT DONE"
        res = _text(row["LBORRES"])
        if nd and res is not None:
            yield ctx.finding(r, "LB", "LBSTAT is NOT DONE but LBORRES is filled", row=row, record=i, variable="LBORRES", value=res)
        elif not nd and res is None:
            yield ctx.finding(r, "LB", "LBORRES is missing but LBSTAT is not NOT DONE", row=row, record=i, variable="LBORRES")


@rule("ZC-LB-002", "Standard results are consistent", ERROR, "values", ("LB",), needs={"LB": ("LBSTRESC", "LBSTRESN")})
def _lb_std(r: Rule, ctx: Context) -> Iterator[Finding]:
    """LBSTRESN is numeric, equals a numeric LBSTRESC, and has a unit (LBSTRESU)."""
    has_u = "LBSTRESU" in ctx.table("LB")
    for i, row in ctx.rows("LB"):
        sn, sc = row["LBSTRESN"], row["LBSTRESC"]
        n = _num(sn)
        if not is_missing(sn) and n is None:
            yield ctx.finding(r, "LB", f"LBSTRESN {sn!r} is not numeric", row=row, record=i, variable="LBSTRESN", value=sn)
            continue
        c = _num(sc)
        if n is not None and c is not None and abs(n - c) > 1e-9:
            yield ctx.finding(r, "LB", f"LBSTRESN {sn} differs from LBSTRESC {sc}", row=row, record=i, variable="LBSTRESN", value=sn)
        if n is not None and has_u and is_missing(row["LBSTRESU"]):
            yield ctx.finding(r, "LB", "LBSTRESU is missing for a numeric result", row=row, record=i, variable="LBSTRESU")


@rule("ZC-LB-003", "One baseline per subject and test, on or before RFSTDTC", ERROR, "values", ("LB",),
      needs={"LB": ("USUBJID", "LBTESTCD", "LBBLFL")})
def _lb_baseline(r: Rule, ctx: Context) -> Iterator[Finding]:
    dm = ctx.dm()
    seen: dict[tuple[Any, Any], int] = {}
    has_dtc = "LBDTC" in ctx.table("LB")
    for i, row in ctx.rows("LB"):
        if _text(row["LBBLFL"]) != "Y":
            continue
        k = (_text(row["USUBJID"]), _text(row["LBTESTCD"]))
        if k in seen:
            yield ctx.finding(r, "LB", f"second baseline of {k[1]} (first at row {seen[k]})", row=row, record=i, variable="LBBLFL", value="Y")
        else:
            seen[k] = i
        rf = (dm.get(k[0] or "") or {}).get("RFSTDTC")
        if has_dtc and iso8601.on_or_before(row["LBDTC"], rf) is False:
            yield ctx.finding(r, "LB", f"baseline collected on {row['LBDTC']}, after RFSTDTC {rf}", row=row, record=i, variable="LBDTC", value=row["LBDTC"])


@rule("ZC-LB-004", "Reference range indicator matches the range", WARNING, "values", ("LB",),
      needs={"LB": ("LBSTRESN", "LBSTNRLO", "LBSTNRHI", "LBNRIND")})
def _lb_nrind(r: Rule, ctx: Context) -> Iterator[Finding]:
    for i, row in ctx.rows("LB"):
        n, lo, hi = _num(row["LBSTRESN"]), _num(row["LBSTNRLO"]), _num(row["LBSTNRHI"])
        if n is None or (lo is None and hi is None):
            continue
        want = "LOW" if lo is not None and n < lo else "HIGH" if hi is not None and n > hi else "NORMAL"
        got = _text(row["LBNRIND"])
        if got != want:
            yield ctx.finding(r, "LB", f"LBNRIND is {got!r} but {n} against {lo}-{hi} is {want}", row=row, record=i, variable="LBNRIND", value=got)


@rule("ZC-LB-005", "Tests not done give a reason", WARNING, "values", ("LB",), needs={"LB": ("LBSTAT", "LBREASND")})
def _lb_reason(r: Rule, ctx: Context) -> Iterator[Finding]:
    for i, row in ctx.rows("LB"):
        if _text(row["LBSTAT"]) == "NOT DONE" and is_missing(row["LBREASND"]):
            yield ctx.finding(r, "LB", "LBSTAT is NOT DONE without LBREASND", row=row, record=i, variable="LBREASND")


# ---- engine ---------------------------------------------------------------------------------

def _load_spec() -> dict[str, Any]:
    from .sdtm import sdtm_domain_spec

    out = {}
    for d in DOMAINS:
        try:
            out[d] = sdtm_domain_spec(d)
        except Exception:  # noqa: BLE001 - a broken specification must not stop the check
            out[d] = {}
    return out


def rules_catalog() -> list[dict[str, Any]]:
    """Every rule as a dictionary (id, title, severity, category, domains, needs, description)."""
    return [r.describe() for r in RULES]


def check(
    datasets: dict[str, Any],
    *,
    rules: Iterable[str] | None = None,
    domains: Iterable[str] | None = None,
    max_findings: int = MAX_FINDINGS_PER_RULE,
) -> Report:
    """Run the conformance rules on SDTM ``datasets`` and return the report. Never raises."""
    report = Report()
    try:
        want_domains = {d.upper() for d in (domains or DOMAINS)}
        data: dict[str, Table] = {}
        for name, t in (datasets or {}).items():
            name = str(name).upper()
            if name not in DOMAINS or name not in want_domains:
                continue
            if not isinstance(t, Table):
                report.input_problems.append(f"{name} is not a table ({type(t).__name__}); it was not checked")
                continue
            data[name] = t
            report.datasets[name] = t.nrows
        spec = _load_spec()
        ctx = Context(data, spec)
        wanted = None if rules is None else {x.upper() for x in rules}
        for r in RULES:
            if wanted is not None and r.id not in wanted:
                continue
            if not any(d in data for d in r.domains):
                report.rules_skipped[r.id] = f"no {' / '.join(r.domains)} dataset"
                continue
            missing = [f"{d}.{v}" if d in data else d for d, vs in r.needs.items() for v in (vs or ("",))
                       if d not in data or (v and v not in data[d])]
            if missing:
                report.rules_skipped[r.id] = "needs " + ", ".join(dict.fromkeys(missing))
                continue
            try:
                found = 0
                for f in r.check(ctx):
                    found += 1
                    if found <= max_findings:
                        report.findings.append(f)
                if found > max_findings:
                    report.truncated[r.id] = found - max_findings
                report.rules_run.append(r.id)
            except Exception as exc:  # noqa: BLE001 - one failing rule must not stop the others
                report.rule_errors[r.id] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=3)}"
        if wanted is not None:
            for rid in sorted(wanted - {r.id for r in RULES}):
                report.input_problems.append(f"unknown rule {rid}")
    except Exception as exc:  # noqa: BLE001 - the engine itself must not crash its caller
        report.rule_errors["ENGINE"] = f"{type(exc).__name__}: {exc}\n{traceback.format_exc(limit=5)}"
    return report


def load_sdtm_folder(folder: str | Path) -> tuple[dict[str, Table], list[str]]:
    """Read dm.csv, ae.csv, ex.csv and lb.csv from a folder; unreadable files are reported, not raised."""
    root = Path(folder)
    data: dict[str, Table] = {}
    problems: list[str] = []
    if not root.is_dir():
        return data, [f"SDTM folder not found: {root}"]
    for d in DOMAINS:
        path = next((p for p in root.iterdir() if p.is_file() and p.name.lower() == f"{d.lower()}.csv"), None)
        if path is None:
            continue
        try:
            data[d] = Table.from_csv(path, dataset=d)
        except Exception as exc:  # noqa: BLE001 - report the file, check the others
            problems.append(f"{path.name} could not be read: {type(exc).__name__}: {exc}")
    if not data and not problems:
        problems.append(f"no dm.csv, ae.csv, ex.csv or lb.csv in {root}")
    return data, problems


def check_folder(folder: str | Path, **kwargs: Any) -> Report:
    """Check the SDTM CSVs of a folder (see ``load_sdtm_folder``)."""
    data, problems = load_sdtm_folder(folder)
    report = check(data, **kwargs)
    report.input_problems[:0] = problems
    return report


def check_raw_edc(raw_edc: dict[str, Table], **kwargs: Any) -> tuple[Report, dict[str, Table]]:
    """Map raw EDC (without the blocking validation) and check it; mapping failures become ERROR findings."""
    from .sdtm import map_raw_to_sdtm

    errors: dict[str, str] = {}
    mapped = map_raw_to_sdtm(raw_edc, validate=False, errors=errors)
    report = check(mapped, **kwargs)
    for dom, msg in errors.items():
        report.findings.insert(0, Finding("ZC-MAP-001", ERROR, dom, f"{dom} could not be mapped from raw EDC: {msg}"))
    return report, mapped
