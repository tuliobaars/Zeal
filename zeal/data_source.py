# SPDX-License-Identifier: MIT
"""Changing the app's data from the app: the data dialog (the R app's
R/data_source.R, for Zeal's host).

The Data button of the header opens a dialog with five ways to get ADaM data:

    Sample study  one of the six fictitious studies (zeal.studies): Zeal's
                  synthetic patients reshaped into HORIZON-Lung, CARDIA-HF, ...,
                  with their treatment groups, patients, effects and a seed
    Bundled       Zeal's committed study
    Synthetic     a freshly drawn study: a number of subjects and a seed
    Folder        a folder of data files on this machine (parquet, csv, xpt,
                  sas7bdat, ...): source "files"
    Upload        data files from the user's computer, kept in a folder of
                  their own, then read like a folder

The data are loaded and checked against the data contract, pre-processed
and the app is built for them before anything changes: a problem is said in
the dialog and the page stays as it is. Then the page reloads with the new
data, for that browser only: its address carries them (?data=<key>). The
host gives every page the app of its data (``data_app()``); apps are kept in
memory for the session; data chosen in the dialog do not replace the disk
cache of the app's own data. Option data_dialog limits or turns off the
dialog (the Folder tab reads any folder the host can read).
"""
from __future__ import annotations

import hashlib
import random
import re
import urllib.parse
import warnings
from dataclasses import dataclass
from pathlib import Path

from . import ingest, options, pipeline, studies

FORMATS_HINT = ("parquet, csv, xpt, sas7bdat, feather, tsv, json or xlsx, one file per dataset, named after it: "
                "adsl.csv, adae.xpt, adlb.parquet, ... (also adsl_adam.csv).")


class DialogError(ValueError):
    """What the dialog's inputs ask for cannot be done (said in the dialog)."""


def dialog_kinds(x=None) -> list[str]:
    return options.dialog_kinds(x)


def data_key(config: dict) -> str:
    """The key of a data configuration: the `data` of the page's address."""
    return hashlib.sha256(pipeline.data_signature(config).encode()).hexdigest()[:16]


def data_entry(key, memory_env: dict | None = None) -> dict | None:
    """{config, warnings} of a key chosen in this session, or None."""
    if not key:
        return None
    mem = pipeline.THE if memory_env is None else memory_env
    return (mem.get("data_keys") or {}).get(key)


def request_data_key(request) -> str | None:
    """The `data` of a request's query string (a dict with QUERY_STRING, or the string)."""
    q = request.get("QUERY_STRING", "") if isinstance(request, dict) else (request or "")
    q = str(q).lstrip("?")
    if not q:
        return None
    return (urllib.parse.parse_qs(q).get("data") or [None])[0]


def data_build(config: dict):
    """The app of a data configuration (from memory if built), without
    replacing the disk cache of the app's own data."""
    from . import app
    with options.local(cache_disk=False):
        return app.build_app(config["source"], config.get("synthetic"), config.get("parquet_dir"), config.get("data_dir"),
                             config.get("study"), cache_global=False, require_all=config.get("require_all", True))


@dataclass
class Chosen:
    """The app a page gets: `key` None for the app's own data; `lost` when
    the key is no longer known (the host restarted)."""
    app: object
    key: str | None
    lost: bool


def data_app(key, default, build=None) -> Chosen:
    build = build or data_build
    entry = data_entry(key)
    if not key or entry is None:
        return Chosen(default, None, bool(key))
    try:
        a = build(entry["config"])
    except Exception:  # noqa: BLE001 - the data went away: the default data, said so
        return Chosen(default, None, True)
    return Chosen(a, key, False)


def data_ui(default, build=None):
    """The page of the app of the request's data: fn(request) -> page."""
    def ui(request=None):
        chosen = data_app(request_data_key(request or {}), default, build)
        u = getattr(chosen.app, "ui", chosen.app.get("ui") if isinstance(chosen.app, dict) else None)
        return u(request) if callable(u) else u
    return ui


# ---- uploads ---------------------------------------------------------------------------------------

def upload_root() -> Path:
    return Path(options.get()["upload_dir"])


def is_upload_dir(folder) -> bool:
    if not folder:
        return False
    root = str(upload_root().expanduser().resolve())
    return str(Path(folder).expanduser().resolve()).startswith(root)


def save_uploads(files) -> str:
    """Uploaded files ([(name, bytes)], or [{name, datapath}]) kept in a folder
    of their own, under their names; answers the folder."""
    if not files:
        raise DialogError("Choose the files to upload.")
    items = []
    for f in files:
        if isinstance(f, dict):
            items.append((f["name"], Path(f["datapath"]).read_bytes()))
        else:
            items.append((f[0], f[1]))
    named = [(re.sub(r"[^A-Za-z0-9._-]", "_", Path(n).name), b) for n, b in items]
    ok = [(n, b) for n, b in named if n.rsplit(".", 1)[-1].lower() in ingest.adam_data_formats() and "." in n]
    if not ok:
        raise DialogError(f"None of these files is a data file Zeal reads ({', '.join(ingest.adam_data_formats())}).")
    h = hashlib.sha256()
    for n, b in ok:
        h.update(n.encode() + b"\0" + hashlib.md5(b).digest())
    folder = upload_root() / h.hexdigest()[:16]
    folder.mkdir(parents=True, exist_ok=True)
    for n, b in ok:
        (folder / n).write_bytes(b)
    return str(folder)


# ---- the dialog's inputs -> a data configuration ---------------------------------------------------------

def _number(x):
    if x is None or isinstance(x, bool) or x == "":
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if v != v else v


def config_from_input(kind: str, inp: dict) -> dict:
    """The data configuration the dialog's inputs ask for. Inputs: study,
    arms, patients, effect, study_seed (Sample study); n, seed (Synthetic);
    dir (Folder); files (Upload: [(name, bytes)])."""
    inp = inp or {}
    if kind == "study":
        sid = inp.get("study") or next(iter(studies.studies()))
        patients = _number(inp.get("patients"))
        if patients is not None and (patients < 10 or patients != round(patients)):
            raise DialogError("Patients: a whole number, at least 10.")
        arms = _number(inp.get("arms"))
        st = {k: v for k, v in {"id": sid, "arms": None if arms is None else int(arms),
                                 "patients": None if patients is None else int(patients),
                                 "effect": inp.get("effect") or "designed",
                                 "seed": None if _number(inp.get("study_seed")) is None else int(_number(inp.get("study_seed")))}.items()
              if v is not None}
        if patients is not None and patients > 400:  # more patients than the bundled 400: freshly drawn ones
            return ingest.source_config("synthetic", synthetic={"N": int(patients), "seed": st.get("seed", 2025)}, study=st)
        return ingest.source_config("bundled", study=st)
    if kind == "bundled":
        return ingest.source_config("bundled", study=False)
    if kind == "synthetic":
        n = _number(inp.get("n"))
        seed = _number(inp.get("seed"))
        if n is not None and (n < 1 or n != round(n)):
            raise DialogError("Subjects: a whole number, at least 1.")
        syn = {}
        if n is not None:
            syn["N"] = int(n)
        # empty: a new draw (a seed of its own, so the data can be drawn again)
        syn["seed"] = int(seed) if seed is not None else random.SystemRandom().randrange(1, 999999)
        return ingest.source_config("synthetic", synthetic=syn, study=False)
    if kind == "folder":
        d = str(inp.get("dir") or "").strip()
        if not d:
            raise DialogError("Enter the folder of the data files.")
        p = Path(d).expanduser()
        if not p.is_dir():
            raise DialogError(f"There is no such folder on this machine: {p}")
        # a study's own files may hold only some of the datasets: the others are said missing
        return dict(ingest.source_config("files", data_dir=str(p), study=False), require_all=False)
    if kind == "upload":
        return dict(ingest.source_config("files", data_dir=save_uploads(inp.get("files")), study=False), require_all=False)
    raise DialogError(f"Unknown kind of data: {kind}")


def data_prepare(config: dict, memory_env: dict | None = None) -> dict:
    """Load, check and pre-process the data of a configuration and build the
    app: nothing changes unless this works. {key, warnings}."""
    mem = pipeline.THE if memory_env is None else memory_env
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        data_build(config)
    said = list(dict.fromkeys(str(w.message) for w in caught if issubclass(w.category, UserWarning)))
    key = data_key(config)
    keys = dict(mem.get("data_keys") or {})
    keys[key] = {"config": config, "warnings": said}
    mem["data_keys"] = keys
    return {"key": key, "warnings": said}


def dialog_state(config: dict | None, kinds=None, key=None) -> dict:
    """What the dialog shows: the ways offered, the one open, the data now,
    the six studies (the one now checked), the hints."""
    from . import app
    kinds = dialog_kinds() if kinds is None else kinds
    config = config or {"source": "bundled"}
    now = config.get("source", "bundled")
    uploads = bool(config.get("data_dir")) and is_upload_dir(config["data_dir"])
    selected = {"bundled": "bundled", "synthetic": "synthetic", "parquet": "folder",
                "files": "upload" if uploads else "folder"}.get(now, "bundled")
    if config.get("study"):
        selected = "study"
    if kinds and selected not in kinds:
        selected = kinds[0]
    profiles = studies.studies()
    return {
        "kinds": kinds, "selected": selected, "now": app.data_label(config), "key": key, "default": key is not None,
        "studies": [{"id": k, "title": p["title"], "area": p["area"], "phase": p["phase"], "disease": p["disease"],
                     "drug": p["drug"], "arms": p["default_arms"], "max_arms": len(p["arms"]), "patients": p["patients"]}
                    for k, p in profiles.items()],
        "study": (config.get("study") or {}).get("id") or next(iter(profiles)),
        "effects": list(studies.EFFECTS),
        "synthetic": config.get("synthetic") or {"N": ingest.SYNTHETIC_DEFAULTS["N"]},
        "dir": "" if uploads else (config.get("data_dir") or config.get("parquet_dir") or ""),
        "formats": ingest.adam_data_formats(), "hint": FORMATS_HINT,
    }
