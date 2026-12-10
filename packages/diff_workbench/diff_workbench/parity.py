# SPDX-License-Identifier: MIT
"""Independent pure-stdlib SDTM->ADaM derivations and PROC COMPARE parity engine."""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
from pathlib import Path
from collections.abc import Mapping, Sequence
from typing import Any

from .contract import validate_adam, validate_table
from .diff_engine import (
    DiffEngineError,
    KeySpec,
    NullPolicy,
    ToleranceSpec,
    diff_tables,
    normalize_key_columns,
    resolve_key_argument,
)
from .models import (
    ContractReport,
    DatasetDiffResult,
    DatasetSchema,
    DatasetTable,
    ParityCheckResult,
    ParityReport,
)
from .preprocess import (
    blank_to_none,
    clean_coded_value,
    days_between,
    month_end_iso,
    normalize_table,
    parse_iso_date,
    parse_iso_datetime,
    round_half_away,
    study_day,
)
from .rules import RulePack, RulesError, RuleSet, _EvalError, _truth, compile_expression, evaluate_rules, format_rules_report
from .specs import analysis_key, load_adam_spec_raw, schema_from_adam_spec, variable_labels_map

DEFAULT_REGIONS: dict[str, str] = {
    "USA": "North America",
    "CAN": "North America",
    "BRA": "South America",
    "GBR": "Europe",
    "CHE": "Europe",
    "CHN": "Asia",
    "JPN": "Asia",
    "PAK": "Asia",
    "NGA": "Africa",
    "RUS": "Eurasia",
}


def _read_sdtm_csv(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        return [
            {k: clean_coded_value(k, v) for k, v in row.items()}
            for row in csv.DictReader(handle)
        ]


def derive_qc_adsl(
    sdtm_dir: str | Path,
    *,
    age_cutoff: int = 45,
    death_days: int = 30,
    regions: dict[str, str] | None = None,
) -> DatasetTable:
    """Independent pure-stdlib SDTM -> ADSL derivation (adapted from Zeal QC)."""
    root = Path(sdtm_dir)
    dm = _read_sdtm_csv(root / "dm.csv")
    supp = _read_sdtm_csv(root / "suppdm.csv")
    ex = _read_sdtm_csv(root / "ex.csv")
    ds = _read_sdtm_csv(root / "ds.csv")
    ae = _read_sdtm_csv(root / "ae.csv")
    vs = _read_sdtm_csv(root / "vs.csv")
    region_map = dict(DEFAULT_REGIONS if regions is None else regions)

    by_subj: dict[str, dict[str, Any]] = {}
    for r in dm:
        if r.get("ARMCD") == "SCRNFAIL":
            continue
        s: dict[str, Any] = {
            k: blank_to_none(r.get(k))
            for k in (
                "STUDYID", "USUBJID", "SUBJID", "SITEID", "INVID", "AGEU",
                "SEX", "RACE", "ETHNIC", "COUNTRY", "ARM", "ARMCD", "ACTARM",
                "ACTARMCD", "RFSTDTC", "RFENDTC", "RFICDTC", "DTHDTC", "DTHFL",
            )
        }
        s["AGE"] = int(r["AGE"]) if blank_to_none(r.get("AGE")) is not None else None
        s["AGEGR1"] = (
            None if s["AGE"] is None
            else (f"<{age_cutoff}" if s["AGE"] < age_cutoff else f">={age_cutoff}")
        )
        s["REGION1"] = region_map.get(s["COUNTRY"]) if s["COUNTRY"] else None
        s["TRT01P"] = s["ARM"]
        s["TRT01A"] = (
            None if s["ACTARMCD"] in ("NOTTRT", "SCRNFAIL", "NOTASSGN", None)
            else s["ACTARM"]
        )
        for q in ("STRATA1", "STRATA2", "BMRKR1", "BMRKR2"):
            s[q] = None
        by_subj[str(s["USUBJID"])] = s

    for r in supp:
        u = str(r.get("USUBJID") or "")
        s = by_subj.get(u)
        qnam = r.get("QNAM")
        if s is not None and qnam in ("STRATA1", "STRATA2", "BMRKR1", "BMRKR2"):
            qval = blank_to_none(r.get("QVAL"))
            s[qnam] = float(qval) if (qnam == "BMRKR1" and qval is not None) else qval

    first_ex: dict[str, tuple[str | None, str | None]] = {}
    last_ex: dict[str, tuple[str | None, str | None]] = {}
    for r in ex:
        raw_dose = blank_to_none(r.get("EXDOSE"))
        dose = float(raw_dose) if raw_dose is not None else None
        extrt = str(r.get("EXTRT") or "").upper()
        if dose is None or not (dose > 0 or (dose == 0 and "PLACEBO" in extrt)):
            continue
        st = parse_iso_datetime(r.get("EXSTDTC"), end=False)
        en = parse_iso_datetime(r.get("EXENDTC") or r.get("EXSTDTC"), end=True)
        u = str(r.get("USUBJID") or "")
        if st[0] and (
            u not in first_ex
            or st[0] < first_ex[u][0]
            or (st[0] == first_ex[u][0] and first_ex[u][1] and not st[1])
        ):
            first_ex[u] = st
        if en[0] and (
            u not in last_ex
            or en[0] > last_ex[u][0]
            or (en[0] == last_ex[u][0] and not last_ex[u][1] and en[1])
        ):
            last_ex[u] = en

    for u, s in by_subj.items():
        s["TRTSDTM"], s["TRTSTMF"] = first_ex.get(u, (None, None))
        s["TRTEDTM"], s["TRTETMF"] = last_ex.get(u, (None, None))
        s["TRTSDT"] = s["TRTSDTM"][:10] if s["TRTSDTM"] else None
        s["TRTEDT"] = s["TRTEDTM"][:10] if s["TRTEDTM"] else None
        d_dur = days_between(s["TRTEDT"], s["TRTSDT"])
        s["TRTDURD"] = d_dur + 1 if d_dur is not None else None

    def last_ds(pred) -> dict[str, dict[str, Any]]:
        best: dict[str, dict[str, Any]] = {}
        for r in ds:
            if pred(r):
                u = str(r.get("USUBJID") or "")
                seq = int(r["DSSEQ"]) if blank_to_none(r.get("DSSEQ")) is not None else -1
                prev = best.get(u)
                prev_seq = int(prev["DSSEQ"]) if prev and blank_to_none(prev.get("DSSEQ")) is not None else -2
                if prev is None or seq > prev_seq:
                    best[u] = r
        return best

    rand = last_ds(lambda r: r.get("DSDECOD") == "RANDOMIZED" and r.get("DSCAT") == "PROTOCOL MILESTONE")
    eot = last_ds(lambda r: r.get("DSCAT") == "DISPOSITION EVENT" and r.get("DSSCAT") == "STUDY TREATMENT")
    eos = last_ds(lambda r: r.get("DSCAT") == "DISPOSITION EVENT" and r.get("DSSCAT") == "STUDY PARTICIPATION")
    death_ds = last_ds(lambda r: r.get("DSDECOD") == "DEATH" and r.get("DSSCAT") == "STUDY PARTICIPATION")

    fatal: dict[str, Any] = {}
    for r in sorted(
        (r for r in ae if r.get("AESDTH") == "Y"),
        key=lambda r: (str(r.get("USUBJID") or ""), str(r.get("AESTDTC") or "")),
    ):
        fatal[str(r.get("USUBJID") or "")] = r.get("AEDECOD")

    for u, s in by_subj.items():
        s["RANDDT"] = parse_iso_date(rand[u].get("DSSTDTC"), impute="first")[0] if u in rand else None
        s["ITTFL"] = "Y" if s["RANDDT"] else "N"
        s["SAFFL"] = "Y" if s["TRTSDT"] else "N"
        if u in eot:
            decod = eot[u].get("DSDECOD")
            s["EOTSTT"] = "COMPLETED" if decod == "COMPLETED" else "DISCONTINUED"
            s["DCTREAS"] = None if decod == "COMPLETED" else decod
        else:
            s["EOTSTT"] = "ONGOING" if s["TRTSDT"] else None
            s["DCTREAS"] = None
        if u in eos:
            decod = eos[u].get("DSDECOD")
            s["EOSSTT"] = "COMPLETED" if decod == "COMPLETED" else "DISCONTINUED"
            s["DCSREAS"] = None if decod == "COMPLETED" else decod
            s["EOSDT"] = parse_iso_date(eos[u].get("DSSTDTC"), impute="first")[0]
        else:
            s["EOSSTT"], s["DCSREAS"], s["EOSDT"] = "ONGOING", None, None
        s["EOSDY"] = study_day(s["EOSDT"], s["TRTSDT"])

        s["DTHDT"], s["DTHDTF"] = parse_iso_date(s["DTHDTC"], impute="first")
        s["DTHADY"] = study_day(s["DTHDT"], s["TRTSDT"])
        if s["DTHFL"] == "Y":
            if u in fatal:
                s["DTHCAUS"], s["DTHCAT"] = fatal[u], "ADVERSE EVENT"
            else:
                term = death_ds[u].get("DSTERM") if u in death_ds else None
                if isinstance(term, str) and term.startswith("DEATH DUE TO "):
                    term = term[len("DEATH DUE TO "):]
                s["DTHCAUS"] = term
                s["DTHCAT"] = (
                    "PROGRESSIVE DISEASE"
                    if isinstance(term, str) and "PROGRESSIVE DISEASE" in term
                    else "OTHER"
                )
        else:
            s["DTHCAUS"] = s["DTHCAT"] = None

        s["LDDTHELD"] = days_between(s["DTHDT"], s["TRTEDT"])
        s["LDDTHGR1"] = (
            None if s["LDDTHELD"] is None
            else (f"<={death_days}" if s["LDDTHELD"] <= death_days else f">{death_days}")
        )
        s["HEIGHTBL"] = None
        s["WEIGHTBL"] = None

    for r in vs:
        s = by_subj.get(str(r.get("USUBJID") or ""))
        if s is not None and r.get("VSBLFL") == "Y" and r.get("VSTESTCD") in ("HEIGHT", "WEIGHT"):
            val = blank_to_none(r.get("VSSTRESN"))
            if val is not None:
                s[f"{r['VSTESTCD']}BL"] = float(val)

    for s in by_subj.values():
        h, w = s["HEIGHTBL"], s["WEIGHTBL"]
        s["BMIBL"] = round_half_away(w / ((h / 100.0) ** 2), digits=1) if h and w else None

    spec_vars = [v["name"] for v in load_adam_spec_raw("ADSL")["variables"]]
    rows = [{col: rec.get(col) for col in spec_vars} for rec in by_subj.values()]
    return DatasetTable(
        name="ADSL",
        columns=spec_vars,
        rows=rows,
        labels=variable_labels_map("ADSL"),
        metadata={"source_sdtm_dir": str(root), "derivation": "qc_adsl"},
    )


def derive_qc_adae(
    sdtm_dir: str | Path,
    adsl: DatasetTable | None = None,
    *,
    window_days: int = 30,
) -> DatasetTable:
    """Independent pure-stdlib SDTM -> ADAE derivation (single-keyed by RECORD_ID)."""
    root = Path(sdtm_dir)
    adsl_tbl = derive_qc_adsl(root) if adsl is None else adsl
    adsl_by_subj = {str(r["USUBJID"]): r for r in adsl_tbl.rows if r.get("USUBJID")}
    ae = _read_sdtm_csv(root / "ae.csv")

    carry = (
        "SUBJID", "SITEID", "AGE", "AGEGR1", "SEX", "RACE", "ETHNIC", "COUNTRY",
        "REGION1", "ARM", "ARMCD", "ACTARM", "ACTARMCD", "TRT01P", "TRT01A",
        "TRTSDTM", "TRTSDT", "TRTEDT", "SAFFL", "ITTFL", "STRATA1", "STRATA2",
        "BMRKR1", "BMRKR2",
    )
    smqs = (
        ("SMQ01", "Severe cutaneous adverse reactions (SMQ)", "BROAD", {"RASH", "PRURITUS"}),
        ("SMQ02", "Drug related hepatic disorders (SMQ)", "NARROW", {"ALANINE AMINOTRANSFERASE INCREASED"}),
    )
    cq_name = "Infections (CQ)"
    cq_terms = {"PNEUMONIA", "URINARY TRACT INFECTION", "SEPSIS"}

    records: list[dict[str, Any]] = []
    for r in ae:
        s: dict[str, Any] = {k: blank_to_none(v) for k, v in r.items() if k != "DOMAIN"}
        s["AESEQ"] = int(r["AESEQ"])
        s["RECORD_ID"] = f"{r['USUBJID']}|{s['AESEQ']}"
        sl = adsl_by_subj.get(str(r.get("USUBJID") or ""), {})
        for c in carry:
            s[c] = sl.get(c)
        s["TRTP"], s["TRTA"] = s["TRT01P"], s["TRT01A"]
        trt = s["TRTSDT"]

        st = blank_to_none(r.get("AESTDTC"))
        if st is None:
            s["ASTDT"], s["ASTDTF"] = None, None
        elif len(st) >= 10:
            s["ASTDT"], s["ASTDTF"] = st[:10], None
        else:
            imp = st + "-01" if len(st) == 7 else st + "-01-01"
            s["ASTDTF"] = "D" if len(st) == 7 else "M"
            if trt and trt[: len(st)] == st and trt > imp:
                imp = trt
            s["ASTDT"] = imp

        en = blank_to_none(r.get("AEENDTC"))
        if en is None:
            s["AENDT"], s["AENDTF"] = None, None
        elif len(en) >= 10:
            s["AENDT"], s["AENDTF"] = en[:10], None
        elif len(en) == 7:
            s["AENDT"], s["AENDTF"] = month_end_iso(int(en[:4]), int(en[5:7])), "D"
        else:
            s["AENDT"], s["AENDTF"] = en[:4] + "-12-31", "M"

        s["ASTDY"] = study_day(s["ASTDT"], trt)
        s["AENDY"] = study_day(s["AENDT"], trt)
        dur = days_between(s["AENDT"], s["ASTDT"])
        s["ADURN"] = dur + 1 if dur is not None else None
        s["ADURU"] = "DAYS" if s["ADURN"] is not None else None

        after_end = days_between(s["ASTDT"], s["TRTEDT"])
        te = bool(
            s["ASTDT"] and trt and s["TRTEDT"]
            and trt <= s["ASTDT"]
            and after_end is not None and after_end <= window_days
        )
        s["TRTEMFL"] = "Y" if te else None
        s["ANL01FL"] = s["TRTEMFL"]

        decod = r.get("AEDECOD")
        for pfx, bname, bscope, bterms in smqs:
            hit = decod in bterms
            s[f"{pfx}NAM"] = bname if hit else None
            s[f"{pfx}SC"] = bscope if hit else None
        s["CQ01NAM"] = cq_name if decod in cq_terms else None
        s["AOCCFL"] = s["AOCCSFL"] = s["AOCCPFL"] = None
        records.append(s)

    teae = sorted(
        (rec for rec in records if rec["TRTEMFL"] == "Y"),
        key=lambda rec: (str(rec["USUBJID"]), rec["ASTDT"] or "9999", rec["AESEQ"]),
    )
    seen_flags: dict[str, set[tuple[Any, ...]]] = {
        "AOCCFL": set(),
        "AOCCSFL": set(),
        "AOCCPFL": set(),
    }
    for rec in teae:
        for flag, key in (
            ("AOCCFL", (rec["USUBJID"],)),
            ("AOCCSFL", (rec["USUBJID"], rec["AEBODSYS"])),
            ("AOCCPFL", (rec["USUBJID"], rec["AEBODSYS"], rec["AEDECOD"])),
        ):
            if key not in seen_flags[flag]:
                seen_flags[flag].add(key)
                rec[flag] = "Y"

    spec_vars = ["RECORD_ID"] + [v["name"] for v in load_adam_spec_raw("ADAE")["variables"]]
    rows = [{col: rec.get(col) for col in spec_vars} for rec in records]
    labels = variable_labels_map("ADAE")
    labels["RECORD_ID"] = "Composite Record Key (USUBJID|AESEQ)"
    return DatasetTable(
        name="ADAE",
        columns=spec_vars,
        rows=rows,
        labels=labels,
        metadata={"source_sdtm_dir": str(root), "derivation": "qc_adae"},
    )


def infer_default_key(baseline: DatasetTable, candidate: DatasetTable) -> str | tuple[str, ...]:
    """Pick a default alignment key for a dataset pair when none is configured.

    * ``RECORD_ID`` when both tables carry it (v1 behaviour, e.g. synthetic ADAE);
    * ADaM BDS datasets (``PARAMCD`` present in both): ``USUBJID + PARAMCD``, plus
      ``AVISIT`` when both tables have it (ADLB/ADVS/ADQS); ``USUBJID + PARAMCD``
      alone suits one-record-per-parameter BDS datasets such as ADTTE;
    * otherwise ``USUBJID`` (v1 behaviour, e.g. ADSL);
    * SDTM-style tables: ``USUBJID + --SEQ`` (e.g. LBSEQ); SUPP-- datasets:
      ``USUBJID + IDVAR + IDVARVAL + QNAM``;
    * tables without ``USUBJID``: the first column unique and never missing on both sides.

    A bundled spec's ``analysis_keys`` (e.g. ADCM: ``USUBJID + CMSEQ``, ADPC:
    ``USUBJID + PARAMCD + AVISIT + ATPT``) takes precedence over the BDS heuristic when
    both tables contain those columns.
    """
    def in_both(col: str) -> bool:
        return col in baseline.columns and col in candidate.columns

    if in_both("RECORD_ID"):
        return "RECORD_ID"
    spec_key = analysis_key(baseline.name or candidate.name or "")
    if spec_key and all(in_both(c) for c in spec_key):
        return spec_key[0] if len(spec_key) == 1 else spec_key
    if in_both("USUBJID") and in_both("PARAMCD"):
        return ("USUBJID", "PARAMCD", "AVISIT") if in_both("AVISIT") else ("USUBJID", "PARAMCD")
    if in_both("USUBJID") and in_both("QNAM"):  # SDTM SUPP-- datasets
        return tuple(c for c in ("USUBJID", "IDVAR", "IDVARVAL", "QNAM") if in_both(c))
    seq = next((c for c in baseline.columns if re.fullmatch(r"[A-Z]{2}SEQ", c) and in_both(c)), None)
    if in_both("USUBJID") and seq:  # SDTM / OCCDS records: USUBJID + --SEQ
        return ("USUBJID", seq)
    if in_both("USUBJID"):
        return "USUBJID"

    def unique(table: DatasetTable, col: str) -> bool:
        values = [row.get(col) for row in table.rows]
        return all(v not in (None, "") for v in values) and len({str(v) for v in values}) == len(values)

    # No subject identifier: the first column that is unique and never missing on both sides.
    for col in baseline.columns:
        if in_both(col) and unique(baseline, col) and unique(candidate, col):
            return col
    return "USUBJID"


def run_parity_check(
    baseline: DatasetTable,
    candidate: DatasetTable,
    *,
    key_column: KeySpec | None = None,
    schema: DatasetSchema | None = None,
    variables: list[str] | None = None,
    abs_tol: float = 1e-9,
    rel_tol: float = 0.0,
    tolerances: Mapping[str, ToleranceSpec] | None = None,
    normalize: bool = True,
    validate_contracts: bool = True,
    ignore_whitespace: bool = False,
    key_columns: Sequence[str] | None = None,
    rules: RuleSet | RulePack | None = None,
    row_filter: str | None = None,
    null_policy: NullPolicy | None = None,
    exclude_columns: Sequence[str] | None = None,
) -> ParityCheckResult:
    """Run contract validation, optional normalization, and a keyed parity diff.

    ``key_column`` may be one column or a composite key such as
    ``("USUBJID", "PARAMCD", "AVISIT")``; ``tolerances`` holds per-column numeric
    overrides (see :func:`diff_workbench.diff_engine.diff_tables`). ``rules`` (YAML rule
    packs, see :mod:`diff_workbench.rules`) are evaluated on the normalized baseline and
    candidate, including baseline-vs-candidate drift rules.

    ``row_filter`` is a rule expression (e.g. ``SAFFL == "Y" and PARAMCD in ("ALT", "CRP")``)
    that limits the comparison and the rules to matching rows on both sides; contracts still
    check the full data. It is skipped, with a note, on datasets lacking its columns.
    ``null_policy`` sets how missing / empty / zero values compare; ``exclude_columns``
    leaves columns out of the comparison (key columns are always compared).
    """
    ds_name = baseline.name or candidate.name
    key_column = resolve_key_argument(key_column, key_columns)
    active_schema = schema
    if active_schema is None and validate_contracts:
        try:
            active_schema = schema_from_adam_spec(ds_name)
        except KeyError:
            active_schema = None

    keep_blank = null_policy is not None and null_policy.empty == "value"
    b_table = normalize_table(baseline, schema=active_schema, blank_as_none=not keep_blank) if normalize else baseline
    c_table = normalize_table(candidate, schema=active_schema, blank_as_none=not keep_blank) if normalize else candidate

    b_contract = validate_table(b_table, active_schema) if (validate_contracts and active_schema) else None
    c_contract = validate_table(c_table, active_schema) if (validate_contracts and active_schema) else None

    pre_notes: list[str] = []
    filter_info: dict[str, Any] | None = None
    if row_filter:
        try:
            expr = compile_expression(row_filter)
        except RulesError as exc:
            raise DiffEngineError(f"Invalid filter condition: {exc}") from None
        missing = [c for c in expr.columns if c not in b_table.columns or c not in c_table.columns]
        filter_info = {"expression": expr.source, "columns": list(expr.columns), "applied": not missing}
        if missing:
            filter_info["reason"] = f"column(s) {', '.join(missing)} not in {ds_name}"
            pre_notes.append(f"Filter not applied: column(s) {', '.join(missing)} not in {ds_name}.")
        else:
            def keep(row: dict[str, Any]) -> bool:
                try:
                    return _truth(expr.evaluate(row)) is True
                except _EvalError as exc:
                    raise DiffEngineError(f"Filter condition {expr.source!r} failed on {ds_name}: {exc}") from None

            filter_info.update(baseline_rows_before=len(b_table), candidate_rows_before=len(c_table))
            b_table, c_table = b_table.filter_rows(keep), c_table.filter_rows(keep)
            filter_info.update(baseline_rows_kept=len(b_table), candidate_rows_kept=len(c_table))
            pre_notes.append(
                f"Filter {expr.source!r} kept {len(b_table)} of {filter_info['baseline_rows_before']} baseline "
                f"and {len(c_table)} of {filter_info['candidate_rows_before']} candidate rows."
            )

    if exclude_columns:
        key_set = set(resolve_key_argument(key_column, None))
        excluded = [c for c in exclude_columns if c not in key_set]
        variables = [c for c in dict.fromkeys(list(b_table.columns) + list(c_table.columns))
                     if c not in excluded] if variables is None else [v for v in variables if v not in excluded]

    diff_res = diff_tables(
        b_table,
        c_table,
        key_column=key_column,
        variables=variables,
        abs_tol=abs_tol,
        rel_tol=rel_tol,
        tolerances=tolerances,
        ignore_whitespace=ignore_whitespace,
        null_policy=null_policy,
    )

    notes: list[str] = list(pre_notes)
    if diff_res.column_order_changed:
        notes.append("Column order differs between baseline and candidate.")
    if diff_res.duplicate_keys_baseline:
        notes.append(
            f"Baseline has {len(diff_res.duplicate_keys_baseline)} duplicate key(s) "
            f"on {diff_res.key_column}."
        )
    if diff_res.duplicate_keys_candidate:
        notes.append(
            f"Candidate has {len(diff_res.duplicate_keys_candidate)} duplicate key(s) "
            f"on {diff_res.key_column}."
        )
    rules_report = None
    if rules is not None:
        rules_report = evaluate_rules(
            rules,
            {ds_name: c_table},
            baseline={ds_name: b_table},
            key_columns={ds_name: list(diff_res.key_columns)},
        ).for_dataset(ds_name.upper())
        for finding in rules_report.findings:
            finding.dataset = ds_name
        if rules_report.violations:
            notes.append(f"{len(rules_report.violations)} rule violation(s).")
    if diff_res.unused_tolerance_columns:
        notes.append(
            "Tolerance configured for column(s) not present in either dataset: "
            + ", ".join(diff_res.unused_tolerance_columns)
            + "."
        )

    contract_failed = (
        (b_contract is not None and b_contract.verdict == "FAIL")
        or (c_contract is not None and c_contract.verdict == "FAIL")
    )
    contract_warned = (
        (b_contract is not None and b_contract.verdict == "WARN")
        or (c_contract is not None and c_contract.verdict == "WARN")
    )

    rules_verdict = rules_report.verdict if rules_report is not None else "PASS"
    if diff_res.verdict == "FAIL" or contract_failed or rules_verdict == "FAIL":
        verdict = "FAIL"
    elif contract_warned or len(notes) > len(pre_notes) or rules_verdict == "WARN":  # filter notes are info
        verdict = "WARN"
    else:
        verdict = "PASS"

    settings = {
        "key_columns": list(diff_res.key_columns),
        "abs_tol": abs_tol,
        "rel_tol": rel_tol,
        "column_tolerances": dict(diff_res.column_tolerances),
        "row_filter": filter_info,
        "null_policy": null_policy.to_dict() if null_policy is not None else None,
        "excluded_columns": [c for c in (exclude_columns or []) if c not in diff_res.key_columns],
        "normalized": normalize,
        "contracts_validated": bool(validate_contracts and active_schema),
        "rule_packs": list(rules_report.packs) if rules_report is not None else [],
    }
    return ParityCheckResult(
        dataset=ds_name,
        verdict=verdict,
        diff=diff_res,
        baseline_contract=b_contract,
        candidate_contract=c_contract,
        notes=notes,
        rules=rules_report,
        settings=settings,
    )


def run_bundle_parity(
    baseline_datasets: dict[str, DatasetTable],
    candidate_datasets: dict[str, DatasetTable],
    *,
    title: str = "ADaM Dataset Parity Report",
    key_columns: dict[str, KeySpec] | None = None,
    schemas: dict[str, DatasetSchema] | None = None,
    abs_tol: float = 1e-9,
    rel_tol: float = 0.0,
    tolerances: Mapping[str, ToleranceSpec] | None = None,
    normalize: bool = True,
    validate_contracts: bool = True,
    require_all_contract_datasets: bool = False,
    metadata: dict[str, Any] | None = None,
    default_key: KeySpec | None = None,
    rules: RuleSet | RulePack | None = None,
    dataset_tolerances: Mapping[str, Mapping[str, ToleranceSpec]] | None = None,
    row_filter: str | None = None,
    null_policy: NullPolicy | None = None,
    exclude_columns: Sequence[str] | None = None,
    contract: Mapping[str, list[str]] | None = None,
    check_defaults: bool = True,
) -> ParityReport:
    """Run multi-dataset parity checks across two aligned dataset bundles.

    ``key_columns`` maps dataset name to a single or composite key; unmapped datasets
    use ``default_key`` when given, otherwise :func:`infer_default_key`. ``tolerances`` (per-column numeric overrides) apply to
    every dataset that contains the column; a column found in no dataset is reported in
    ``metadata["unused_tolerance_columns"]`` and makes the bundle verdict at least WARN.
    ``dataset_tolerances`` (``{"ADTTE": {"AVAL": {...}}}``) override them per dataset - useful
    when the same column (e.g. AVAL) has different units across datasets.
    ``contract`` / ``check_defaults`` are passed to :func:`validate_adam` for the bundle-level
    contract check (e.g. ``{name: [] for name in datasets}`` for inputs that do not follow
    Zeal's ADaM contract, such as Lumen stories).
    """
    key_map = {name: normalize_key_columns(spec) for name, spec in (key_columns or {}).items()}
    fallback_key = normalize_key_columns(default_key) if default_key is not None else None
    tol_map = dict(tolerances or {})
    ds_tol_map = {k.upper(): dict(v) for k, v in (dataset_tolerances or {}).items()}
    all_names = sorted(set(baseline_datasets) & set(candidate_datasets))

    b_bundle_contract: ContractReport | None = None
    c_bundle_contract: ContractReport | None = None
    if validate_contracts:
        b_bundle_contract = validate_adam(
            baseline_datasets,
            contract=dict(contract) if contract is not None else None,
            schemas=schemas,
            require_all=require_all_contract_datasets,
            check_defaults=check_defaults,
        )
        c_bundle_contract = validate_adam(
            candidate_datasets,
            contract=dict(contract) if contract is not None else None,
            schemas=schemas,
            require_all=require_all_contract_datasets,
            check_defaults=check_defaults,
        )

    results: dict[str, ParityCheckResult] = {}
    for ds_name in all_names:
        b_tbl = baseline_datasets[ds_name]
        c_tbl = candidate_datasets[ds_name]
        kcol = key_map.get(ds_name) or fallback_key or infer_default_key(b_tbl, c_tbl)
        present = set(b_tbl.columns) | set(c_tbl.columns)
        results[ds_name] = run_parity_check(
            b_tbl,
            c_tbl,
            key_column=kcol,
            schema=(schemas or {}).get(ds_name),
            abs_tol=abs_tol,
            rel_tol=rel_tol,
            tolerances={
                **{c: t for c, t in tol_map.items() if c in present},
                **ds_tol_map.get(ds_name.upper(), {}),
            },
            normalize=normalize,
            validate_contracts=validate_contracts,
            rules=rules,
            row_filter=row_filter,
            null_policy=null_policy,
            exclude_columns=exclude_columns,
        )

    bundle_cols: set[str] = set()
    for tbl in list(baseline_datasets.values()) + list(candidate_datasets.values()):
        bundle_cols.update(tbl.columns)
    unused_tols = sorted(c for c in tol_map if c not in bundle_cols)

    only_base_ds = sorted(set(baseline_datasets) - set(candidate_datasets))
    only_cand_ds = sorted(set(candidate_datasets) - set(baseline_datasets))

    any_fail = (
        any(r.verdict == "FAIL" for r in results.values())
        or bool(only_base_ds)
        or bool(only_cand_ds)
        or (b_bundle_contract is not None and b_bundle_contract.verdict == "FAIL")
        or (c_bundle_contract is not None and c_bundle_contract.verdict == "FAIL")
    )
    any_warn = (
        bool(unused_tols)
        or any(r.verdict == "WARN" for r in results.values())
        or (b_bundle_contract is not None and b_bundle_contract.verdict == "WARN")
        or (c_bundle_contract is not None and c_bundle_contract.verdict == "WARN")
    )
    verdict = "FAIL" if any_fail else ("WARN" if any_warn else "PASS")

    meta = dict(metadata or {})
    if only_base_ds:
        meta["datasets_only_baseline"] = only_base_ds
    if only_cand_ds:
        meta["datasets_only_candidate"] = only_cand_ds
    if unused_tols:
        meta["unused_tolerance_columns"] = unused_tols
    if rules is not None:
        ruleset = rules if isinstance(rules, RuleSet) else RuleSet(packs=(rules,))
        meta["rule_packs"] = ruleset.names
        absent = sorted({
            ds for rule in ruleset.rules for ds in (rule.datasets or ())
            if ds not in {n.upper() for n in all_names}
        })
        if absent:
            meta["rule_datasets_not_compared"] = absent

    return ParityReport(
        title=title,
        verdict=verdict,
        generated_at=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        datasets=results,
        baseline_contract=b_bundle_contract,
        candidate_contract=c_bundle_contract,
        metadata=meta,
    )


def format_diff_report(diff: DatasetDiffResult) -> str:
    """Format a PROC COMPARE-style plain-text summary for one DatasetDiffResult."""
    equal_vars = sum(1 for v in diff.by_variable.values() if v.status == "equal")
    lines = [
        f"Parity compare [{diff.dataset}] (key={diff.key_column}): {diff.verdict}",
        (
            f"  records   baseline {diff.baseline_rows}, candidate {diff.candidate_rows}, "
            f"matched {diff.matched_rows} (unchanged {diff.unchanged_rows}, changed {diff.changed_rows}, "
            f"added {len(diff.added_keys)}, removed {len(diff.removed_keys)})"
        ),
        (
            f"  variables {equal_vars} of {len(diff.by_variable)} equal; "
            f"{diff.values_compared:,} values compared; {diff.total_cell_diffs:,} cell diffs"
        ),
    ]
    if diff.column_tolerances or diff.rel_tol:
        overrides = "; ".join(
            f"{col} abs={tol['abs_tol']:g} rel={tol['rel_tol']:g}"
            for col, tol in diff.column_tolerances.items()
        )
        lines.append(
            f"  tolerance default abs={diff.abs_tol:g} rel={diff.rel_tol:g}"
            + (f"; {overrides}" if overrides else "")
            + f" ({diff.values_within_tolerance:,} values equal within tolerance)"
        )
    if diff.unused_tolerance_columns:
        lines.append(f"  unused tolerance columns: {', '.join(diff.unused_tolerance_columns)}")
    if diff.duplicate_keys_baseline:
        lines.append(f"  duplicate baseline keys:  {', '.join(diff.duplicate_keys_baseline[:10])}")
    if diff.duplicate_keys_candidate:
        lines.append(f"  duplicate candidate keys: {', '.join(diff.duplicate_keys_candidate[:10])}")
    if diff.removed_keys:
        lines.append(f"  removed keys: {', '.join(diff.removed_keys[:10])}")
    if diff.added_keys:
        lines.append(f"  added keys:   {', '.join(diff.added_keys[:10])}")
    for col, summary in diff.by_variable.items():
        if summary.status != "equal":
            sample_str = json.dumps(summary.examples[:2], default=str) if summary.examples else ""
            lines.append(
                f"  {col}: {summary.status} ({summary.diff_count} diffs) {sample_str}".rstrip()
            )
    return "\n".join(lines)


def format_parity_report(report: ParityReport) -> str:
    """Format a complete multi-dataset ParityReport as plain text."""
    metrics = report.summary_metrics()
    lines = [
        f"{report.title} — Verdict: {report.verdict}",
        (
            f"Datasets: {metrics['dataset_count']} ({metrics['passing_datasets']} PASS, "
            f"{metrics['failing_datasets']} non-PASS) | "
            f"Values compared: {metrics['total_values_compared']:,} | "
            f"Cell diffs: {metrics['total_cell_diffs']:,}"
        ),
    ]
    for ds_name, res in report.datasets.items():
        lines.append("")
        lines.append(format_diff_report(res.diff))
        if res.rules is not None:
            lines.append(format_rules_report(res.rules))
        if res.candidate_contract and res.candidate_contract.errors:
            lines.append(f"  contract errors ({ds_name}): {len(res.candidate_contract.errors)}")
            for err in res.candidate_contract.errors[:3]:
                lines.append(f"    - {err.message}")
    return "\n".join(lines)
