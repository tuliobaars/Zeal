# SPDX-License-Identifier: MIT
"""Pure-stdlib dataset ingestion for CSV, TSV, JSON, NDJSON and SAS XPORT (v5) files."""
from __future__ import annotations

import csv
import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from .models import DatasetSchema, DatasetTable
from .specs import variable_labels_map

SUPPORTED_FORMATS = ("csv", "tsv", "json", "ndjson", "jsonl", "xpt")
_ADAM_NAME_RE = re.compile(r"^AD[A-Z0-9_]+$")
_MISSING_STRINGS = frozenset({"", "NA", "N/A", "NULL", "None", "null", "NaN", "nan"})


class IngestError(ValueError):
    """Raised when a dataset file or directory cannot be ingested."""


def adam_name_from_data_file(path: str | Path) -> str:
    """Derive canonical dataset name from filename (e.g., adsl_adam.csv -> ADSL)."""
    base = re.sub(r"\.[^.]+$", "", Path(str(path)).name)
    return re.sub(r"_?adam$", "", base, flags=re.IGNORECASE).upper()


def adam_data_files(folder: str | Path) -> dict[str, str]:
    """Discover ADaM dataset files (ad*.csv, ad*.json, etc.) in a folder."""
    if folder is None:
        raise IngestError("Data folder not found: (none)")
    root = Path(folder)
    if not root.is_dir():
        raise IngestError(f"Data folder not found: {root}")
    files = sorted(
        p for p in root.iterdir()
        if p.is_file() and p.suffix.lower().lstrip(".") in SUPPORTED_FORMATS
    )
    named = [(adam_name_from_data_file(p), p) for p in files]
    named = [(n, p) for n, p in named if _ADAM_NAME_RE.fullmatch(n)]
    if not named:
        raise IngestError(
            f"No ADaM data files (adsl.csv, adae.json, ...) found in: {root}"
        )
    seen: dict[str, int] = {}
    for n, _ in named:
        seen[n] = seen.get(n, 0) + 1
    dups = sorted(n for n, count in seen.items() if count > 1)
    if dups:
        raise IngestError(f"More than one file for: {', '.join(dups)} in {root}")
    return {n: str(p) for n, p in named}


def folder_fingerprint(folder: str | Path) -> str:
    """Deterministic fingerprint of all ADaM files in a folder."""
    files = adam_data_files(folder)
    hasher = hashlib.sha256()
    for name, fpath in sorted(files.items()):
        p = Path(fpath)
        st = os.stat(p)
        hasher.update(f"{name}:{p.name}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))
        hasher.update(p.read_bytes())
    return hasher.hexdigest()[:16]


def file_sha256(path: str | Path) -> str:
    """Return SHA-256 hex digest of a single file."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _coerce_value(raw: Any, dtype: str, *, blank_as_none: bool = True) -> Any:
    if raw is None:
        return None
    if isinstance(raw, str):
        text = raw.strip()
        if blank_as_none and text in ("",):
            return None
        if dtype == "text":
            return raw
        if text in _MISSING_STRINGS:
            return None
        if dtype == "integer":
            try:
                fval = float(text)
                if fval.is_integer():
                    return int(fval)
                return raw
            except ValueError:
                return raw
        if dtype == "float":
            try:
                return float(text)
            except ValueError:
                return raw
        if dtype == "boolean":
            low = text.lower()
            if low in ("true", "1", "yes", "y"):
                return True
            if low in ("false", "0", "no", "n"):
                return False
            return raw
        if dtype in ("date", "datetime"):
            return text
        return raw
    if dtype == "integer" and isinstance(raw, float) and raw.is_integer():
        return int(raw)
    if dtype == "float" and isinstance(raw, int) and not isinstance(raw, bool):
        return float(raw)
    return raw


def _parse_delimited(
    path: Path,
    delimiter: str,
    *,
    blank_as_none: bool = True,
    strip_whitespace: bool = False,
) -> tuple[list[str], list[dict[str, Any]]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle, delimiter=delimiter)
        if reader.fieldnames is None:
            raise IngestError(f"File has no header row: {path.name}")
        columns = [c.strip() for c in reader.fieldnames if c is not None]
        rows: list[dict[str, Any]] = []
        for raw_row in reader:
            row: dict[str, Any] = {}
            for orig_col, clean_col in zip(reader.fieldnames, columns):
                val = raw_row.get(orig_col)
                if isinstance(val, str):
                    if strip_whitespace:
                        val = val.strip()
                    if blank_as_none and val == "":
                        val = None
                row[clean_col] = val
            rows.append(row)
        return columns, rows


def _parse_json_payload(payload: Any, source_name: str) -> tuple[list[str], list[dict[str, Any]], dict[str, str], dict[str, Any]]:
    labels: dict[str, str] = {}
    meta: dict[str, Any] = {}
    if isinstance(payload, list):
        if not payload:
            return [], [], labels, meta
        if not all(isinstance(r, dict) for r in payload):
            raise IngestError(f"JSON array in {source_name} must contain objects (records).")
        cols: list[str] = []
        seen: set[str] = set()
        for rec in payload:
            for k in rec:
                if k not in seen:
                    seen.add(k)
                    cols.append(k)
        return cols, [dict(r) for r in payload], labels, meta

    if isinstance(payload, dict):
        if "labels" in payload and isinstance(payload["labels"], dict):
            labels = {str(k): str(v) for k, v in payload["labels"].items()}
        if "metadata" in payload and isinstance(payload["metadata"], dict):
            meta = dict(payload["metadata"])
        if "rows" in payload and isinstance(payload["rows"], list):
            raw_rows = payload["rows"]
            explicit_cols = payload.get("columns")
            if raw_rows and isinstance(raw_rows[0], list):
                if not isinstance(explicit_cols, list):
                    raise IngestError(f"Row-array JSON in {source_name} requires 'columns'.")
                cols = [str(c) for c in explicit_cols]
                rows = [dict(zip(cols, r)) for r in raw_rows]
                return cols, rows, labels, meta
            if all(isinstance(r, dict) for r in raw_rows):
                cols = [str(c) for c in explicit_cols] if isinstance(explicit_cols, list) else []
                seen = set(cols)
                for rec in raw_rows:
                    for k in rec:
                        if k not in seen:
                            seen.add(k)
                            cols.append(k)
                return cols, [dict(r) for r in raw_rows], labels, meta
        if "records" in payload and isinstance(payload["records"], list):
            return _parse_json_payload(payload["records"], source_name)
        # Column-oriented dict: {"USUBJID": [...], "AGE": [...]}
        if payload and all(isinstance(v, list) for v in payload.values()):
            cols = [str(k) for k in payload.keys()]
            lengths = {len(v) for v in payload.values()}
            if len(lengths) > 1:
                raise IngestError(f"Column-oriented JSON in {source_name} has unequal column lengths.")
            nrows = next(iter(lengths)) if lengths else 0
            rows = [{c: payload[c][i] for c in cols} for i in range(nrows)]
            return cols, rows, labels, meta

    raise IngestError(f"Unsupported JSON structure in {source_name}.")


def read_dataset(
    path: str | Path,
    *,
    name: str | None = None,
    schema: DatasetSchema | None = None,
    blank_as_none: bool = True,
    strip_whitespace: bool = False,
) -> DatasetTable:
    """Read a CSV, TSV, JSON, or NDJSON file into a pure-Python DatasetTable."""
    p = Path(path)
    if not p.is_file():
        raise IngestError(f"Dataset file not found: {p}")

    ext = p.suffix.lower().lstrip(".")
    if ext not in SUPPORTED_FORMATS:
        raise IngestError(
            f"Unsupported dataset format '.{ext}' for {p.name}. "
            f"Supported: {', '.join(SUPPORTED_FORMATS)}"
        )

    ds_name = (name or adam_name_from_data_file(p)).upper()
    labels: dict[str, str] = {}
    meta: dict[str, Any] = {"source_path": str(p), "format": ext}

    try:
        if ext == "csv":
            cols, rows = _parse_delimited(
                p, ",", blank_as_none=blank_as_none, strip_whitespace=strip_whitespace
            )
        elif ext == "tsv":
            cols, rows = _parse_delimited(
                p, "\t", blank_as_none=blank_as_none, strip_whitespace=strip_whitespace
            )
        elif ext == "json":
            payload = json.loads(p.read_text(encoding="utf-8"))
            cols, rows, labels, extra_meta = _parse_json_payload(payload, p.name)
            meta.update(extra_meta)
        elif ext == "xpt":
            from .xport import read_xpt

            member = read_xpt(p)
            cols, rows = member["columns"], member["rows"]
            labels = dict(member["labels"])
            meta.update({"xpt_member": member["name"], "xpt_label": member["label"],
                         "xpt_formats": member["formats"], "xpt_members": member["members"]})
        else:  # ndjson / jsonl
            records = [
                json.loads(line)
                for line in p.read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            cols, rows, labels, extra_meta = _parse_json_payload(records, p.name)
            meta.update(extra_meta)
    except IngestError:
        raise
    except Exception as exc:
        raise IngestError(f"Could not read {p.name}: {exc}") from exc

    if schema is not None:
        col_specs = schema.column_map()
        coerced_rows: list[dict[str, Any]] = []
        for row in rows:
            new_row: dict[str, Any] = {}
            for col in cols:
                spec = col_specs.get(col)
                if spec is not None:
                    new_row[col] = _coerce_value(
                        row.get(col), spec.dtype, blank_as_none=blank_as_none
                    )
                else:
                    new_row[col] = row.get(col)
            coerced_rows.append(new_row)
        rows = coerced_rows
        for col_spec in schema.columns:
            if col_spec.label and col_spec.name not in labels:
                labels[col_spec.name] = col_spec.label
    else:
        default_labels = variable_labels_map(ds_name)
        for c in cols:
            if c in default_labels and c not in labels:
                labels[c] = default_labels[c]

    return DatasetTable(
        name=ds_name,
        columns=cols,
        rows=rows,
        labels=labels,
        metadata=meta,
    )


def ingest_folder(
    folder: str | Path,
    *,
    schemas: dict[str, DatasetSchema] | None = None,
    blank_as_none: bool = True,
    strip_whitespace: bool = False,
) -> dict[str, DatasetTable]:
    """Ingest all discovered ADaM dataset files from a folder."""
    files = adam_data_files(folder)
    out: dict[str, DatasetTable] = {}
    for ds_name, file_path in files.items():
        ds_schema = schemas.get(ds_name) if schemas else None
        out[ds_name] = read_dataset(
            file_path,
            name=ds_name,
            schema=ds_schema,
            blank_as_none=blank_as_none,
            strip_whitespace=strip_whitespace,
        )
    return out


def write_dataset_csv(table: DatasetTable, path: str | Path) -> Path:
    """Write a DatasetTable to a UTF-8 CSV file."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=table.columns, extrasaction="ignore")
        writer.writeheader()
        for row in table.rows:
            writer.writerow({
                c: "" if row.get(c) is None else row.get(c)
                for c in table.columns
            })
    return p


def write_dataset_json(table: DatasetTable, path: str | Path, *, records_only: bool = False) -> Path:
    """Write a DatasetTable to a JSON file (either full table envelope or records list)."""
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    payload: Any = table.to_records() if records_only else table.to_dict()
    p.write_text(json.dumps(payload, indent=2, default=str) + "\n", encoding="utf-8")
    return p


def ingest_any_folder(folder: str | Path) -> dict[str, DatasetTable]:
    """Ingest every dataset file of a folder (ADaM or not, e.g. SDTM ``dm.xpt``, ``lb.csv``).

    Dataset names come from the file names; ``manifest.json`` / ``study.json`` are skipped.
    """
    root = Path(folder)
    if not root.is_dir():
        raise IngestError(f"Data folder not found: {root}")
    files = sorted(
        p for p in root.iterdir()
        if p.is_file() and p.suffix.lower().lstrip(".") in SUPPORTED_FORMATS
        and p.name.lower() not in ("manifest.json", "study.json")
    )
    if not files:
        raise IngestError(f"No dataset files ({', '.join(SUPPORTED_FORMATS)}) found in: {root}")
    out: dict[str, DatasetTable] = {}
    for path in files:
        name = adam_name_from_data_file(path)
        if name in out:
            raise IngestError(f"More than one file for {name} in {root}")
        out[name] = read_dataset(path, name=name)
    return out


def write_dataset_xpt(table: DatasetTable, path: str | Path) -> Path:
    """Write a DatasetTable as a SAS XPORT v5 file (names up to 8 characters)."""
    from .xport import write_xpt

    return write_xpt(table.columns, table.rows, path, name=table.name[:8], labels=table.labels,
                     label=str(table.metadata.get("label", ""))[:40])
