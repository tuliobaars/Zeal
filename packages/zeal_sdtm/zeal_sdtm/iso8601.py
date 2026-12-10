# SPDX-License-Identifier: MIT
"""ISO 8601 ``--DTC`` values: validation, parsing, study days and partial-date imputation.

SDTM keeps dates as collected: complete or partial (``2025``, ``2025-03``,
``2025-03-05``, ``2025-03-05T09:30``, ``2025-03-05T09:30:15``), never imputed.
ADaM imputes them, and records what it imputed:

- ``--DTF`` date imputation flag: ``Y`` year, ``M`` month (and day), ``D`` day.
- ``--TMF`` time imputation flag: ``H`` hour (and minutes, seconds), ``M`` minute, ``S`` second.

Rules (ADaM IG / admiral conventions):

- ``date="first"`` imputes the 1st (``YYYY-MM`` -> ``-01``) / January 1st; ``"mid"`` the 15th /
  June 30th; ``"last"`` the last day of the month / December 31st; ``None`` leaves partial dates
  unimputed (the value is missing).
- ``time="first"`` imputes ``00:00:00``, ``"last"`` ``23:59:59``; missing seconds are ``00`` / ``59``.
- ``min_date`` / ``max_date``: when the partial date's period (its month or year) contains the
  bound and the imputed date falls outside it, the bound is used (e.g. an AE start collected as
  the month of the first dose is imputed to the first-dose date, not before it).
- study days have no day 0: ``date - reference + 1`` on or after the reference, ``date - reference``
  before it; only complete dates count (partial dates give a missing study day).
"""
from __future__ import annotations

import calendar
import datetime as dt
import re
from dataclasses import dataclass
from typing import Any

#: ISO 8601 date / datetime, complete or right-truncated (the SDTM --DTC subset).
PATTERN = re.compile(r"^(\d{4})(?:-(\d{2})(?:-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2}))?)?)?)?$")

DATE_RULES = ("first", "mid", "last")
TIME_RULES = ("first", "last")


class Iso8601Error(ValueError):
    """The value is not an ISO 8601 date / datetime of the supported form."""


def _missing(v: Any) -> bool:
    return v is None or (isinstance(v, float) and v != v) or (isinstance(v, str) and not v.strip())


@dataclass(frozen=True)
class Dtc:
    """The parts of a valid ISO 8601 --DTC value (missing parts are ``None``)."""

    text: str
    year: int
    month: int | None = None
    day: int | None = None
    hour: int | None = None
    minute: int | None = None
    second: int | None = None

    @property
    def has_date(self) -> bool:
        """True when year, month and day are all present (a complete date)."""
        return self.day is not None

    @property
    def has_time(self) -> bool:
        return self.hour is not None

    @property
    def precision(self) -> str:
        for name in ("second", "minute", "day", "month"):
            if getattr(self, name) is not None:
                return name
        return "year"

    def date(self) -> dt.date | None:
        return dt.date(self.year, self.month, self.day) if self.has_date else None  # type: ignore[arg-type]

    def period(self) -> tuple[dt.date, dt.date]:
        """First and last calendar day the (possibly partial) date can be."""
        if self.has_date:
            d = self.date()
            return d, d  # type: ignore[return-value]
        if self.month is not None:
            return dt.date(self.year, self.month, 1), dt.date(self.year, self.month, calendar.monthrange(self.year, self.month)[1])
        return dt.date(self.year, 1, 1), dt.date(self.year, 12, 31)


def problem(value: Any) -> str | None:
    """Why ``value`` is not a valid ISO 8601 --DTC (``None`` when valid or missing)."""
    if _missing(value):
        return None
    txt = str(value).strip()
    m = PATTERN.match(txt)
    if not m:
        return "not in ISO 8601 form (YYYY, YYYY-MM, YYYY-MM-DD, YYYY-MM-DDThh:mm[:ss])"
    y, mo, d, hh, mi, ss = m.groups()
    if mo is not None and not 1 <= int(mo) <= 12:
        return f"month {mo} does not exist"
    if d is not None:
        try:
            dt.date(int(y), int(mo), int(d))
        except ValueError:
            return f"day {d} does not exist in {y}-{mo}"
    if hh is not None and (int(hh) > 23 or int(mi) > 59):
        return f"time {hh}:{mi} does not exist"
    if ss is not None and int(ss) > 59:
        return f"second {ss} does not exist"
    return None


def is_valid(value: Any) -> bool:
    """True when ``value`` is missing or a valid (complete or partial) ISO 8601 date / datetime."""
    return problem(value) is None


def parse(value: Any) -> Dtc | None:
    """Parse a --DTC (``None`` when missing); raise ``Iso8601Error`` when not valid."""
    if _missing(value):
        return None
    why = problem(value)
    if why:
        raise Iso8601Error(f"{str(value).strip()!r}: {why}")
    txt = str(value).strip()
    y, mo, d, hh, mi, ss = PATTERN.match(txt).groups()  # type: ignore[union-attr]
    as_int = lambda x: int(x) if x is not None else None  # noqa: E731
    return Dtc(txt, int(y), as_int(mo), as_int(d), as_int(hh), as_int(mi), as_int(ss))


def parse_or_none(value: Any) -> Dtc | None:
    """Like ``parse`` but ``None`` for invalid values."""
    try:
        return parse(value)
    except Iso8601Error:
        return None


def complete_date(value: Any) -> dt.date | None:
    """The date of a complete, valid --DTC; ``None`` when missing, partial or invalid."""
    p = parse_or_none(value)
    return p.date() if p is not None else None


def study_day(value: Any, reference: Any) -> int | None:
    """Study day (no day 0) of a --DTC against a reference (e.g. ``DM.RFSTDTC``); complete dates only.

    Dates and ``datetime.date`` values are accepted for either argument.
    """
    a = value if isinstance(value, dt.date) else complete_date(value)
    b = reference if isinstance(reference, dt.date) else complete_date(reference)
    if isinstance(a, dt.datetime):
        a = a.date()
    if isinstance(b, dt.datetime):
        b = b.date()
    if a is None or b is None:
        return None
    delta = (a - b).days
    return delta + 1 if delta >= 0 else delta


def on_or_before(value: Any, reference: Any) -> bool | None:
    """True when ``value`` is on or before ``reference``; ``None`` when either is partial / invalid / missing.

    Dates are compared as dates; on the same day the times are compared only when both have one
    (a date-only collection on the reference day counts as on or before it).
    """
    a, b = parse_or_none(value), parse_or_none(reference)
    if a is None or b is None or not a.has_date or not b.has_date:
        return None
    if a.date() != b.date():
        return a.date() < b.date()  # type: ignore[operator]
    if a.has_time and b.has_time:
        return (a.hour, a.minute, a.second or 0) <= (b.hour, b.minute, b.second or 0)
    return True


@dataclass(frozen=True)
class Imputed:
    """Result of imputing a --DTC: the datetime, its date, and the ADaM flags."""

    value: dt.datetime | None
    dtf: str | None = None
    tmf: str | None = None

    @property
    def date(self) -> dt.date | None:
        return self.value.date() if self.value is not None else None


_NONE = Imputed(None)


def impute(
    value: Any,
    *,
    date: str | None = "first",
    time: str = "first",
    min_date: dt.date | None = None,
    max_date: dt.date | None = None,
    flag_seconds: bool = True,
) -> Imputed:
    """Impute a partial --DTC into a datetime with ``--DTF`` / ``--TMF`` flags (see the module rules).

    Raises ``Iso8601Error`` for values that are not ISO 8601; missing values give an empty result.
    """
    if date not in (None, "none", *DATE_RULES):
        raise ValueError(f"date imputation is one of {', '.join(DATE_RULES)} or None, not {date!r}")
    if time not in TIME_RULES:
        raise ValueError(f"time imputation is one of {', '.join(TIME_RULES)}, not {time!r}")
    p = parse(value)
    if p is None:
        return _NONE
    dtf: str | None = None
    if p.has_date:
        d = p.date()
    else:
        if date in (None, "none"):
            return _NONE
        first, last = p.period()
        if date == "first":
            d = first
        elif date == "last":
            d = last
        else:  # mid: the 15th of the month, June 30th of the year
            d = dt.date(p.year, p.month, 15) if p.month is not None else dt.date(p.year, 6, 30)
        dtf = "D" if p.month is not None else "M"
        if min_date is not None and first <= min_date <= last and d < min_date:
            d = min_date
        if max_date is not None and first <= max_date <= last and d > max_date:
            d = max_date
    tmf: str | None = None
    if p.hour is None:
        tmf = "H"
        hh, mi, ss = (0, 0, 0) if time == "first" else (23, 59, 59)
    else:
        hh, mi = p.hour, p.minute
        if p.second is None:
            ss = 0 if time == "first" else 59
            tmf = "S" if flag_seconds else None
        else:
            ss = p.second
    return Imputed(dt.datetime(d.year, d.month, d.day, hh, mi, ss), dtf, tmf)  # type: ignore[union-attr]


def normalize(value: Any) -> str | None:
    """Collected date text -> ISO 8601 (see ``zeal_sdtm.sdtm.to_iso8601``)."""
    from .sdtm import to_iso8601

    return to_iso8601(value)
