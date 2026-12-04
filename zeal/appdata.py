# SPDX-License-Identifier: MIT
"""The app's data object: the datasets, their join keys, and the code that
reproduces them (what teal_data() was to the R app: R/teal_data.R).

``build_data()`` runs the data pipeline in plain Python first (a problem
with the data is raised with its own message), then records the code
"Show Python" gives: it calls ``zeal.load_data()`` with the *resolved*
source settings written out (e.g. the synthetic seed), so it draws the very
same data in a new session (in the app's session it is served from memory).
The code is run to make the object: if it fails, its real error is raised.

``join_keys()``: every dataset is a child of ADSL (STUDYID, USUBJID); each
has its primary keys (the CDISC defaults the R app used, teal.data's
default_cdisc_join_keys, and the derived ADLBPCA's own).
"""
from __future__ import annotations

import json
import pprint
from dataclasses import dataclass, field

import pandas as pd

from . import ingest, pipeline

APP_DATASETS = ["ADSL", "ADRS", "ADLB", "ADLBPCA", "ADTTE", "ADQS", "ADAE", "ADAETTE", "ADEX", "ADEG", "ADVS", "ADCM"]
SUBJECT = ["STUDYID", "USUBJID"]
PRIMARY_KEYS = {
    "ADSL": SUBJECT,
    "ADAE": SUBJECT + ["ASTDTM", "AETERM", "AESEQ"],
    "ADAETTE": SUBJECT + ["PARAMCD"],
    "ADCM": SUBJECT + ["ASTDTM", "CMSEQ", "ATC1", "ATC2", "ATC3"],
    "ADEG": SUBJECT + ["PARAMCD", "AVISIT"],
    "ADEX": SUBJECT + ["PARCAT1", "PARAMCD", "AVISIT", "ASTDTM"],
    "ADLB": SUBJECT + ["PARAMCD", "AVISIT"],
    "ADLBPCA": SUBJECT,  # wide lab data: one row per subject
    "ADQS": SUBJECT + ["PARAMCD", "AVISIT"],
    "ADRS": SUBJECT + ["PARAMCD", "AVISIT"],
    "ADTTE": SUBJECT + ["PARAMCD"],
    "ADVS": SUBJECT + ["PARAMCD", "AVISIT"],
}


class DataCodeError(RuntimeError):
    """The data's reproducible code failed."""


@dataclass
class JoinKeys:
    """Primary keys per dataset; for a pair, the keys that join them; parents."""
    primary: dict = field(default_factory=dict)
    pairs: dict = field(default_factory=dict)  # (child, parent) -> keys
    parents: dict = field(default_factory=dict)

    def __getitem__(self, key):
        a, b = key
        if a == b:
            return list(self.primary.get(a, []))
        return list(self.pairs.get((a, b)) or self.pairs.get((b, a)) or [])

    def names(self):
        return list(self.primary)


def join_keys() -> JoinKeys:
    jk = JoinKeys()
    for ds in APP_DATASETS:
        jk.primary[ds] = list(PRIMARY_KEYS[ds])
        if ds != "ADSL":
            jk.pairs[(ds, "ADSL")] = list(SUBJECT)
            jk.parents[ds] = "ADSL"
    return jk


@dataclass
class ZealData:
    datasets: dict
    join_keys: JoinKeys
    code: str
    meta: dict
    source: dict

    def __getitem__(self, name):
        return self.datasets[name]

    def names(self):
        return list(self.datasets)


def _py(x) -> str:
    return pprint.pformat(x, width=100, sort_dicts=True)


def data_code(config: dict, names=None) -> str:
    """The Python that draws the app's data again (the resolved settings written out)."""
    args = [f'source={config["source"]!r}']
    if config.get("synthetic") is not None:
        args.append(f"synthetic={_py(config['synthetic'])}")
    if config.get("parquet_dir") is not None:
        args.append(f"parquet_dir={config['parquet_dir']!r}")
    if config.get("data_dir") is not None:
        args.append(f"data_dir={config['data_dir']!r}")
    if config.get("study") is not None:
        args.append(f"study={_py(config['study'])}")
    if config.get("require_all") is False:
        args.append("require_all=False")
    args.append("cache_global=False")
    lines = ["import zeal", "", "# the app's datasets: the same source, settings and seed",
             "zeal_data = zeal.load_data(" + ", ".join(args) + ")"]
    lines += [f'{ds} = zeal_data["datasets"]["{ds}"]' for ds in APP_DATASETS if names is None or ds in names]
    return "\n".join(lines) + "\n"


def build_data(source=None, synthetic=None, parquet_dir=None, cache_global=None, data_dir=None, study=None,
               require_all: bool = True) -> ZealData:
    # 1. the pipeline, in plain Python: a data problem says itself
    config = ingest.source_config(source, synthetic, parquet_dir, data_dir, study)
    res = pipeline.load_data(config["source"], config.get("synthetic"), config.get("parquet_dir"),
                             cache_global=cache_global, data_dir=config.get("data_dir"), study=config.get("study"),
                             require_all=require_all)
    # 2. the reproducible code, run (from memory in this session)
    config = dict(config, require_all=False) if not require_all else config
    code = data_code(config, names=list(res["datasets"]))
    env: dict = {}
    try:
        exec(compile(code, "<zeal data code>", "exec"), env)  # noqa: S102 - Zeal's own code, written above
    except Exception as e:  # noqa: BLE001 - its real message
        raise DataCodeError(f"The data code failed:\n{type(e).__name__}: {e}") from e
    datasets = {ds: env[ds] for ds in APP_DATASETS if isinstance(env.get(ds), pd.DataFrame)}
    return ZealData(datasets=datasets, join_keys=join_keys(), code=code, meta=dict(res.get("meta") or {}),
                    source=json.loads(json.dumps(res["source"])))
