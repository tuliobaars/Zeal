# SPDX-License-Identifier: MIT
"""ISO 8601 --DTC handling: validation, parsing, study days (no Day 0) and partial-date imputation."""
from __future__ import annotations

import datetime as dt

import pytest

from zeal_sdtm import adam, iso8601, sdtm
from zeal_sdtm.iso8601 import Imputed, Iso8601Error, impute

D = dt.date
DT = dt.datetime

VALID = ["2025", "2025-03", "2025-03-05", "2025-03-05T09:30", "2025-03-05T09:30:15", "2024-02-29",
         "2025-12-31T23:59:59", "2025-01-01T00:00", " 2025-03-05 "]
INVALID = {
    "05MAR2025": "not in ISO 8601 form",
    "2025-3-5": "not in ISO 8601 form",
    "2025-03-05 09:30": "not in ISO 8601 form",
    "2025-03-05T09": "not in ISO 8601 form",
    "2025---05": "not in ISO 8601 form",
    "2025-13": "month 13 does not exist",
    "2025-00-10": "month 00 does not exist",
    "2025-02-29": "day 29 does not exist in 2025-02",
    "2025-04-31": "day 31 does not exist",
    "2025-01-01T24:00": "time 24:00 does not exist",
    "2025-01-01T10:60": "time 10:60 does not exist",
    "2025-01-01T10:00:60": "second 60 does not exist",
}


# ---- validation and parsing ------------------------------------------------------------------

@pytest.mark.parametrize("value", VALID)
def test_valid_values(value):
    assert iso8601.problem(value) is None and iso8601.is_valid(value)
    assert iso8601.parse(value).text == value.strip()


@pytest.mark.parametrize("value,why", sorted(INVALID.items()))
def test_invalid_values_say_why(value, why):
    assert why in iso8601.problem(value)
    assert not iso8601.is_valid(value)
    with pytest.raises(Iso8601Error, match=why):
        iso8601.parse(value)
    assert iso8601.parse_or_none(value) is None
    assert iso8601.complete_date(value) is None
    assert issubclass(Iso8601Error, ValueError)


@pytest.mark.parametrize("value", [None, "", "   ", float("nan")])
def test_missing_values_are_valid_and_parse_to_none(value):
    assert iso8601.is_valid(value) and iso8601.problem(value) is None
    assert iso8601.parse(value) is None
    assert impute(value) == Imputed(None)


def test_parts_precision_and_period():
    p = iso8601.parse("2025-03-05T09:30:15")
    assert (p.year, p.month, p.day, p.hour, p.minute, p.second) == (2025, 3, 5, 9, 30, 15)
    assert p.has_date and p.has_time and p.precision == "second" and p.date() == D(2025, 3, 5)
    expected = {"2025": "year", "2025-03": "month", "2025-03-05": "day", "2025-03-05T09:30": "minute"}
    for text, precision in expected.items():
        assert iso8601.parse(text).precision == precision
    assert iso8601.parse("2024-02").period() == (D(2024, 2, 1), D(2024, 2, 29))  # leap year
    assert iso8601.parse("2025-02").period() == (D(2025, 2, 1), D(2025, 2, 28))
    assert iso8601.parse("2025").period() == (D(2025, 1, 1), D(2025, 12, 31))
    assert iso8601.parse("2025-03-05T10:00").period() == (D(2025, 3, 5), D(2025, 3, 5))
    assert iso8601.parse("2025-03").date() is None and not iso8601.parse("2025-03").has_date
    assert iso8601.complete_date("2025-03-05T23:59") == D(2025, 3, 5)
    assert iso8601.complete_date("2025-03") is None


# ---- study days --------------------------------------------------------------------------------

@pytest.mark.parametrize("value,ref,day", [
    ("2025-03-05", "2025-03-05", 1),                 # the reference start is Day 1
    ("2025-03-06", "2025-03-05", 2),
    ("2025-03-04", "2025-03-05", -1),                # the day before is Day -1: there is no Day 0
    ("2025-02-05", "2025-03-05", -28),               # pre-dose records are negative
    ("2025-04-04", "2025-03-05", 31),
    ("2024-03-01", "2024-02-28", 3),                 # across February 29th
    ("2025-03-05T23:59", "2025-03-05T08:00", 1),     # times do not matter, dates do
    ("2025-03-04T23:59:59", "2025-03-05T00:00", -1),
    ("2025-03", "2025-03-05", None),                 # partial dates have no study day
    ("2025", "2025-03-05", None),
    ("2025-03-05", "2025-03", None),                 # nor a partial reference
    (None, "2025-03-05", None),
    ("2025-03-05", None, None),
    ("2025-02-30", "2025-03-05", None),              # invalid dates neither
    (D(2025, 3, 1), "2025-03-05", -4),               # date objects are accepted
    (DT(2025, 3, 9, 10, 0), D(2025, 3, 5), 5),
])
def test_study_day(value, ref, day):
    assert iso8601.study_day(value, ref) == day
    if isinstance(value, (str, type(None))) and isinstance(ref, (str, type(None))):
        assert sdtm.sdtm_study_day(value, ref) == day


def test_study_day_has_no_day_zero():
    ref = "2025-03-05"
    days = [iso8601.study_day((D(2025, 3, 5) + dt.timedelta(days=k)).isoformat(), ref) for k in range(-40, 41)]
    assert 0 not in days
    assert days == sorted(days) and len(set(days)) == len(days)
    assert days[40] == 1 and days[39] == -1


@pytest.mark.parametrize("value,ref,result", [
    ("2025-03-04", "2025-03-05", True),
    ("2025-03-06", "2025-03-05", False),
    ("2025-03-05", "2025-03-05T09:00", True),        # date-only on the reference day counts as on or before
    ("2025-03-05T08:59", "2025-03-05T09:00", True),
    ("2025-03-05T09:00", "2025-03-05T09:00:00", True),
    ("2025-03-05T09:00:01", "2025-03-05T09:00", False),
    ("2025-03", "2025-03-05", None),
    ("2025-03-05", None, None),
    ("junk", "2025-03-05", None),
])
def test_on_or_before(value, ref, result):
    assert iso8601.on_or_before(value, ref) is result
    assert sdtm.dtc_on_or_before(value, ref) is result


def test_sdtm_helpers_agree_with_the_module():
    for value in VALID + list(INVALID) + [None, ""]:
        assert sdtm.iso8601_ok(value) == iso8601.is_valid(value), value


# ---- imputation --------------------------------------------------------------------------------

@pytest.mark.parametrize("value,date,expected,dtf", [
    ("2025-03", "first", D(2025, 3, 1), "D"),
    ("2025-03", "mid", D(2025, 3, 15), "D"),
    ("2025-03", "last", D(2025, 3, 31), "D"),
    ("2025-04", "last", D(2025, 4, 30), "D"),
    ("2024-02", "last", D(2024, 2, 29), "D"),        # leap February
    ("2025-02", "last", D(2025, 2, 28), "D"),
    ("2100-02", "last", D(2100, 2, 28), "D"),        # century, not a leap year
    ("2000-02", "last", D(2000, 2, 29), "D"),
    ("2025", "first", D(2025, 1, 1), "M"),           # year only: month (and day) imputed
    ("2025", "mid", D(2025, 6, 30), "M"),
    ("2025", "last", D(2025, 12, 31), "M"),
    ("2025-03-05", "last", D(2025, 3, 5), None),     # complete dates are never imputed
])
def test_date_imputation(value, date, expected, dtf):
    r = impute(value, date=date)
    assert r.date == expected and r.dtf == dtf


def test_partial_dates_without_a_date_rule_stay_missing():
    for rule in (None, "none"):
        assert impute("2025-03", date=rule) == Imputed(None)
        assert impute("2025", date=rule) == Imputed(None)
        assert impute("2025-03-05", date=rule).date == D(2025, 3, 5)


@pytest.mark.parametrize("value,time,expected,tmf", [
    ("2025-03-05", "first", (0, 0, 0), "H"),
    ("2025-03-05", "last", (23, 59, 59), "H"),
    ("2025-03-05T09:30", "first", (9, 30, 0), "S"),
    ("2025-03-05T09:30", "last", (9, 30, 59), "S"),
    ("2025-03-05T09:30:15", "last", (9, 30, 15), None),
    ("2025-03", "last", (23, 59, 59), "H"),
])
def test_time_imputation(value, time, expected, tmf):
    r = impute(value, date="first", time=time)
    assert (r.value.hour, r.value.minute, r.value.second) == expected and r.tmf == tmf


def test_imputed_seconds_can_go_unflagged():
    r = impute("2025-03-05T09:30", flag_seconds=False)
    assert r.value == DT(2025, 3, 5, 9, 30, 0) and r.tmf is None and r.dtf is None
    assert impute("2025-03-05", flag_seconds=False).tmf == "H"  # a missing hour is always flagged


def test_bounds_apply_only_within_the_partial_period():
    first_dose = D(2025, 3, 10)
    # the AE started in the month of the first dose: not before the first dose
    assert impute("2025-03", min_date=first_dose).date == first_dose
    assert impute("2025", min_date=first_dose).date == first_dose
    # the first dose is outside the partial period: the usual rule
    assert impute("2025-02", min_date=first_dose).date == D(2025, 2, 1)
    assert impute("2025-04", min_date=first_dose).date == D(2025, 4, 1)
    # the imputed date already after the bound is kept
    assert impute("2025-03", date="last", min_date=first_dose).date == D(2025, 3, 31)
    # the upper bound (e.g. a data cut or death date) in the period caps the imputed date
    cut = D(2025, 3, 20)
    assert impute("2025-03", date="last", max_date=cut).date == cut
    assert impute("2025", date="last", max_date=cut).date == cut
    assert impute("2025-02", date="last", max_date=cut).date == D(2025, 2, 28)
    assert impute("2025-03", date="first", max_date=cut).date == D(2025, 3, 1)
    # complete dates are never moved by a bound
    assert impute("2025-03-01", min_date=first_dose).date == D(2025, 3, 1)
    assert impute("2025-03-31", max_date=cut).date == D(2025, 3, 31)
    # flags still say what was imputed
    assert impute("2025-03", min_date=first_dose).dtf == "D"


def test_impute_rejects_bad_values_and_rules():
    with pytest.raises(Iso8601Error, match="day 30 does not exist"):
        impute("2025-02-30")
    with pytest.raises(Iso8601Error):
        impute("UNK-2025")
    with pytest.raises(ValueError, match="date imputation is one of"):
        impute("2025-03", date="middle")
    with pytest.raises(ValueError, match="time imputation is one of"):
        impute("2025-03", time="noon")


# ---- ADaM helpers keep their behavior ----------------------------------------------------------

def test_adam_parse_dtc_is_backed_by_the_module():
    assert adam.parse_dtc("2025-03-05T09:30") == (DT(2025, 3, 5, 9, 30), None, None)  # seconds not flagged
    assert adam.parse_dtc("2025-03-05") == (DT(2025, 3, 5), None, "H")
    assert adam.parse_dtc("2025-03-05", time="last") == (DT(2025, 3, 5, 23, 59, 59), None, "H")
    assert adam.parse_dtc("2025-03") == (None, None, None)
    assert adam.parse_dtc("2025-03", date_imputation="first") == (DT(2025, 3, 1), "D", "H")
    assert adam.parse_dtc("2024-02", date_imputation="last") == (DT(2024, 2, 29), "D", "H")
    assert adam.parse_dtc(None) == (None, None, None)
    with pytest.raises(adam.BlockError, match="not an ISO 8601 date"):
        adam.parse_dtc("05MAR2025")


def test_adam_ae_start_and_end_imputation():
    assert adam.impute_start("2025-03", D(2025, 3, 10)) == (D(2025, 3, 10), "D")
    assert adam.impute_start("2025-03", D(2025, 4, 10)) == (D(2025, 3, 1), "D")
    assert adam.impute_start("2025", None) == (D(2025, 1, 1), "M")
    assert adam.impute_start("2025-03-02", D(2025, 3, 10)) == (D(2025, 3, 2), None)
    assert adam.impute_end("2024-02") == (D(2024, 2, 29), "D")
    assert adam.impute_end("2025") == (D(2025, 12, 31), "M")
    assert adam.impute_end(None) == (None, None)
    with pytest.raises(adam.BlockError):
        adam.impute_end("2025-13")
    assert adam.study_day_scalar("2025-03-04", D(2025, 3, 5)) == iso8601.study_day("2025-03-04", "2025-03-05") == -1
