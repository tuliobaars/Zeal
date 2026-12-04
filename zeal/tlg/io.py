# SPDX-License-Identifier: MIT
"""Reading a study's own ADaMs: files or a folder, in the formats studies
ship them.

    parquet, feather         pyarrow
    sas7bdat                 pyreadstat (variable labels kept), else pandas
    xpt (SAS transport)      pyreadstat (labels kept), else pandas
    csv, tsv, txt            pandas (dates recognised by the ADaM names: *DT, *DTM)
    json                     records ([{...}]) or columns ({col: [...]})
    xlsx, xls                openpyxl: every sheet a dataset (named by the sheet)

A dataset is named by its file (adsl.sas7bdat -> ADSL) or sheet. Character
values are trimmed (SAS pads them), empty strings stay empty (CDISC's
missing text, df_explicit_na() makes them "<Missing>"); SAS dates with a
date format become dates. ``read_adams()`` answers the datasets and a
report per dataset (rows, columns, labels found, ADaM checks: STUDYID and
USUBJID present, one row per subject for ADSL).
"""
from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd
from ..compat import is_text

FORMATS = {".parquet": "parquet", ".pq": "parquet", ".feather": "feather", ".arrow": "feather",
           ".sas7bdat": "sas7bdat", ".xpt": "xpt", ".csv": "csv", ".tsv": "tsv", ".txt": "tsv",
           ".json": "json", ".xlsx": "xlsx", ".xls": "xlsx"}
MAX_FILES = 60


class ReadError(ValueError):
    pass


@dataclass
class AdamSet:
    datasets: dict = field(default_factory=dict)  # NAME -> DataFrame
    report: list = field(default_factory=list)  # [{name, file, format, rows, cols, labels, checks: [..], ok}]

    def names(self):
        return list(self.datasets)


def dataset_name(fname: str) -> str:
    stem = Path(fname).name
    for ext in sorted(FORMATS, key=len, reverse=True):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
            break
    stem = re.sub(r"[^0-9A-Za-z_]", "_", stem).upper()
    return stem or "DATA"


def _tidy(df: pd.DataFrame, labels: dict | None = None, strip: bool = True) -> pd.DataFrame:
    """Bytes as text; trailing blanks of text trimmed (SAS pads its values:
    strip=False keeps them, for formats that do not); labels in attrs."""
    out = df.copy()
    for c in out.columns:
        s = out[c]
        if is_text(s):
            vals = s.dropna()
            if len(vals) and all(isinstance(v, bytes) for v in vals.head(20)):
                out[c] = s.map(lambda v: v.decode("utf-8", "replace") if isinstance(v, bytes) else v)
                s = out[c]
            if strip and len(vals) and all(isinstance(v, str) for v in s.dropna().head(50)):
                out[c] = s.map(lambda v: v.rstrip() if isinstance(v, str) else v)
    out.attrs["labels"] = {k: v for k, v in (labels or {}).items() if v}
    return out


def _csv_dates(df: pd.DataFrame) -> pd.DataFrame:
    """ADaM dates in text files: columns named *DT / *DTM with ISO values become dates."""
    for c in df.columns:
        if not re.search(r"(DT|DTM)$", str(c)) or not is_text(df[c]):
            continue
        vals = df[c].dropna().astype(str)
        if len(vals) and vals.str.match(r"^\d{4}-\d{2}-\d{2}").all():
            df[c] = pd.to_datetime(df[c], errors="coerce")
    return df


def _read_bytes(data: bytes, fname: str):
    """[(name, DataFrame, labels, format)] of one file's bytes."""
    ext = next((e for e in sorted(FORMATS, key=len, reverse=True) if fname.lower().endswith(e)), None)
    if ext is None:
        raise ReadError(f"{fname}: not a format Zeal reads ({', '.join(sorted(set(FORMATS.values())))})")
    fmt = FORMATS[ext]
    name = dataset_name(fname)
    if fmt == "parquet":
        import pyarrow.parquet as pq
        t = pq.read_table(io.BytesIO(data))
        labels = {}
        meta = t.schema.metadata or {}
        if b"zeal.labels" in meta:
            labels = json.loads(meta[b"zeal.labels"])
        for f in t.schema:
            if f.metadata and b"label" in f.metadata:
                labels[f.name] = f.metadata[b"label"].decode()
        return [(name, t.to_pandas(), labels, fmt)]
    if fmt == "feather":
        import pyarrow.feather as pf
        return [(name, pf.read_feather(io.BytesIO(data)), {}, fmt)]
    if fmt in ("sas7bdat", "xpt"):
        return [(name, *_read_sas(data, fmt), fmt)]
    if fmt in ("csv", "tsv"):
        df = pd.read_csv(io.BytesIO(data), sep="," if fmt == "csv" else "\t", keep_default_na=False,
                         na_values=["", "NA"], low_memory=False)
        return [(name, _csv_dates(df), {}, fmt)]
    if fmt == "json":
        obj = json.loads(data.decode("utf-8"))
        labels = {}
        if isinstance(obj, dict) and "data" in obj and isinstance(obj["data"], (list, dict)):
            labels = obj.get("labels") or {}
            obj = obj["data"]
        df = pd.DataFrame(obj)
        return [(name, _csv_dates(df), labels, fmt)]
    if fmt == "xlsx":
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, engine="openpyxl")
        out = []
        for sh, df in sheets.items():
            nm = dataset_name(sh) if len(sheets) > 1 else name
            out.append((nm, _csv_dates(df), {}, fmt))
        return out
    raise ReadError(f"{fname}: unsupported")


def _read_sas(data: bytes, fmt: str):
    import tempfile
    suffix = "." + fmt
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as f:
        f.write(data)
        f.flush()
        try:
            import pyreadstat
            if fmt == "xpt":
                df, meta = pyreadstat.read_xport(f.name)
            else:
                df, meta = pyreadstat.read_sas7bdat(f.name)
            labels = dict(zip(meta.column_names, meta.column_labels or []))
            return df, labels
        except ImportError:
            df = pd.read_sas(f.name, format="xport" if fmt == "xpt" else "sas7bdat", encoding="utf-8")
            return df, {}


def _checks(name: str, df: pd.DataFrame) -> list[dict]:
    out = []
    for col in ("STUDYID", "USUBJID"):
        ok = col in df.columns
        out.append({"check": f"has {col}", "ok": ok, "level": "error" if col == "USUBJID" else "warning"})
    if name == "ADSL" and "USUBJID" in df.columns:
        dup = int(df["USUBJID"].duplicated().sum())
        out.append({"check": "one row per subject", "ok": dup == 0, "level": "error", "detail": f"{dup} repeated" if dup else ""})
    if name != "ADSL" and "USUBJID" in df.columns and "PARAMCD" in df.columns:
        out.append({"check": "BDS: PARAMCD and AVAL", "ok": "AVAL" in df.columns or "AVALC" in df.columns, "level": "warning"})
    return out


def read_files(files: list[tuple[str, bytes]]) -> AdamSet:
    """Files as (file name, bytes): the uploads of the page."""
    if len(files) > MAX_FILES:
        raise ReadError(f"at most {MAX_FILES} files")
    res = AdamSet()
    for fname, data in files:
        try:
            parts = _read_bytes(data, fname)
        except ReadError as e:
            res.report.append({"name": dataset_name(fname), "file": fname, "ok": False, "error": str(e)})
            continue
        except Exception as e:  # noqa: BLE001 - a file that is not what its name says
            res.report.append({"name": dataset_name(fname), "file": fname, "ok": False,
                               "error": f"{fname}: could not be read ({type(e).__name__}: {e})"})
            continue
        for name, df, labels, fmt in parts:
            df = _tidy(df, labels)
            checks = _checks(name, df)
            ok = all(c["ok"] for c in checks if c["level"] == "error")
            res.report.append({"name": name, "file": fname, "format": fmt, "rows": int(len(df)), "cols": int(df.shape[1]),
                               "labels": len(df.attrs.get("labels") or {}), "checks": checks, "ok": ok})
            if ok:
                res.datasets[name] = df
    # placeholder codes (random.cdisc.data-style ADAE / ADCM): readable names
    import warnings
    from . import dictionaries
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        res.datasets = dictionaries.decode(res.datasets)
    for w in caught:
        res.report.append({"name": "", "file": "", "ok": True, "note": str(w.message)})
    return res


def read_adams(source) -> AdamSet:
    """A folder (its files of a known format), one file, or a list of paths."""
    paths = []
    if isinstance(source, (list, tuple)):
        paths = [Path(p) for p in source]
    else:
        p = Path(source).expanduser()
        if p.is_dir():
            paths = sorted(x for x in p.iterdir() if x.is_file() and any(x.name.lower().endswith(e) for e in FORMATS))
        elif p.is_file():
            paths = [p]
        else:
            raise ReadError(f"{source}: no such file or folder")
    if not paths:
        raise ReadError(f"{source}: no file of a format Zeal reads")
    return read_files([(p.name, p.read_bytes()) for p in paths[:MAX_FILES]])


def write_parquet(df: pd.DataFrame, path) -> None:
    """A dataset as parquet with its labels (read back by read_adams())."""
    import pyarrow as pa
    import pyarrow.parquet as pq
    t = pa.Table.from_pandas(df, preserve_index=False)
    meta = dict(t.schema.metadata or {})
    meta[b"zeal.labels"] = json.dumps(df.attrs.get("labels") or {}).encode()
    pq.write_table(t.replace_schema_metadata(meta), path)


def write_xpt(df: pd.DataFrame, path, name="DATA") -> None:
    import pyreadstat
    labels = df.attrs.get("labels") or {}
    out = df.copy()
    for c in out.columns:
        if isinstance(out[c].dtype, pd.CategoricalDtype):
            out[c] = out[c].astype(object)
    pyreadstat.write_xport(out, str(path), table_name=name[:8], column_labels=[labels.get(c, "") for c in out.columns],
                           file_format_version=5)
