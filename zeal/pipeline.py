# SPDX-License-Identifier: MIT
"""The data pipeline: ingestion -> pre-processing -> (sample study) -> cache
(the R app's R/data_pipeline.R, in Python).

``load_data()`` is the single entry point to the app's data. It answers the
analysis-ready datasets from the first cache still valid:

  1. session memory (``THE``, this module's own dict, not the caller's
     globals; the last few sources are kept by signature, so switching
     between them in the data dialog is instant),
  2. disk (``zeal_adam.pkl`` in ``cache_dir``: survives restarts),
  3. a fresh build: ``ingest_adam()``, ``preprocess_adam()``, then the
     sample study if asked for, which is cached.

Data loaded from the data dialog skip the disk cache (option cache_disk),
which keeps the data the app starts with. A cache is used only if its
signature matches: the data-producing code (Zeal's version and the source
of every function that makes data) and the source (its kind and settings,
the files' names, sizes and times).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import inspect
import logging
import pickle
import time
from pathlib import Path

from . import ingest, options, preprocess, studies

log = logging.getLogger("zeal.data")

THE: dict = {}  # the session's memory: data_cache, data_caches, app_cache, app_caches, data_keys
CACHE_FILE = "zeal_adam.pkl"
CACHE_VERSION = 3
KEEP_SOURCES = 3


def _global_env() -> dict:
    import __main__
    return vars(__main__)


def code_fingerprint() -> str:
    """A hash of Zeal's version and of the code of every module that makes the data."""
    from . import __version__, adae, adam, adlb, contract, fixtures, pipelines
    from .tlg import data as tdata, dictionaries
    h = hashlib.sha256(__version__.encode())
    # the derivations too (adam, adae, adlb): a rule changed is data changed
    for mod in (ingest, preprocess, studies, contract, fixtures, pipelines, adam, adae, adlb, tdata, dictionaries):
        h.update(inspect.getsource(mod).encode())
    return h.hexdigest()[:32]


def data_signature(config: dict | None = None, code: str | None = None, cache_version: int = CACHE_VERSION) -> str:
    """Changes whenever the data-producing code or the source changes."""
    config = ingest.source_config() if config is None else config
    code = code_fingerprint() if code is None else code
    return "|".join([str(cache_version), code, ingest.source_fingerprint(config)])


def load_data(source=None, synthetic=None, parquet_dir=None, use_cache=None, refresh=None, cache_global=None,
              cache_dir=None, global_env: dict | None = None, memory_env: dict | None = None, data_dir=None, study=None,
              require_all: bool = True) -> dict:
    """{"datasets", "meta", "source", "signature", "created"}: the analysis-ready data."""
    o = options.get()
    use_cache = o["use_cache"] if use_cache is None else use_cache
    refresh = o["refresh_cache"] if refresh is None else refresh
    cache_global = o["cache_global"] if cache_global is None else cache_global
    cache_dir = Path(o["cache_dir"] if cache_dir is None else cache_dir)
    memory_env = THE if memory_env is None else memory_env
    global_env = _global_env() if global_env is None else global_env
    t0 = time.perf_counter()
    config = ingest.source_config(source, synthetic, parquet_dir, data_dir, study)
    signature = data_signature(config)
    cache_file = cache_dir / CACHE_FILE
    use_disk = o["cache_disk"] is not False
    result = None
    where = ""
    if use_cache and not refresh:
        mem = memory_env.get("data_cache")
        recent = (memory_env.get("data_caches") or {}).get(signature)
        if isinstance(mem, dict) and mem.get("signature") == signature:
            result, where = mem, "session memory cache"
        elif isinstance(recent, dict) and recent.get("signature") == signature:
            result, where = recent, "session memory cache"
        elif use_disk and cache_file.exists():
            try:
                with open(cache_file, "rb") as f:
                    disk = pickle.load(f)
            except Exception:  # noqa: BLE001 - a broken cache is ignored, then rebuilt
                disk = None
            if isinstance(disk, dict) and disk.get("signature") == signature:
                result, where = disk, f"disk cache '{cache_file}'"
    if result is None:
        raw = ingest.ingest_adam(config["source"], config.get("synthetic"), config.get("parquet_dir"),
                                 config.get("data_dir"), require_all=require_all)
        result = preprocess.preprocess_adam(raw)
        if config.get("study"):
            result = studies.study_apply(result, config["study"])
        result["source"] = config
        result["signature"] = signature
        result["created"] = dt.datetime.now().isoformat(timespec="seconds")
        extra = f" + sample study {config['study']['id']}" if config.get("study") else ""
        where = f"{config['source']} source (fresh ingestion + pre-processing{extra})"
        if use_cache and use_disk:
            try:
                cache_dir.mkdir(parents=True, exist_ok=True)
                with open(cache_file, "wb") as f:
                    pickle.dump(result, f, protocol=pickle.HIGHEST_PROTOCOL)
            except OSError as e:
                import warnings
                warnings.warn(f"Could not write the disk cache: {e}", stacklevel=2)
    if use_cache:
        memory_env["data_cache"] = result
        recent = dict(memory_env.get("data_caches") or {})
        recent.pop(signature, None)
        recent[signature] = result
        memory_env["data_caches"] = dict(list(recent.items())[-KEEP_SOURCES:])
    if cache_global:
        global_env.update(result["datasets"])
        log.info("Datasets available in the global environment: %s", ", ".join(result["datasets"]))
    log.info("%d datasets ready from %s in %.1fs", len(result["datasets"]), where, time.perf_counter() - t0)
    return result


def clear_cache(cache_dir=None, remove_global_datasets: bool = False, global_env: dict | None = None,
                memory_env: dict | None = None) -> bool:
    """Forget the session's data and apps; delete the disk cache; optionally
    remove the datasets copied to the global environment."""
    cache_dir = Path(options.get()["cache_dir"] if cache_dir is None else cache_dir)
    memory_env = THE if memory_env is None else memory_env
    global_env = _global_env() if global_env is None else global_env
    mem = memory_env.get("data_cache")
    if remove_global_datasets and isinstance(mem, dict):
        for k in mem.get("datasets", {}):
            global_env.pop(k, None)
    for k in ("data_cache", "data_caches", "app_cache", "app_caches", "data_keys"):
        memory_env.pop(k, None)
    (cache_dir / CACHE_FILE).unlink(missing_ok=True)
    return True
