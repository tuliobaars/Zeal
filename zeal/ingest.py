# SPDX-License-Identifier: MIT
"""Data ingestion: the raw ADaM datasets of the configured source, checked
against the app's data contract (the R app's R/ingest.R, in Python). No
study-specific manipulation happens here (zeal.preprocess).

Sources
    bundled     the committed study: Zeal's SDTM fixtures (fixtures/sdtm),
                ADSL and ADAE by Zeal's pipelines, the other datasets drawn
                for the same subjects (zeal.tlg.data). Always the same data.
    synthetic   a freshly drawn study: ``synthetic = {"N", "seed", "args"}``
                (N subjects, the seed of every draw, extra generator
                arguments per dataset, e.g. {"ADAE": {"max_n_aes": 2}}). A
                seed of None draws a random seed once per session (said, and
                kept in zeal.options so the reproducible code draws the same).
    parquet     every ADaM parquet file of a folder (adsl.parquet,
                adsl_adam.parquet, ...; other files are left out)
    files       every ADaM data file of a folder, in any format Zeal reads
                (parquet, csv, xpt, sas7bdat, feather, tsv, json, xlsx),
                named like the parquet files; the data dialog's uploads too

Messages (what was read, what is left out) go to the "zeal.data" logger;
problems with the data are warnings (zeal.contract.DataWarning) or errors
(zeal.contract.ContractError, IngestError).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import re
from pathlib import Path

import pandas as pd

from . import contract, options
from .contract import ContractError, DataWarning  # noqa: F401 - re-exported

log = logging.getLogger("zeal.data")

SOURCES = ["bundled", "synthetic", "parquet", "files"]
SYNTHETIC_DEFAULTS = {"N": 400, "seed": 2025}


class IngestError(ValueError):
    """The data source cannot be read as asked."""


def data_sources() -> list[str]:
    return list(SOURCES)


# ---- settings ---------------------------------------------------------------------------------------

def _whole(x) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and x == x and float(x) == round(float(x))


def synthetic_settings(settings: dict | None = None) -> dict:
    """The synthetic source's settings, completed ({"N": 400, "seed": 2025,
    "args": {}}) and checked. A seed given as None: a random seed, drawn once
    and written back to the options (the session draws the same data again)."""
    settings = dict(settings or {})
    random_seed = "seed" in settings and settings["seed"] is None or (
        isinstance(settings.get("seed"), float) and settings["seed"] != settings["seed"])
    given = {k: v for k, v in settings.items() if v is not None and not (isinstance(v, float) and v != v)}
    s = {"N": SYNTHETIC_DEFAULTS["N"], "seed": SYNTHETIC_DEFAULTS["seed"], "args": {}}
    s.update(given)
    if random_seed:
        s["seed"] = random.SystemRandom().randrange(1, 2**31 - 1)
        options.set(synthetic=dict(given, seed=s["seed"]))
        log.info("Random synthetic-data seed: %s (set zeal.options.set(synthetic={'seed': %s}) to reproduce)", s["seed"], s["seed"])
    if not _whole(s["N"]) or s["N"] < 1:
        raise IngestError("synthetic N must be a single positive whole number.")
    if not isinstance(s["seed"], (int, float)) or isinstance(s["seed"], bool) or not _whole(s["seed"]):
        raise IngestError("synthetic seed must be a single number (or None for a random seed).")
    args = s["args"]
    names = list(contract.adam_contract())
    unknown = [k for k in (args if isinstance(args, dict) else {}) if k not in names]
    if not isinstance(args, dict) or unknown:
        raise IngestError(f"synthetic args must be a dict by dataset ({', '.join(names)}). Unknown: {', '.join(unknown)}")
    from .tlg import data as tdata
    takes = tdata.generator_args()
    for ds, kw in args.items():
        bad = [k for k in (kw or {}) if k not in takes.get(ds, set())]
        if bad:
            raise IngestError(f"synthetic args of {ds}: unknown {', '.join(bad)} (it takes {', '.join(sorted(takes.get(ds, set()))) or 'none'})")
    return {"N": int(s["N"]), "seed": int(s["seed"]), "args": {k: dict(v or {}) for k, v in args.items()}}


def source_config(source: str | None = None, synthetic: dict | None = None, parquet_dir=None, data_dir=None,
                  study=None) -> dict:
    """The data source's settings, resolved and normalised (R: source_config())."""
    from . import studies
    o = options.get()
    source = o["data_source"] if source is None else source
    if source not in SOURCES:
        raise IngestError(f"'source' should be one of {', '.join(repr(s) for s in SOURCES)}, not {source!r}")
    synthetic = o["synthetic"] if synthetic is None else synthetic
    parquet_dir = o["parquet_dir"] if parquet_dir is None else parquet_dir
    data_dir = o["data_dir"] if data_dir is None else data_dir
    study = o["study"] if study is None else study
    if source == "files" and not data_dir:
        raise IngestError("The files data source needs a folder: data_dir (option data_dir).")
    st = studies.study_settings(study)
    if st is not None and source not in ("bundled", "synthetic"):
        raise IngestError('Sample studies are built from synthetic data (source "bundled" or "synthetic"); '
                          "your own data are never reshaped.")
    out = {"source": source}
    if source == "synthetic":
        out["synthetic"] = synthetic_settings(synthetic)
    if source == "parquet":
        out["parquet_dir"] = str(Path(parquet_dir).expanduser().resolve())
    if source == "files":
        out["data_dir"] = str(Path(data_dir).expanduser().resolve())
    if st is not None:
        out["study"] = st
    return out


def _listing(files: dict) -> str:
    parts = []
    for name, f in sorted(files.items()):
        st = os.stat(f)
        parts.append(f"{Path(f).name} {st.st_size} {st.st_mtime_ns}")
    return ";".join(parts)


def source_fingerprint(config: dict) -> str:
    """What the source's data depend on: its settings, the generator's
    version, the files' names, sizes and times; a study's settings and its
    profiles."""
    from . import studies
    from .tlg import data as tdata
    src = config["source"]
    if src == "bundled":
        out = f"bundled {tdata.SEED} {_fixtures_version()}"
    elif src == "synthetic":
        out = f"synthetic {tdata.SEED} {json.dumps(config['synthetic'], sort_keys=True)}"
    elif src == "parquet":
        out = f"parquet {config['parquet_dir']} {_listing(adam_parquet_files(config['parquet_dir']))}"
    else:
        out = f"files {config['data_dir']} {_listing(adam_data_files(config['data_dir']))}"
    if config.get("study"):
        out += " study " + json.dumps(config["study"], sort_keys=True) + " " + studies.spec_hash()
    return out


def _fixtures_version() -> str:
    from .paths import FIXTURES
    m = Path(options.get()["sdtm_dir"] or FIXTURES) / "manifest.json"
    return hashlib.sha1(m.read_bytes()).hexdigest()[:12] if m.exists() else "none"


# ---- ingestion -----------------------------------------------------------------------------------

def ingest_adam(source: str | None = None, synthetic: dict | None = None, parquet_dir=None, data_dir=None,
                require_all: bool = True) -> dict:
    """The raw datasets of a source, checked against the contract (an error
    names every problem), the app's default selections checked (a warning).
    `require_all=False`: a folder may hold only some of the datasets."""
    cfg = source_config(source, synthetic, parquet_dir, data_dir, study=False)
    raw = {"bundled": ingest_bundled, "synthetic": lambda: ingest_synthetic(cfg["synthetic"]),
           "parquet": lambda: ingest_parquet(cfg["parquet_dir"]), "files": lambda: ingest_files(cfg["data_dir"])}[cfg["source"]]()
    extra = [k for k in raw if k not in contract.adam_contract()]
    if extra:
        log.info("Datasets read but not used by the app: %s", ", ".join(extra))
    contract.validate_adam(raw, require_all=require_all)
    missing = [d for d in contract.adam_contract() if d not in raw]
    if missing:  # require_all=False: said, not stopped
        import warnings
        warnings.warn("Datasets the app's modules use are not in these data (the templates that read them will say so): "
                      + ", ".join(missing), DataWarning, stacklevel=2)
    contract.check_app_defaults(raw, [d for d in contract.adam_app_defaults() if require_all or d[0] in raw])
    return raw


def _copy(raw: dict) -> dict:
    out = {}
    for k, v in raw.items():
        c = v.copy()
        c.attrs = json.loads(json.dumps(v.attrs, default=str))
        out[k] = c
    return out


def ingest_bundled() -> dict:
    """The committed study's raw datasets (a copy: callers may change them);
    option sdtm_dir: the bundled study from other SDTM files."""
    from .tlg import data as tdata
    return _copy(tdata.bundled_raw(options.get()["sdtm_dir"]))


def ingest_synthetic(settings: dict | None = None) -> dict:
    """A freshly drawn study: N subjects, every draw from `seed`, `args` per dataset."""
    from .tlg import data as tdata
    s = synthetic_settings(settings)
    return tdata.synthetic_raw(s["N"], s["seed"], s["args"])


# ---- parquet folders -----------------------------------------------------------------------------

def adam_name_from_file(path) -> str | list[str]:
    """The dataset of a parquet file: adsl.parquet / adsl_adam.parquet -> ADSL ('' if none)."""
    if isinstance(path, (list, tuple)):
        return [adam_name_from_file(p) for p in path]
    base = Path(str(path)).name
    return re.sub(r"_?adam\.parquet$|\.parquet$", "", base, flags=re.I).upper()


def adam_parquet_files(folder) -> dict:
    """{dataset: path} of the ADaM parquet files of a folder."""
    folder = Path(folder)
    if not folder.is_dir():
        raise IngestError(f"Parquet folder not found: {folder}")
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() == ".parquet")
    named = [(adam_name_from_file(p), p) for p in files]
    named = [(n, p) for n, p in named if re.fullmatch(r"AD[A-Z0-9_]+", n)]
    if not named:
        raise IngestError(f"No ADaM parquet files (ad*.parquet or ad*_adam.parquet) in: {folder}")
    dup = sorted({n for n, _ in named if sum(1 for m, _ in named if m == n) > 1})
    if dup:
        raise IngestError(f"More than one parquet file for: {', '.join(dup)} in {folder}")
    return {n: str(p) for n, p in named}


def require_arrow(available: bool | None = None) -> None:
    """The parquet source needs pyarrow: say how to install it."""
    if available is None:
        try:
            import pyarrow  # noqa: F401
            available = True
        except ImportError:
            available = False
    if not available:
        raise IngestError("The parquet data source needs the 'pyarrow' package. Install it with:\n"
                          "  python3 -m pip install pyarrow")


def ingest_parquet(folder) -> dict:
    require_arrow()
    return {n: read_adam_file(p) for n, p in adam_parquet_files(folder).items()}


# ---- a folder of data files (also the dialog's uploads) ------------------------------------------------

def adam_data_formats() -> list[str]:
    return ["parquet", "csv", "xpt", "sas7bdat", "feather", "tsv", "json", "xlsx"]


def adam_name_from_data_file(path) -> str | list[str]:
    """adsl.csv / adae_adam.XPT -> ADSL / ADAE."""
    if isinstance(path, (list, tuple)):
        return [adam_name_from_data_file(p) for p in path]
    base = re.sub(r"\.[^.]+$", "", Path(str(path)).name)
    return re.sub(r"_?adam$", "", base, flags=re.I).upper()


def adam_data_files(folder) -> dict:
    """{dataset: path} of the ADaM data files of a folder."""
    if folder is None or not Path(folder).is_dir():
        raise IngestError(f"Data folder not found: {folder if folder is not None else '(none)'}")
    folder = Path(folder)
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower().lstrip(".") in adam_data_formats())
    named = [(adam_name_from_data_file(p), p) for p in files]
    named = [(n, p) for n, p in named if re.fullmatch(r"AD[A-Z0-9_]+", n)]
    if not named:
        raise IngestError("No ADaM data files (adsl.parquet, adsl.csv, adsl.xpt, adsl.sas7bdat, ...) in: " + str(folder))
    dup = sorted({n for n, _ in named if sum(1 for m, _ in named if m == n) > 1})
    if dup:
        raise IngestError(f"More than one file for: {', '.join(dup)} in {folder}")
    return {n: str(p) for n, p in named}


def read_adam_file(path) -> pd.DataFrame:
    """One ADaM data file as a data frame, its column labels in attrs["labels"]
    (SAS formats are not kept; ISO dates of *DT / *DTM columns become dates)."""
    from .tlg import io as zio
    p = Path(path)
    try:
        parts = zio._read_bytes(p.read_bytes(), p.name)
    except zio.ReadError as e:
        raise IngestError(f"Unknown data file format: {p.name}") from e
    name, df, labels, fmt = parts[0]
    if not isinstance(df, pd.DataFrame):
        raise IngestError(f"{p.name} does not hold a data frame.")
    df = zio._tidy(df, labels, strip=fmt in ("sas7bdat", "xpt"))
    return df


def ingest_files(folder) -> dict:
    out = {}
    for n, f in adam_data_files(folder).items():
        try:
            out[n] = read_adam_file(f)
        except Exception as e:  # noqa: BLE001 - said with the file's name
            raise IngestError(f"Could not read {Path(f).name}: {e}") from e
    return out


def export_adam_parquet(datasets: dict, folder, overwrite: bool = False) -> dict:
    """Each dataset as <name>.parquet (labels kept), the layout the parquet
    source reads: freeze a synthetic draw, hand the data to other tools."""
    require_arrow()
    from .tlg import io as zio
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    paths = {n: folder / f"{n.lower()}.parquet" for n in datasets}
    there = [p.name for p in paths.values() if p.exists()]
    if there and not overwrite:
        raise IngestError(f"Files already exist (use overwrite=True): {', '.join(there)}")
    for n, df in datasets.items():
        out = df.copy()
        out.attrs = dict(df.attrs)
        zio.write_parquet(out, paths[n])
    return {n: str(p) for n, p in paths.items()}
