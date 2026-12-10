# SPDX-License-Identifier: MIT
"""SDTM derivation steps shared by every domain: ``--SEQ`` and ``--DY``.

- ``sdtm.derive_seq`` numbers the records 1, 2, ... within each subject (``STUDYID``,
  ``USUBJID``) in the order of its sort keys. Missing key values sort last and ties keep
  the record order, so the numbering is deterministic and stable.
- ``sdtm.derive_dy`` derives study days (``--STDY``, ``--ENDY``, ``--DY``) of the matching
  ``--DTC`` variables against ``DM.RFSTDTC``: no Day 0 (``RFSTDTC`` is Day 1, the day
  before is Day -1), complete dates only (partial dates give a missing study day).

The AE, EX and LB mapping blocks leave these variables empty; the lanes add the two
steps (see ``SEQ_KEYS`` / ``DY_VARS``). They also work on SDTM read from any source.
"""
from __future__ import annotations

import re
from typing import Any

from . import iso8601
from .adam import BlockError, warn
from .blocks import REF, arg, block, insert, reads
from .table import Table, is_missing

#: Sort keys within a subject for --SEQ (the SDTM record order of each domain).
SEQ_KEYS: dict[str, list[str]] = {
    "AE": ["AESTDTC", "AEDECOD"],
    "EX": ["EXSTDTC", "EXTRT", "EXENDTC"],
    "LB": ["LBCAT", "LBTESTCD", "VISITNUM", "LBDTC"],
}

#: Study-day variables of each domain (each from the --DTC of the same name).
DY_VARS: dict[str, list[str]] = {
    "AE": ["AESTDY", "AEENDY"],
    "EX": ["EXSTDY", "EXENDY"],
    "LB": ["LBDY"],
}

#: SDTM lanes these steps can be dropped into.
SDTM_LANES = ("AE", "EX", "LB", "DS", "MH", "DV", "CE", "HO", "CM", "SU", "PR", "VS", "EG", "PE", "QS", "SC", "IE", "SV")


def _key(v: Any) -> tuple[int, Any]:
    return (1, "") if is_missing(v) else (0, v)


def sequence_numbers(table: Table, by: list[str]) -> list[int]:
    """--SEQ values: 1..n within (STUDYID, USUBJID) by ``by`` (missing last, ties in record order)."""
    groups: dict[tuple[Any, Any], list[int]] = {}
    for i in range(table.nrows):
        groups.setdefault((table["STUDYID"][i], table["USUBJID"][i]), []).append(i)
    out = [0] * table.nrows
    for idx in groups.values():
        ordered = sorted(idx, key=lambda i: (tuple(_key(table[c][i]) for c in by), i))
        for n, i in enumerate(ordered, 1):
            out[i] = n
    return out


def dtc_of(dy_var: str) -> str:
    """The --DTC variable a study day comes from: AESTDY -> AESTDTC, LBDY -> LBDTC."""
    if not re.fullmatch(r"[A-Z]{2}(ST|EN)?DY", dy_var):
        raise BlockError(f"{dy_var} is not a study-day variable (--DY, --STDY or --ENDY)")
    return dy_var[:-2] + "DTC"


def study_days(dtcs: list[Any], refs: list[Any]) -> list[int | None]:
    """Study days (no Day 0) of each --DTC against its reference date; complete dates only."""
    return [iso8601.study_day(d, r) for d, r in zip(dtcs, refs)]


def _as_list(v: Any) -> list[str]:
    return [v] if isinstance(v, str) else [str(x) for x in (v or [])]


@block(
    "sdtm.derive_seq", "Sequence numbers (--SEQ)", "sdtm",
    "Numbers the records 1, 2, ... within each subject (STUDYID, USUBJID) in the order of the sort keys. "
    "Missing key values sort last and ties keep the record order, so the numbering is deterministic.",
    summary="{seq} by {by}",
    args=[
        arg("seq", "Sequence variable", "text", main=True, placeholder="AESEQ"),
        arg("by", "Sort keys within a subject", "columns", main=True),
    ],
    insert=insert(seq="AESEQ", by=SEQ_KEYS["AE"]),
    requires=["STUDYID", "USUBJID"], derives={"arg": "seq"},
    dataset=SDTM_LANES, stage="finish", icon="key",
)
def derive_seq(data: Table, seq: str = "AESEQ", by: Any = tuple(SEQ_KEYS["AE"])) -> Table:
    if not re.fullmatch(r"[A-Z]{2}SEQ", str(seq)):
        raise BlockError(f"{seq} is not a sequence variable (--SEQ, e.g. AESEQ)")
    keys = _as_list(by)
    miss = [c for c in keys if c not in data]
    if miss:
        raise BlockError(f"no column {', '.join(miss)} to sort by")
    out = data.copy()
    out[seq] = sequence_numbers(data, keys)
    return out


@block(
    "sdtm.derive_dy", "Study days (--DY)", "sdtm",
    "Study day of each date against DM.RFSTDTC: date - RFSTDTC + 1 on or after it, date - RFSTDTC before "
    "it (no Day 0; RFSTDTC is Day 1). Partial dates and subjects without RFSTDTC get no study day.",
    summary="{dy} against RFSTDTC of {dm}",
    args=[
        arg("dm", "Demographics (DM)", "data", main=True),
        arg("dy", "Study-day variables", "strings", main=True),
    ],
    insert=insert(dm=REF, dy=DY_VARS["AE"]),
    reads=[reads("dm", "DM", ["USUBJID", "RFSTDTC"])],
    requires=["USUBJID"], derives={"arg": "dy"},
    dataset=SDTM_LANES, stage="timing", icon="dates",
)
def derive_dy(data: Table, dm: Table, dy: Any = tuple(DY_VARS["AE"])) -> Table:
    names = _as_list(dy)
    pairs = [(dtc_of(v), v) for v in names]
    miss = [d for d, _ in pairs if d not in data]
    if miss:
        raise BlockError(f"no column {', '.join(miss)} to take the study day from")
    ref: dict[Any, Any] = {}
    for u, r in zip(dm["USUBJID"], dm["RFSTDTC"]):
        if u in ref:
            raise BlockError(f"DM has more than one record for {u}")
        ref[u] = r
    unknown = sorted({str(u) for u in data["USUBJID"] if u not in ref})
    if unknown:
        warn(f"{len(unknown)} subject(s) not in DM get no study day: {', '.join(unknown[:5])}")
    refs = [ref.get(u) for u in data["USUBJID"]]
    out = data.copy()
    for dtc, var in pairs:
        out[var] = study_days(data[dtc], refs)
    return out
