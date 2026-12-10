# SPDX-License-Identifier: MIT
"""Pure-Python clinical data ingestion for raw EDC, SDTM, and ADaM CSV datasets."""
from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

from . import contracts, fixtures, graph, runner, sdtm
from .contracts import ContractError, DataWarning  # noqa: F401
from .table import Table

SOURCES = ["bundled", "synthetic", "raw_edc", "csv"]
SYNTHETIC_DEFAULTS = {"N": 24, "seed": 2026}


class IngestError(ValueError):
    """Raised when a clinical data source cannot be configured or loaded."""


def _is_whole(x: Any) -> bool:
    return (
        isinstance(x, (int, float))
        and not isinstance(x, bool)
        and x == x
        and float(x) == round(float(x))
    )


def synthetic_settings(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    """Validate and fill defaults for synthetic study generation.

    ``N`` subjects and ``seed``; optional ``domains``: ``"v1"`` (the default: DM and AE,
    as in version 1), ``"all"`` (every SDTM domain and SUPPDM) or a list of domains
    (``["EX", "LB"]``, DM always included). ``domains`` is kept only when given.
    """
    s: dict[str, Any] = dict(SYNTHETIC_DEFAULTS)
    for k, v in (settings or {}).items():
        if v is not None:
            s[k] = v
    if not _is_whole(s["N"]) or int(s["N"]) < 1:
        raise IngestError("synthetic N must be a single positive whole number.")
    if not _is_whole(s["seed"]):
        raise IngestError("synthetic seed must be a single whole number.")
    out: dict[str, Any] = {"N": int(s["N"]), "seed": int(s["seed"])}
    if "domains" in s:
        out["domains"] = _synthetic_domains(s["domains"])
    return out


def _synthetic_domains(value: Any) -> str | list[str]:
    if isinstance(value, str) and value.strip().lower() in ("v1", "all"):
        return value.strip().lower()
    items = value.split(",") if isinstance(value, str) else value
    if not isinstance(items, (list, tuple)) or not items:
        raise IngestError("synthetic domains must be 'v1', 'all' or a list of SDTM domains.")
    known = set(sdtm.sdtm_domain_codes()) | {"SUPPDM"}
    doms = [str(d).strip().upper() for d in items if str(d).strip()]
    bad = [d for d in doms if d not in known]
    if bad:
        raise IngestError(f"unknown SDTM domain(s) for synthetic data: {', '.join(bad)}")
    return ["DM", *(d for d in dict.fromkeys(doms) if d != "DM")]


def _raw_for(raw: dict[str, Table], domains: str | list[str]) -> dict[str, Table]:
    """The raw extracts synthetic SDTM ``domains`` are mapped from (``v1``: DM and AE)."""
    if domains == "all":
        return raw
    doms = ["DM", "AE"] if domains == "v1" else list(domains)
    names = {f"RAW_{d}" for d in doms} | ({"RAW_RAND", "RAW_BIOMARKER"} if "SUPPDM" in doms else set())
    return {k: v for k, v in raw.items() if k in names}


def source_config(
    source: str = "bundled",
    *,
    synthetic: dict[str, Any] | None = None,
    data_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Normalize and validate an ingestion source configuration."""
    if source not in SOURCES:
        raise IngestError(f"'source' should be one of {', '.join(repr(s) for s in SOURCES)}, not {source!r}")
    out: dict[str, Any] = {"source": source}
    if source == "synthetic":
        out["synthetic"] = synthetic_settings(synthetic)
    elif source in ("csv", "raw_edc"):
        if not data_dir:
            raise IngestError(f"The {source} data source needs a folder: data_dir.")
        out["data_dir"] = str(Path(data_dir).expanduser().resolve())
    return out


def _listing(files: dict[str, str]) -> str:
    parts = []
    for _, f in sorted(files.items()):
        st = os.stat(f)
        parts.append(f"{Path(f).name} {st.st_size} {st.st_mtime_ns}")
    return ";".join(parts)


def adam_name_from_file(path: str | Path) -> str:
    """Derive canonical dataset name: ``adsl.csv`` or ``adsl_adam.csv`` -> ``ADSL``."""
    stem = re.sub(r"\.[^.]+$", "", Path(str(path)).name)
    return re.sub(r"_?adam$", "", stem, flags=re.I).upper()


SDTM_PATTERN = r"(" + "|".join(sdtm.sdtm_domain_codes()) + r"|SUPPDM)"


def csv_data_files(folder: str | Path, *, pattern: str = r"(AD[A-Z0-9_]+|" + SDTM_PATTERN[1:]) -> dict[str, str]:
    """Discover clinical CSV files in a directory and return ``{DATASET: path}``."""
    root = Path(folder)
    if not root.is_dir():
        raise IngestError(f"Data folder not found: {root}")
    files = sorted(p for p in root.iterdir() if p.is_file() and p.suffix.lower() == ".csv")
    named = [(adam_name_from_file(p), p) for p in files]
    named = [(n, p) for n, p in named if re.fullmatch(pattern, n)]
    if not named:
        raise IngestError(f"No matching clinical CSV files in: {root}")
    counts: dict[str, int] = {}
    for n, _ in named:
        counts[n] = counts.get(n, 0) + 1
    dups = sorted(n for n, c in counts.items() if c > 1)
    if dups:
        raise IngestError(f"More than one CSV file for: {', '.join(dups)} in {root}")
    return {n: str(p) for n, p in named}


def source_fingerprint(config: dict[str, Any]) -> str:
    """Compute a deterministic fingerprint of a configured source."""
    src = config["source"]
    if src == "bundled":
        m = fixtures.SDTM_DIR / "manifest.json"
        ver = hashlib.sha1(m.read_bytes()).hexdigest()[:12] if m.exists() else "none"
        return f"bundled {ver}"
    if src == "synthetic":
        return f"synthetic {json.dumps(config['synthetic'], sort_keys=True)}"
    if src == "raw_edc":
        files = {
            p.stem.upper(): str(p)
            for p in sorted(Path(config["data_dir"]).glob("raw_*.csv"))
        }
        return f"raw_edc {config['data_dir']} {_listing(files)}"
    return f"csv {config['data_dir']} {_listing(csv_data_files(config['data_dir']))}"


def ingest_raw_edc(folder: str | Path | None = None, *, require_ae: bool = True) -> dict[str, Table]:
    """Load raw synthetic EDC CSVs (from ``fixtures/raw_edc`` by default)."""
    try:
        if folder is None:
            return fixtures.read_raw_edc_fixtures()
        return sdtm.load_raw_edc(folder, require_ae=require_ae, extracts="all")
    except sdtm.EDCLoadError as exc:
        raise IngestError(str(exc)) from exc


def ingest_sdtm(
    source: str = "bundled",
    *,
    synthetic: dict[str, Any] | None = None,
    data_dir: str | Path | None = None,
    validate: bool = True,
) -> dict[str, Table]:
    """Load SDTM domains from bundled fixtures, synthetic raw EDC mapping, or raw EDC folder."""
    cfg = source_config(source, synthetic=synthetic, data_dir=data_dir)
    if cfg["source"] == "bundled":
        out = fixtures.read_sdtm_fixtures()
    elif cfg["source"] == "synthetic":
        s = cfg["synthetic"]
        raw = fixtures.generate_raw_edc(n_subjects=s["N"], seed=s["seed"])
        out = sdtm.map_raw_to_sdtm(_raw_for(raw, s.get("domains", "v1")))
    elif cfg["source"] == "raw_edc":
        raw = ingest_raw_edc(cfg["data_dir"])
        out = sdtm.map_raw_to_sdtm(raw)
    else:
        files = csv_data_files(cfg["data_dir"], pattern=SDTM_PATTERN)
        out = {name: Table.from_csv(path, dataset=name) for name, path in files.items()}
    if validate:
        contract = contracts.sdtm_contract(tuple(d for d in sdtm.sdtm_domain_codes() if d in out))
        contracts.validate_sdtm(out, contract=contract, require_all=False)
    return out


def ingest_csv_folder(folder: str | Path) -> dict[str, Table]:
    """Load ADaM CSV datasets from a folder."""
    files = csv_data_files(folder, pattern=r"AD[A-Z0-9_]+")
    return {name: Table.from_csv(path, dataset=name) for name, path in files.items()}


def ingest_adam(
    source: str = "bundled",
    *,
    data_dir: str | Path | None = None,
    require_all: bool = False,
) -> dict[str, Table]:
    """Ingest ADaM datasets (built from bundled SDTM via Zeal pipelines, or read from CSVs)."""
    cfg = source_config(source, data_dir=data_dir)
    if cfg["source"] == "bundled":
        sdtm_data = fixtures.read_sdtm_fixtures()
        res_adsl = runner.run(graph.adsl_graph(), sdtm_data)
        adsl = res_adsl.result
        if adsl is None:
            raise IngestError("Bundled ADSL pipeline failed to produce output.")
        res_adae = runner.run(graph.adae_graph(), dict(sdtm_data, ADSL=adsl))
        adae = res_adae.result
        if adae is None:
            raise IngestError("Bundled ADAE pipeline failed to produce output.")
        raw = {"ADSL": adsl, "ADAE": adae}
    elif cfg["source"] == "csv":
        raw = ingest_csv_folder(cfg["data_dir"])
    else:
        raise IngestError(f"ADaM ingestion supports 'bundled' or 'csv', not {cfg['source']!r}")

    contracts.validate_adam(raw, require_all=require_all)
    defaults = [d for d in contracts.adam_app_defaults() if require_all or d[0] in raw]
    contracts.check_app_defaults(raw, defaults)
    return raw
