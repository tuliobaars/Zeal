# SPDX-License-Identifier: MIT
"""SAS XPORT (transport) version 5 reader and writer - pure standard library.

XPT v5 is the format of FDA / PMDA SDTM and ADaM submissions. Structure: 80-byte records;
a library header; per member (dataset) a descriptor, 140-byte NAMESTR variable descriptors
and fixed-width observations. Numbers are IBM/360 floating point (1-8 bytes, truncated from
the right); SAS missing values are ``.``, ``._`` and ``.A``-``.Z`` (all read as None).

Numeric variables with a SAS date / datetime format (DATE9., YYMMDD10., E8601DA.,
DATETIME20., E8601DT., ...) are converted to ISO 8601 text, which is how the workbench's
specs type ``date`` / ``datetime`` variables. Use ``convert_dates=False`` to keep raw numbers.
"""
from __future__ import annotations

import datetime as dt
import math
import re
import struct
from pathlib import Path
from typing import Any

RECORD = 80
_LIB_HEADER = b"HEADER RECORD*******LIBRARY HEADER RECORD!!!!!!!000000000000000000000000000000  "
_MEMBER_RE = re.compile(rb"HEADER RECORD\*{7}MEMBER  HEADER RECORD!{7}0{17}160{8}(\d{3}) {2}")
_DSCRPTR = b"HEADER RECORD*******DSCRPTR HEADER RECORD!!!!!!!000000000000000000000000000000  "
_NAMESTR_RE = re.compile(rb"HEADER RECORD\*{7}NAMESTR HEADER RECORD!{7}0{6}(\d{4})0{20} {2}")
_OBS = b"HEADER RECORD*******OBS     HEADER RECORD!!!!!!!000000000000000000000000000000  "
_SAS_EPOCH = dt.date(1960, 1, 1)
_SAS_EPOCH_DT = dt.datetime(1960, 1, 1)
_MISSING_FIRST = {ord("."), ord("_")} | set(range(ord("A"), ord("Z") + 1))
DATE_FORMATS = {"DATE", "YYMMDD", "YYMMDDN", "YYMMDDD", "YYMMDDS", "E8601DA", "IS8601DA", "B8601DA", "MMDDYY",
                "DDMMYY", "WORDDATE", "WORDDATX", "MONYY", "YYMON", "DAY", "WEEKDATE", "NLDATE", "EURDFDE"}
DATETIME_FORMATS = {"DATETIME", "E8601DT", "IS8601DT", "B8601DT", "DATEAMPM", "NLDATM"}


class XportError(ValueError):
    """Raised for files that are not valid SAS XPORT v5."""


def ibm_to_float(data: bytes) -> float | None:
    """IBM/360 hexadecimal floating point (1-8 bytes, big-endian) -> float; SAS missing -> None."""
    raw = data.ljust(8, b"\x00")
    if raw[0] in _MISSING_FIRST and not any(raw[1:]):
        return None
    if not any(raw):
        return 0.0
    sign = -1.0 if raw[0] & 0x80 else 1.0
    exponent = raw[0] & 0x7F
    mantissa = int.from_bytes(raw[1:8], "big")
    return sign * math.ldexp(mantissa, 4 * (exponent - 64) - 56)


def float_to_ibm(value: float | None, length: int = 8) -> bytes:
    """float -> IBM/360 hexadecimal floating point of ``length`` bytes (None / NaN -> SAS missing ``.``)."""
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return b"." + b"\x00" * (length - 1)
    if value == 0:
        return b"\x00" * length
    if math.isinf(value):
        raise XportError("XPT cannot store infinite values")
    sign = 0x80 if value < 0 else 0
    m, e = math.frexp(abs(value))  # |value| = m * 2**e, 0.5 <= m < 1
    exp16 = -(-e // 4)  # ceil(e / 4)
    fraction = math.ldexp(m, e - 4 * exp16)  # in [1/16, 1)
    mantissa = int(round(math.ldexp(fraction, 56)))
    if mantissa >= 1 << 56:
        mantissa >>= 4
        exp16 += 1
    biased = exp16 + 64
    if not 0 <= biased <= 127:
        raise XportError(f"{value!r} is out of range for IBM floating point")
    return (bytes([sign | biased]) + mantissa.to_bytes(7, "big"))[:length]


def _text(raw: bytes) -> str:
    raw = raw.rstrip(b" \x00")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _format_date(number: float | None, fmt: str) -> Any:
    if number is None:
        return None
    base = re.sub(r"\d+$", "", fmt.strip().upper())
    try:
        if base in DATE_FORMATS:
            return (_SAS_EPOCH + dt.timedelta(days=int(math.floor(number)))).isoformat()
        if base in DATETIME_FORMATS:
            return (_SAS_EPOCH_DT + dt.timedelta(seconds=number)).replace(microsecond=0).isoformat()
    except OverflowError:
        return number
    return number


def read_xpt(path: str | Path, *, member: str | None = None, convert_dates: bool = True) -> dict[str, Any]:
    """Read one member of an XPT v5 file.

    Returns ``{"name", "label", "columns", "rows", "labels", "formats", "members"}``; by default
    the first member, or the one named ``member``.
    """
    data = Path(path).read_bytes()
    if not data.startswith(_LIB_HEADER):
        if data[:40].startswith(b"HEADER RECORD*******LIBV8"):
            raise XportError(f"{Path(path).name}: XPT version 8 is not supported (use version 5)")
        raise XportError(f"{Path(path).name}: not a SAS XPORT v5 file")
    members = _parse_members(data, convert_dates=convert_dates)
    if not members:
        raise XportError(f"{Path(path).name}: no datasets found")
    names = [m["name"] for m in members]
    chosen = members[0] if member is None else next((m for m in members if m["name"].upper() == member.upper()), None)
    if chosen is None:
        raise XportError(f"{Path(path).name}: member {member!r} not found (members: {', '.join(names)})")
    chosen["members"] = names
    return chosen


def _parse_members(data: bytes, *, convert_dates: bool) -> list[dict[str, Any]]:
    members = []
    pos = 3 * RECORD  # library header + 2 real headers
    while pos < len(data):
        m = _MEMBER_RE.match(data, pos)
        if not m:
            break
        namestr_len = int(m.group(1))
        pos += RECORD
        if data[pos:pos + RECORD] != _DSCRPTR:
            raise XportError("missing member descriptor header")
        pos += RECORD
        name = _text(data[pos + 8:pos + 16])
        pos += RECORD
        label = _text(data[pos + 32:pos + 72])
        pos += RECORD
        n = _NAMESTR_RE.match(data, pos)
        if not n:
            raise XportError(f"member {name}: missing NAMESTR header")
        nvars = int(n.group(1))
        pos += RECORD
        variables = []
        for i in range(nvars):
            rec = data[pos + i * namestr_len: pos + (i + 1) * namestr_len]
            ntype, _, nlng, _ = struct.unpack(">hhhh", rec[:8])
            npos = struct.unpack(">i", rec[84:88])[0]
            variables.append({
                "name": _text(rec[8:16]), "label": _text(rec[16:56]), "format": _text(rec[56:64]),
                "numeric": ntype == 1, "length": nlng, "position": npos,
            })
        pos += -(-nvars * namestr_len // RECORD) * RECORD
        if data[pos:pos + RECORD] != _OBS:
            raise XportError(f"member {name}: missing OBS header")
        pos += RECORD
        obs_len = sum(v["length"] for v in variables)
        end = data.find(b"HEADER RECORD*******MEMBER  HEADER RECORD", pos)
        end = len(data) if end == -1 else end
        block = data[pos:end]
        count = len(block) // obs_len if obs_len else 0
        while count and block[(count - 1) * obs_len:count * obs_len].strip(b" ") == b"":
            count -= 1  # trailing blank padding (an all-blank last record cannot be told apart)
        rows = []
        for r in range(count):
            rec = block[r * obs_len:(r + 1) * obs_len]
            row = {}
            for v in variables:
                raw = rec[v["position"]:v["position"] + v["length"]]
                if v["numeric"]:
                    value: Any = ibm_to_float(raw)
                    if convert_dates and v["format"]:
                        value = _format_date(value, v["format"])
                else:
                    value = _text(raw) or None
                row[v["name"]] = value
            rows.append(row)
        members.append({
            "name": name, "label": label, "columns": [v["name"] for v in variables], "rows": rows,
            "labels": {v["name"]: v["label"] for v in variables if v["label"]},
            "formats": {v["name"]: v["format"] for v in variables if v["format"]},
        })
        pos = end
    return members


def _stamp() -> bytes:
    return dt.datetime.now().strftime("%d%b%y:%H:%M:%S").upper().encode("ascii")


def write_xpt(
    columns: list[str],
    rows: list[dict[str, Any]],
    path: str | Path,
    *,
    name: str = "DATASET",
    label: str = "",
    labels: dict[str, str] | None = None,
) -> Path:
    """Write one dataset as XPT v5. Numeric columns (all values numbers / None) are stored as
    8-byte IBM floats, everything else as text. Names must be SAS names of up to 8 characters."""
    labels = labels or {}
    specs = []
    position = 0
    for i, col in enumerate(columns, start=1):
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,7}", col):
            raise XportError(f"XPT v5 variable names are 1-8 characters (letters, digits, _): {col!r}")
        values = [r.get(col) for r in rows]
        numeric = all(v is None or (isinstance(v, (int, float)) and not isinstance(v, bool)) for v in values) and \
            any(v is not None for v in values)
        length = 8 if numeric else max([1] + [len(str(v).encode("utf-8")) for v in values if v is not None])
        if length > 200:
            raise XportError(f"{col}: text longer than 200 bytes does not fit XPT v5")
        specs.append({"name": col.upper(), "numeric": numeric, "length": length, "position": position, "varnum": i,
                      "label": str(labels.get(col, ""))[:40]})
        position += length
    stamp = _stamp().ljust(16)
    out = bytearray()
    out += _LIB_HEADER
    out += b"SAS     SAS     SASLIB  9.4     " + b"X64_SR12".ljust(8) + b" " * 24 + stamp
    out += stamp + b" " * 64
    out += b"HEADER RECORD*******MEMBER  HEADER RECORD!!!!!!!000000000000000001600000000140  "
    out += _DSCRPTR
    out += b"SAS     " + name.upper().encode("ascii")[:8].ljust(8) + b"SASDATA 9.4     " + b"X64_SR12" + b" " * 24 + stamp
    out += stamp + b" " * 16 + label.encode("utf-8")[:40].ljust(40) + b" " * 8
    out += f"HEADER RECORD*******NAMESTR HEADER RECORD!!!!!!!000000{len(specs):04d}00000000000000000000  ".encode("ascii")
    namestrs = bytearray()
    for s in specs:
        namestrs += struct.pack(">hhhh", 1 if s["numeric"] else 2, 0, s["length"], s["varnum"])
        namestrs += s["name"].encode("ascii").ljust(8) + s["label"].encode("utf-8")[:40].ljust(40)
        namestrs += b" " * 8 + struct.pack(">hhh", 0, 0, 0) + b"\x00\x00" + b" " * 8 + struct.pack(">hh", 0, 0)
        namestrs += struct.pack(">i", s["position"]) + b"\x00" * 52
    out += namestrs + b" " * (-len(namestrs) % RECORD)
    out += _OBS
    body = bytearray()
    for row in rows:
        for s in specs:
            value = row.get(s["name"], row.get(next((c for c in columns if c.upper() == s["name"]), s["name"])))
            if s["numeric"]:
                body += float_to_ibm(None if value is None else float(value))
            else:
                body += ("" if value is None else str(value)).encode("utf-8").ljust(s["length"])
    out += body + b" " * (-len(body) % RECORD)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(bytes(out))
    return p
