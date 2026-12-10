# SPDX-License-Identifier: MIT
"""A Zeal block graph as a standalone SAS program (Base SAS, one macro per block).

The static macros live in ``zeal_lib.sas``; this module generates what is data
driven: variable lists, controlled-terminology checks, code lists, unit
conversions, the ADaM finalize checks, and one mapping / validation macro per
declarative SDTM domain (``zeal_sdtm.sdtm_domains``). Literal block arguments are
passed as small argument datasets (``_ZL_A<n>``: ARG, KEY, VALUE) so free text
never goes through macro quoting.
"""
from __future__ import annotations

import re
from typing import Any

from .. import __version__
from ..compiler import plan
from .common import adam_spec, closure, input_file, library, raw_columns, sdtm_spec

LIB = "zeal_lib.sas"
MARKER = "/* @zeal"

#: macros that take an ARGS= dataset (blocks with literal arguments)
WITH_ARGS = {
    "sdtm.dm_from_raw", "adam.adsl_from_dm", "adam.merge_supp", "adam.derive_death", "adam.derive_age_group",
    "adam.derive_region", "adam.finalize", "adam.merge_adsl", "adam.keep_population", "adam.derive_trtemfl",
    "adam.derive_anl01fl", "adam.derive_smq", "adam.derive_cq",
    "sdtm.derive_seq", "sdtm.derive_dy", "adam.derive_dtm", "tlg.demographics", "tlg.ae_incidence",
}


def sas_fn(fn: str) -> str:
    return fn.replace(".", "_")


def q(s: Any) -> str:
    """A SAS single-quoted literal (no macro resolution inside)."""
    return "'" + str(s).replace("'", "''") + "'"


def qlist(values: list[Any]) -> str:
    return ", ".join(q(v) for v in values)


def _value_text(v: Any) -> str:
    if v is True:
        return "TRUE"
    if v is False:
        return "FALSE"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _args_dataset(name: str, args: list[Any]) -> list[str]:
    lines = [f"data {name};", "  length arg $32 key $200 value $200;"]
    for a in args:
        v = a.value
        if isinstance(v, dict):
            rows = [(k, x) for k, x in v.items()]
        elif isinstance(v, (list, tuple)):
            rows = [("", x) for x in v]
        else:
            rows = [("", v)]
        for k, x in rows:
            lines.append(f"  arg = {q(a.formal)}; key = {q(k)}; value = {q(_value_text(x))}; output;")
    lines.append("run;")
    return lines


# ---- generated definitions ------------------------------------------------------------------

def _let(name: str, values: list[str]) -> str:
    return f"%let {name} = {' '.join(values)};"


def _ct_macro(domain: str, ct: dict[str, list[str]]) -> str:
    lines = [f"%macro zl_ct_{domain.lower()}(data=);"]
    for col, allowed in ct.items():
        vals = [v for v in allowed if v != ""]
        if not vals:
            continue
        lines.append(
            f"  %if %zl_hasvar(&data, {col}) %then %zl_if(data=&data, "
            f"where=%str(not missing({col}) and {col} not in ({qlist(vals)})), text={col} outside controlled terminology);"
        )
    lines.append(f"%mend zl_ct_{domain.lower()};")
    return "\n".join(lines)


def _unit_functions() -> str:
    from ..sdtm import _SEV_MAP, _UNIT_MAP
    from ..sdtm_domains import UNITS

    def fn(name: str, mapping: dict[str, str], keep_upper: bool) -> list[str]:
        out = [f"  function {name}(s $) $ 200;", "    length u r $200;", "    u = upcase(strip(s));",
               "    if u = '' then return ('');", f"    r = {'u' if keep_upper else 'strip(s)'};", "    select (u);"]
        for k, v in mapping.items():
            if not k.isascii():
                continue
            out.append(f"      when ({q(k)}) r = {q(v)};")
        out += ["      otherwise;", "    end;", "    return (r);", "  endsub;"]
        return out

    lines = ["proc fcmp outlib=work.zl_funcs.zeal_gen;"]
    lines += fn("zl_unit", _UNIT_MAP, False)
    lines += fn("zl_unit_all", UNITS, False)
    lines += fn("zl_sev", _SEV_MAP, True)
    lines += ["run;"]
    return "\n".join(lines)


def _lb_macros() -> str:
    from ..sdtm import LB_CONVERSIONS, LB_TESTS

    conv = ["%macro zl_lb_conversions;", "  select (catx('|', LBTESTCD, LBORRESU));"]
    for (t, u), (su, fac, dec) in LB_CONVERSIONS.items():
        conv.append(f"    when ({q(f'{t}|{u}')}) do; _zunit = {q(su)}; _zfac = {fac!r}; _zdec = {dec}; end;")
    conv += ["    otherwise;", "  end;", "%mend zl_lb_conversions;"]
    tests = ["%macro zl_lb_tests;", "  if LBTEST = '' or LBCAT = '' then select (LBTESTCD);"]
    for t, (name, cat) in LB_TESTS.items():
        tests.append(f"    when ({q(t)}) do; if LBTEST = '' then LBTEST = {q(name)}; if LBCAT = '' then LBCAT = {q(cat)}; end;")
    tests += ["    otherwise;", "  end;", "%mend zl_lb_tests;"]
    return "\n".join(conv + tests)


def _qnam_macros() -> str:
    meta = sdtm_spec()["domains"]["SUPPDM"].get("qnams", {})
    a = ["%macro zl_qnam_meta;", "  select (QNAM);"]
    b = ["%macro zl_qnam_spec;", "  select (QNAM);"]
    for name, m in meta.items():
        up = " QVAL = upcase(QVAL);" if m.get("type") == "text" else ""
        a.append(f"    when ({q(name)}) do; QLABEL = {q(m['label'])}; QORIG = {q(m.get('origin', ''))};{up} end;")
        b.append(
            f"    when ({q(name)}) do; _zlabel = {q(m['label'])}; _zorig = {q(m.get('origin', ''))}; "
            f"_ztype = {q(m.get('type', ''))}; _zvalues = {q('|'.join(m.get('values', [])))}; end;"
        )
    a += ["    otherwise;", "  end;", "%mend zl_qnam_meta;"]
    b += ["    otherwise;", "  end;", "%mend zl_qnam_spec;"]
    return "\n".join(a + b)


def _adam_macro(ds: str) -> str:
    spec = adam_spec(ds)
    lines = [f"%macro zl_adam_{ds}(data=, out=);", "  %local zl_p;", "  %let zl_p = ;", "  data _zl_f; set &data; run;"]
    for v in spec["variables"]:
        n, t = v["name"], v["type"]
        if t == "date":
            lines.append(
                f"  %if %zl_vartype(_zl_f, {n}) = C %then %do; data _zl_f; set _zl_f(rename=({n}=_zc)); "
                f"{n} = zl_pdate(_zc, 'none'); drop _zc; run; %end;"
            )
        elif t == "datetime":
            lines.append(
                f"  %if %zl_vartype(_zl_f, {n}) = C %then %do; data _zl_f; set _zl_f(rename=({n}=_zc)); "
                f"{n} = zl_pdtm(_zc, 'first', 'none'); drop _zc; run; %end;"
            )
        elif t in ("integer", "float"):
            lines.append(f"  %zl_tonum(data=_zl_f, var={n});")
    for v in spec["variables"]:
        n = v["name"]
        if v["type"] == "integer":
            lines.append(f"  %zl_if(data=_zl_f, where=%str(not missing({n}) and {n} ne int({n})), text={n} is not whole numbers);")
        if v.get("codelist"):
            lines.append(
                f"  %zl_if(data=_zl_f, where=%str(not missing({n}) and {n} not in ({qlist(v['codelist'])})), "
                f"text={n} has values outside its codelist);"
            )
        if v["core"] == "Req":
            lines.append(f"  %zl_if(data=_zl_f, where=%str(missing({n})), text={n} is required but missing);")
    fmt_d = [v["name"] for v in spec["variables"] if v["type"] == "date"]
    fmt_t = [v["name"] for v in spec["variables"] if v["type"] == "datetime"]
    lines += [
        "  %zl_raise;",
        "  data _zl_f;",
        "    set _zl_f;",
        *([f"    format {' '.join(fmt_d)} yymmdd10.;"] if fmt_d else []),
        *([f"    format {' '.join(fmt_t)} e8601dt19.;"] if fmt_t else []),
        "  run;",
        f"  %zl_keep(data=_zl_f, out=&out, vars=&zl_adam_vars_{ds});",
        f"%mend zl_adam_{ds};",
    ]
    return "\n".join(lines)


def _regions_data() -> str:
    from ..adam import REGIONS

    rows = [f"  key = {q(k)}; value = {q(v)}; output;" for k, v in REGIONS.items()]
    return "\n".join(["data _zl_regions;", "  length key value $200;", *rows, "run;"])


# ---- declarative SDTM domains ---------------------------------------------------------------

def _numeric_vars(spec: Any) -> set[str]:
    p = spec.domain
    out = {f"{p}SEQ", f"{p}STRESN", "VISITDY", "VISITNUM"}
    out |= {dy for _, dy in spec.study_days}
    out |= {f.var for f in spec.fields if f.kind == "num"}
    return {v for v in out if v in spec.variables}


def _field_code(f: Any) -> list[str]:
    v, r = f.var, f.raw
    if f.kind == "const":
        return [f"  {v} = {f.value!r};" if isinstance(f.value, (int, float)) else f"  {v} = {q(f.value)};"]
    if f.kind == "text":
        return [f"  {v} = strip({r});"]
    if f.kind == "upper":
        return [f"  {v} = upcase(strip({r}));"]
    if f.kind == "yn":
        return [f"  {v} = zl_yn({r}, 1);"]
    if f.kind == "iso":
        return [f"  {v} = zl_iso({r});"]
    if f.kind == "sev":
        return [f"  {v} = zl_sev({r});"]
    if f.kind == "unit":
        return [f"  {v} = zl_unit_all({r});"]
    if f.kind == "num":
        return [f"  {v} = zl_num({r});", f"  if strip({r}) ne '' and missing({v}) then _zbad = 1;"]
    if f.kind == "code":
        groups: dict[str, list[str]] = {}
        for k, val in (f.codes or {}).items():
            groups.setdefault(val, []).append(k)
        out = [f"  select (upcase(strip({r})));"]
        for val, keys in groups.items():
            out.append(f"    when ({qlist(keys)}) {v} = {q(val)};")
        out += ["    when ('') " + f"{v} = '';", f"    otherwise do; {v} = upcase(strip({r})); _zunc = 1; end;", "  end;"]
        return out
    raise ValueError(f"unknown field kind {f.kind!r}")


def _findings_code(spec: Any) -> list[str]:
    p, fi = spec.domain, spec.findings
    vars_ = set(spec.variables)
    has_u, has_n, has_su = f"{p}ORRESU" in vars_, f"{p}STRESN" in vars_, f"{p}STRESU" in vars_
    out: list[str] = []
    if fi.not_done:
        out += [f"  if zl_yn({fi.not_done}, 0) = 'Y' then do;", f"    {p}STAT = 'NOT DONE';"]
        if fi.reason:
            out.append(f"    {p}REASND = strip({fi.reason});")
        if has_u:
            out.append(f"    if {p}ORRES = '' then {p}ORRESU = '';")
        out.append("  end;")
    unit = f"{p}ORRESU" if has_u else "''"
    out += [f"  if {p}ORRES ne '' then do;", "    _zunit = ''; _zfac = .; _zdec = .; _zoff = .;"]
    if fi.conversions and has_u:
        out.append(f"    select (catx('|', {p}TESTCD, {unit}));")
        for (t, u), (su, fac, dec, off) in fi.conversions.items():
            out.append(f"      when ({q(f'{t}|{u}')}) do; _zunit = {q(su)}; _zfac = {fac!r}; _zdec = {dec}; _zoff = {off!r}; end;")
        out += ["      otherwise;", "    end;"]
    out += [
        "    if _zunit ne '' then do;",
        f"      if zl_isnum({p}ORRES) then do;",
        f"        _zv = zl_round((zl_num({p}ORRES) + _zoff) * _zfac, _zdec);",
        f"        {p}STRESC = zl_fmtnum(_zv);" + (f" {p}STRESN = _zv;" if has_n else "") + (f" {p}STRESU = _zunit;" if has_su else ""),
        "      end;",
        f"      else if prxmatch('/^\\s*(<=|>=|<|>)\\s*[-+]?\\d+(\\.\\d+)?\\s*$/', trim({p}ORRES)) then do;",
        "        _zrx = prxparse('/^\\s*(<=|>=|<|>)\\s*([-+]?\\d+(\\.\\d+)?)\\s*$/');",
        f"        if prxmatch(_zrx, trim({p}ORRES)) then {p}STRESC = cats(prxposn(_zrx, 1, trim({p}ORRES)), "
        f"zl_fmtnum(zl_round((input(prxposn(_zrx, 2, trim({p}ORRES)), best32.) + _zoff) * _zfac, _zdec)));",
        "        call prxfree(_zrx);" + (f" {p}STRESU = _zunit;" if has_su else ""),
        "      end;",
        f"      else {p}STRESC = upcase({p}ORRES);",
        "    end;",
        "    else do;",
        "      _zcode = ''; _zcnum = .; _zhas = 0;",
    ]
    specific = {k: v for k, v in fi.result_codes.items() if k != "*"}
    if specific:
        out.append(f"      select ({p}TESTCD);")
        for t, codes in specific.items():
            out.append(f"        when ({q(t)}) do; _zhas = 1; select (upcase({p}ORRES));")
            for k, val in codes.items():
                num = f" _zcnum = {val!r};" if isinstance(val, (int, float)) and not isinstance(val, bool) else ""
                out.append(f"          when ({q(k)}) do; _zcode = {q(_value_text(val))};{num} end;")
            out.append("          otherwise; end; end;")
        out += ["        otherwise;", "      end;"]
    if "*" in fi.result_codes:
        out.append(f"      if not _zhas then select (upcase({p}ORRES));")
        for k, val in fi.result_codes["*"].items():
            num = f" _zcnum = {val!r};" if isinstance(val, (int, float)) and not isinstance(val, bool) else ""
            out.append(f"        when ({q(k)}) do; _zcode = {q(_value_text(val))};{num} end;")
        out += ["        otherwise;", "      end;"]
    out += [
        f"      if _zcode ne '' then do; {p}STRESC = _zcode;" + (f" {p}STRESN = _zcnum;" if has_n else "") + " end;",
        *([f"      else if {unit} ne '' then do; {p}STRESC = {p}ORRES; _znoconv = 1; end;"] if has_u else []),
        f"      else if zl_isnum({p}ORRES) then do; _zv = zl_num({p}ORRES); {p}STRESC = zl_fmtnum(_zv);"
        + (f" {p}STRESN = _zv;" if has_n else "") + " end;",
        f"      else {p}STRESC = upcase({p}ORRES);",
        "    end;",
        "  end;",
    ]
    return out


#: domain-specific rules of the row hooks (zeal_sdtm.sdtm_domains), as DATA step statements
def _hook_code(spec: Any) -> list[str]:
    from ..sdtm_domains import DS_DECODE, SC_TESTS, VISIT_PLAN

    d = spec.domain
    if d == "DS":
        groups: dict[str, list[str]] = {}
        for k, v in DS_DECODE.items():
            groups.setdefault(v, []).append(k)
        out = ["  length _zt $200;", "  _zt = upcase(DSTERM);", "  select (_zt);"]
        out += [f"    when ({qlist(keys)}) DSDECOD = {q(v)};" for v, keys in groups.items()]
        out += [
            "    otherwise do;",
            "      if substr(_zt, 1, 12) = 'DEATH DUE TO' then DSDECOD = 'DEATH';",
            "      else if substr(_zt, 1, 14) = 'SCREEN FAILURE' then DSDECOD = 'SCREEN FAILURE';",
            "      else do; DSDECOD = _zt; if _zt ne '' then _zunc = 1; end;",
            "    end;",
            "  end;",
            "  if DSCAT = 'PROTOCOL MILESTONE' or DSDECOD = 'SCREEN FAILURE' or _zrfst = '' then EPOCH = 'SCREENING';",
            "  else if DSSCAT = 'STUDY TREATMENT' then EPOCH = 'TREATMENT';",
            "  else EPOCH = 'FOLLOW-UP';",
        ]
        return out
    if d == "MH":
        return ["  if zl_yn(ONGOING, 1) = 'Y' then do; MHENRTPT = 'ONGOING'; MHENTPT = 'SCREENING'; end;"]
    if d == "CM":
        return ["  if zl_yn(ONGOING, 1) = 'Y' then do; CMENRTPT = 'ONGOING'; CMENTPT = 'END OF STUDY'; end;"]
    if d == "CE":
        return ["  if CEPRESP ne 'Y' then do; CEPRESP = ''; CEOCCUR = ''; end;"]
    if d == "PE":
        return [
            "  length _zs $200;",
            "  _zs = upcase(strip(RESULT));",
            "  if PESTAT = 'NOT DONE' then do; PEORRES = ''; PESTRESC = ''; PECLSIG = ''; end;",
            "  else if _zs = 'NORMAL' then do; PEORRES = 'NORMAL'; PESTRESC = 'NORMAL'; PECLSIG = ''; end;",
            "  else if _zs = 'ABNORMAL' then do;",
            "    PEORRES = coalescec(strip(FINDING), 'ABNORMAL'); PESTRESC = 'ABNORMAL'; PECLSIG = zl_yn(CLIN_SIG, 1);",
            "  end;",
            "  else if _zs ne '' then do; PEORRES = _zs; PESTRESC = _zs; end;",
        ]
    if d == "SC":
        out = ["  select (SCTESTCD);"]
        out += [f"    when ({q(k)}) SCTEST = {q(v)};" for k, v in SC_TESTS.items()]
        out += ["    otherwise;", "  end;"]
        return out
    if d == "IE":
        return [
            "  if not ((IECAT = 'INCLUSION' and IEORRES = 'N') or (IECAT = 'EXCLUSION' and IEORRES = 'Y')) then delete;",
            "  IESTRESC = IEORRES;",
        ]
    if d == "SV":
        out = [
            "  SVENDTC = SVSTDTC;",
            "  if zl_yn(UNSCHEDULED, 1) = 'Y' then do; VISITDY = .; SVUPDES = strip(VISIT_REASON); end;",
            "  else if not missing(VISITNUM) and VISITNUM = int(VISITNUM) then select (VISITNUM);",
        ]
        out += [f"    when ({k}) VISITDY = {v};" for k, v in VISIT_PLAN.items()]
        out += ["    otherwise VISITDY = .;", "  end;"]
        return out
    return []


def _qs_totals_code() -> list[str]:
    from ..sdtm_domains import PHQ9_ITEMS, PHQ9_TOTAL

    items = qlist(list(PHQ9_ITEMS))
    return [
        "  /* derived PHQ-9 total (QSDRVFL = Y) per subject and visit with all nine items scored */",
        "  proc sql;",
        "    create table _zl_qt as",
        "      select STUDYID, USUBJID, VISITNUM, count(distinct QSTESTCD) as _zni, nmiss(QSSTRESN) as _znm,",
        "             sum(QSSTRESN) as _zsum, min(_zmrow) as _zfirst",
        f"      from _zl_m where QSCAT = 'PHQ-9' and QSTESTCD in ({items})",
        "      group by STUDYID, USUBJID, VISITNUM;",
        "    create table _zl_qt2 as",
        "      select m.*, t._zsum from _zl_m as m inner join _zl_qt as t on m._zmrow = t._zfirst",
        f"      where t._zni = {len(PHQ9_ITEMS)} and t._znm = 0;",
        "  quit;",
        "  data _zl_qt2;",
        "    set _zl_qt2;",
        "    array _zcv _character_;",
        "    do over _zcv; _zcv = ''; end;",
        "    array _znv _numeric_;",
        "    _zkeepv = VISITNUM; _zkeeps = _zsum; _zkeepr = _zmrow;",
        "    do over _znv; _znv = .; end;",
        "    VISITNUM = _zkeepv; _zsum = _zkeeps; _zmrow = _zkeepr + 0.5;",
        "    drop _zkeepv _zkeeps _zkeepr;",
        "  run;",
        "  proc sql;",
        "    create table _zl_qt3 as",
        "      select t.*, m.STUDYID as _s, m.USUBJID as _u, m.VISIT as _v, m.QSDTC as _d, m._zrfst as _r1, m._zrfen as _r2",
        "      from _zl_qt2 as t inner join _zl_m as m on m._zmrow = t._zmrow - 0.5;",
        "  quit;",
        "  data _zl_qt3;",
        "    set _zl_qt3;",
        "    STUDYID = _s; USUBJID = _u; VISIT = _v; QSDTC = _d; _zrfst = _r1; _zrfen = _r2;",
        f"    DOMAIN = 'QS'; QSTESTCD = {q(PHQ9_TOTAL[0])}; QSTEST = {q(PHQ9_TOTAL[1])}; QSCAT = 'PHQ-9';",
        "    QSSTRESN = _zsum; QSORRES = zl_fmtnum(_zsum); QSSTRESC = QSORRES; QSDRVFL = 'Y';",
        "    drop _s _u _v _d _r1 _r2 _zsum;",
        "  run;",
        "  data _zl_m; set _zl_m _zl_qt3; run;",
    ]


def _check_code(spec: Any) -> list[str]:
    """Domain validation rules (checks) as %ZL_IF calls on &DATA / the flag dataset _ZL_V."""
    from ..sdtm_domains import PHQ9_TOTAL

    d = spec.domain
    if d == "DS":
        return [
            "  %zl_if(data=&data, where=%str(DSCAT = 'DISPOSITION EVENT' and missing(DSSCAT)), text=DSSCAT is missing for DISPOSITION EVENT record(s));",
            "  %zl_dups(data=%str(&data(where=(DSCAT = 'DISPOSITION EVENT' and not missing(DSSCAT)))), keys=USUBJID DSSCAT, what=DS disposition events);",
            "  %zl_dups(data=%str(&data(where=(DSDECOD = 'RANDOMIZED'))), keys=USUBJID, what=DS RANDOMIZED records);",
        ]
    if d == "CE":
        return [
            "  %zl_if(data=&data, where=%str(CEPRESP ne 'Y' and not missing(CEOCCUR)), text=CEOCCUR is filled for records that are not pre-specified);",
            "  %zl_if(data=&data, where=%str(CEPRESP = 'Y' and missing(CEOCCUR)), text=CEOCCUR is missing for pre-specified record(s));",
            "  %zl_if(data=&data, where=%str(CEOCCUR = 'N' and (not missing(CESEV) or not missing(CESTDTC))), text=records with CEOCCUR N have a severity or start date);",
        ]
    if d == "SU":
        return [
            "  %zl_if(data=&data, where=%str(SUNCF = 'NEVER' and (not missing(SUDOSE) or not missing(SUSTDTC))), text=NEVER record(s) have a dose or start date);",
            "  %zl_if(data=&data, where=%str(SUNCF = 'CURRENT' and not missing(SUENDTC)), text=CURRENT record(s) have an end date);",
        ]
    if d == "PE":
        return [
            "  %zl_if(data=&data, where=%str(PESTRESC = 'ABNORMAL' and missing(PECLSIG)), text=PECLSIG is missing for ABNORMAL finding(s));",
            "  %zl_if(data=&data, where=%str(PESTRESC = 'NORMAL' and not missing(PECLSIG)), text=PECLSIG is filled for NORMAL finding(s));",
        ]
    if d == "QS":
        return [
            "  proc sql;",
            "    create table _zl_qc as select USUBJID, _zvis, sum(case when QSTESTCD ne "
            f"{q(PHQ9_TOTAL[0])} then _zsn else 0 end) as _zit, max(case when QSTESTCD = {q(PHQ9_TOTAL[0])} then _zsn else . end) as _ztot,",
            f"           sum(QSTESTCD = {q(PHQ9_TOTAL[0])}) as _zhast",
            "      from _zl_v group by USUBJID, _zvis;",
            "  quit;",
            "  %zl_if(data=_zl_qc, where=%str(_zhast > 0 and (missing(_ztot) or abs(_ztot - _zit) > 1e-9)), text=PHQ-9 total does not equal the sum of its items);",
            f"  %zl_if(data=&data, where=%str((QSTESTCD = {q(PHQ9_TOTAL[0])} and QSDRVFL ne 'Y') or (QSTESTCD ne {q(PHQ9_TOTAL[0])} and QSDRVFL = 'Y')), text=QSDRVFL must be Y exactly on derived totals);",
        ]
    if d == "SC":
        return ["  %zl_dups(data=&data, keys=USUBJID SCTESTCD, what=SC (subject and SCTESTCD));"]
    if d == "IE":
        return ["  %zl_if(data=&data, where=%str(not ((IECAT = 'INCLUSION' and IEORRES = 'N') or (IECAT = 'EXCLUSION' and IEORRES = 'Y'))), text=records are not exceptions);"]
    if d == "SV":
        return ["  %zl_if(data=_zl_v, where=%str(not missing(_zvis) and _zvis ne int(_zvis) and missing(SVUPDES)), text=SVUPDES is missing for unscheduled visit(s));"]
    return []


def _domain_macros(spec: Any) -> str:
    p, lo = spec.domain, spec.domain.lower()
    s = sdtm_spec()["domains"][p]
    numeric = _numeric_vars(spec)
    dmvars = [v for v in spec.dm_reads if v not in ("STUDYID", "USUBJID", "SITEID", "SUBJID")]
    char_vars = [v for v in spec.variables if v not in numeric and v not in ("STUDYID", "USUBJID")]
    L: list[str] = [f"%macro sdtm_{lo}_from_raw(data=, dm=, out=);", "  %local zl_n;"]
    L.append(f"  %zl_need(data=&data, vars={' '.join(spec.raw_required)}, what={spec.raw_name});")
    L.append(f"  %zl_need(data=&dm, vars={' '.join(spec.dm_reads)}, what=DM);")
    L.append(f"  %zl_link(data=&data, dm=&dm, out=_zl_l, dmvars={' '.join(dmvars)}, what={spec.raw_name});")
    L.append("  data _zl_m;")
    lengths = " ".join(f"{v} $200" if v in char_vars else f"{v} 8" for v in spec.variables if v not in ("STUDYID", "USUBJID"))
    L.append(f"    length {lengths} _zrfst _zrfen _zcode $200 _zunit $20;")
    L.append("    set _zl_l;")
    L.append("    _zmrow = _n_;")
    L.append("    _zrfst = " + ("_dm_RFSTDTC;" if "RFSTDTC" in dmvars else "'';") + " _zrfen = " + ("_dm_RFENDTC;" if "RFENDTC" in dmvars else "'';"))
    L.append(f"    DOMAIN = {q(p)};")
    body: list[str] = []
    for f in spec.fields:
        body += _field_code(f)
    if spec.findings is not None:
        body += _findings_code(spec)
    body += _hook_code(spec)
    L += ["  " + x for x in body]
    L.append("  run;")
    L.append("  %zl_count(data=_zl_m, where=%str(_zbad = 1), into=zl_n);")
    L.append(f"  %if &zl_n > 0 %then %zl_fail(invalid numbers in {spec.raw_name} (&zl_n record(s)));")
    L.append("  %zl_count(data=_zl_m, where=%str(_zunc = 1), into=zl_n);")
    L.append(f"  %if &zl_n > 0 %then %put NOTE: {p}: &zl_n value(s) not in the mapping code lists (kept upper case);")
    if spec.table_hook is not None:
        L += ["  " + x for x in _qs_totals_code()]
    L.append("  data _zl_m;")
    L.append("    set _zl_m;")
    if spec.epoch_from:
        L.append(f"    if EPOCH = '' then EPOCH = zl_epoch({spec.epoch_from}, _zrfst, _zrfen);")
    for dtc, dy in spec.study_days:
        L.append(f"    {dy} = zl_sday({dtc}, _zrfst);")
    sort_keys = ["STUDYID", "USUBJID"]
    for i, v in enumerate(spec.sort, 1):
        if v in spec.rank:
            order = spec.rank[v]
            L.append(f"    select ({v});")
            for k, val in enumerate(order):
                L.append(f"      when ({q('' if val is None else val)}) _zr{i} = {k};")
            L.append(f"      otherwise _zr{i} = {len(order)};")
            L.append("    end;")
            sort_keys.append(f"_zr{i}")
        else:
            sort_keys.append(v)
    L.append("  run;")
    L.append(f"  %zl_sort(data=_zl_m, by={' '.join(sort_keys)});")
    if f"{p}SEQ" in spec.variables:
        L.append(f"  %zl_seq(data=_zl_m, var={p}SEQ);")
    if spec.findings is not None and spec.findings.baseline and f"{p}BLFL" in spec.variables:
        L.append(f"  %zl_baseline(data=_zl_m, p={p}, by={' '.join(spec.findings.baseline_by)});")
    L.append(f"  %zl_keep(data=_zl_m, out=&out, vars={' '.join(spec.variables)});")
    L.append(f"%mend sdtm_{lo}_from_raw;")

    # validation
    V: list[str] = [f"%macro sdtm_validate_{lo}(data=, out=);", "  %local zl_p;", "  %let zl_p = ;"]
    V.append(f"  %zl_need(data=&data, vars={' '.join(s['vars'])}, what={p});")
    V.append(f"  %zl_if(data=&data, where=%str(DOMAIN ne {q(p)}), text=DOMAIN must be {p});")
    for r in spec.required:
        V.append(f"  %if %zl_hasvar(&data, {r}) %then %zl_if(data=&data, where=%str(missing({r})), text={r} is missing);")
    V.append(f"  %zl_dups(data=&data, keys={' '.join(s['keys'])}, what={p});")
    flags = ["  data _zl_v;", "    set &data;"]
    checks: list[str] = []
    seq = f"{p}SEQ"
    if seq in spec.variables:
        flags.append(f"    _zseq = %zl_n(&data, {seq}); _zbadseq = not missing(_zseq) and _zseq ne int(_zseq);")
        checks.append(f"  %zl_if(data=_zl_v, where=_zbadseq, text={seq} must be a whole number);")
    if f"{p}TESTCD" in spec.variables:
        flags.append(f"    _zbadtcd = not missing({p}TESTCD) and not prxmatch('/^[A-Z][A-Z0-9_]{{0,7}}$/', trim({p}TESTCD));")
        checks.append(f"  %zl_if(data=_zl_v, where=_zbadtcd, text={p}TESTCD must be at most 8 characters upper case starting with a letter);")
    dtcs = [v for v in spec.variables if v.endswith("DTC")]
    if dtcs:
        flags.append("    _zbadiso = not (" + " and ".join(f"zl_iso_ok({v})" for v in dtcs) + ");")
        checks.append(f"  %zl_if(data=_zl_v, where=_zbadiso, text=a {p} date is not ISO 8601);")
    st, en = f"{p}STDTC", f"{p}ENDTC"
    if st in spec.variables and en in spec.variables:
        flags.append(f"    _zrev = (zl_onbefore({st}, {en}) = 0);")
        checks.append(f"  %zl_if(data=_zl_v, where=_zrev, text={en} is before {st});")
        if f"{p}ENRTPT" in spec.variables:
            checks.append(f"  %zl_if(data=&data, where=%str({p}ENRTPT = 'ONGOING' and not missing({en})), text=records are ONGOING but have an {en});")
    if f"{p}DOSE" in spec.variables:
        flags.append(f"    _zdose = %zl_n(&data, {p}DOSE); _zbaddose = (missing(_zdose) and not missing({p}DOSE)) or (not missing(_zdose) and _zdose < 0);")
        flags.append(f"    _znou = not missing({p}DOSE) and missing({p}DOSU);")
        checks.append(f"  %zl_if(data=_zl_v, where=_zbaddose, text={p}DOSE must be a non-negative number);")
        checks.append(f"  %zl_if(data=_zl_v, where=_znou, text={p}DOSU is missing for records with a {p}DOSE);")
    if spec.findings is not None:
        if f"{p}STAT" in spec.variables:
            checks.append(f"  %zl_if(data=&data, where=%str(not missing({p}STAT) and not missing({p}ORRES)), text={p}ORRES is filled for records with {p}STAT NOT DONE);")
            checks.append(f"  %zl_if(data=&data, where=%str(missing({p}STAT) and missing({p}ORRES)), text={p}ORRES is missing for records without {p}STAT NOT DONE);")
        if f"{p}STRESN" in spec.variables:
            flags.append(f"    _zsn = %zl_n(&data, {p}STRESN); _zbadsn = not missing({p}STRESN) and missing(_zsn);")
            checks.append(f"  %zl_if(data=_zl_v, where=_zbadsn, text={p}STRESN must be numeric);")
            if f"{p}STRESU" in spec.variables:
                flags.append(f"    _zsnu = not missing(_zsn) and missing({p}STRESU);")
                checks.append(f"  %zl_if(data=_zl_v, where=_zsnu, text={p}STRESU is missing for records with a numeric {p}STRESN);")
        if f"{p}BLFL" in spec.variables:
            by = " ".join(["USUBJID", f"{p}TESTCD", *spec.findings.baseline_by])
            checks.append(f"  %zl_dups(data=%str(&data(where=({p}BLFL = 'Y'))), keys={by}, what={p}BLFL);")
    if "VISITNUM" in spec.variables:
        flags.append("    _zvis = %zl_n(&data, VISITNUM);")
    flags.append("  run;")
    V += flags + checks
    V += _check_code(spec)
    V.append(f"  %zl_ct_{lo}(data=&data);")
    V += ["  %zl_raise;", "  data &out; set &data; run;", f"%mend sdtm_validate_{lo};"]
    return "\n".join(L) + "\n\n" + "\n".join(V)


def to_sas(graph: dict[str, Any]) -> str:
    """Compile a Zeal block graph into a standalone SAS program."""
    from ..adam import ADSL_CARRY, AE_KEEP, DM_KEEP
    from ..sdtm import AE_VARIABLES, DM_VARIABLES, EX_VARIABLES, LB_VARIABLES
    from ..sdtm_domains import DOMAINS

    pl = plan(graph)
    lib = library(LIB, MARKER)
    wanted = ["zl_core", "zl_funcs"]
    engine: list[str] = []
    missing: set[str] = set()
    for st in pl.steps:
        if st.kind != "call":
            continue
        name = sas_fn(st.fn)
        m = re.fullmatch(r"sdtm_(?:validate_)?([a-z]+)(?:_from_raw)?", name)
        dom = m.group(1).upper() if m else None
        if dom in DOMAINS:
            if dom not in engine:
                engine.append(dom)
            wanted += ["zl_link", "zl_baseline"]
        elif name in lib:
            wanted.append(name)
        else:
            missing.add(st.fn)
    sections = closure(lib, wanted)
    spec = sdtm_spec()["domains"]

    L: list[str] = [
        f"/* Zeal SDTM: {pl.title}",
        f"   Generated by zeal_sdtm {__version__}: Base SAS (DATA step, PROC SORT, PROC SQL, PROC FCMP), one macro per",
        "   Zeal block with the same rules, for double programming and review.",
        "   Inputs : raw EDC CSVs in ZEAL_RAW_DIR (default raw_edc), SDTM CSVs in ZEAL_SDTM_DIR (default sdtm),",
        "            ADaM CSVs in ZEAL_ADAM_DIR (default adam); or set the %LET statements below.",
        "   Outputs: set ZEAL_OUT_DIR to write every named dataset as CSV, then compare with",
        "            python3 -m zeal_sdtm verify <pipeline> --lang sas --outputs <folder>. */",
        "",
        "options nofmterr;",
        "",
        "/* ---- Zeal block library (the sections this pipeline uses) ---- */",
        "",
        "\n\n".join(lib[s].text for s in sections),
        "",
        "/* ---- generated: variable lists, controlled terms, code lists ---- */",
        "",
        _unit_functions(),
        "options cmplib=work.zl_funcs;",
    ]
    for name, cols in raw_columns().items():
        L.append(_let(f"zl_{name.lower()}", cols))
    L += [
        _let("zl_vars_dm", DM_VARIABLES), _let("zl_vars_ae", AE_VARIABLES), _let("zl_vars_ex", EX_VARIABLES),
        _let("zl_vars_lb", LB_VARIABLES), _let("zl_spec_ex", spec["EX"]["vars"]), _let("zl_spec_lb", spec["LB"]["vars"]),
        _let("zl_dm_keep", DM_KEEP), _let("zl_ae_keep", AE_KEEP), _let("zl_adsl_carry", ADSL_CARRY),
    ]
    for d, v in spec.items():
        L.append(_let(f"zl_coded_{d}", v.get("coded", [])))
    for ds in ("ADSL", "ADAE"):
        a = adam_spec(ds)
        L.append(_let(f"zl_adam_vars_{ds}", [v["name"] for v in a["variables"]]))
        L.append(_let(f"zl_adam_keys_{ds}", a["keys"]))
    for d in ("DM", "AE", "EX", "LB", "SUPPDM", *engine):
        L.append(_ct_macro(d, spec[d].get("ct", {})))
    L += [_lb_macros(), _qnam_macros(), _adam_macro("ADSL"), _adam_macro("ADAE"), _regions_data()]
    for d in engine:
        L += ["", _domain_macros(DOMAINS[d])]

    L += [
        "",
        "/* ---- folders ---- */",
        "%let zl_raw_dir = %zl_env(ZEAL_RAW_DIR, raw_edc);",
        "%let zl_sdtm_dir = %zl_env(ZEAL_SDTM_DIR, sdtm);",
        "%let zl_adam_dir = %zl_env(ZEAL_ADAM_DIR, adam);",
        "%let zl_out_dir = %zl_env(ZEAL_OUT_DIR, );",
        "",
        "/* ---- inputs ---- */",
    ]
    for ds in pl.datasets:
        folder, fname = input_file(ds)
        L.append(f"%zl_read_csv(file=&zl_{folder}_dir/{fname}, out={ds});")
    L += ["", "/* ---- pipeline ---- */"]
    n_args = 0
    for st in pl.steps:
        if st.kind == "rawcode":
            L.append(f"/* unsupported raw code node: {st.code} */")
            continue
        if st.note:
            L.append(f"/* {st.note} */")
        if st.kind == "skip":
            L.append(f"/* skipped: {st.fn}() */")
            if st.source:
                L.append(f"data {st.target}; set {st.source}; run;")
            continue
        if st.kind == "unimplemented" or st.fn in missing:
            L.append(f"%zl_fail(no SAS implementation of {st.fn}());")
            continue
        parts: list[str] = []
        values = [a for a in st.args if a.kind == "value"]
        for a in st.args:
            if a.kind == "input":
                parts.append(f"data={a.var}")
            elif a.kind == "ref":
                parts.append(f"{a.formal}={a.var}")
            elif a.kind in ("unconnected", "nonliteral"):
                L.append(f"%zl_fail({st.fn}(): argument {a.formal} is not connected or not a literal);")
        if values and st.fn in WITH_ARGS:
            n_args += 1
            name = f"_zl_a{n_args}"
            L += _args_dataset(name, values)
            parts.append(f"args={name}")
        parts.append(f"out={st.target}")
        L.append(f"%{sas_fn(st.fn)}(" + ", ".join(parts) + ");")
        if st.snapshot:
            L.append(f"data {st.snapshot}; set {st.target}; run;")
    outputs = dict(pl.named)
    if pl.result and pl.result not in outputs.values():
        outputs["result"] = pl.result
    L += ["", "/* ---- outputs ---- */", "%macro zl_outputs;", "  %if %length(&zl_out_dir) %then %do;"]
    for name, var in outputs.items():
        L.append(f"    %zl_write_csv(data={var}, file=&zl_out_dir/{name}.csv);")
    L += ["  %end;", "%mend zl_outputs;", "%zl_outputs;"]
    return "\n".join(L).rstrip() + "\n"
