# SPDX-License-Identifier: MIT
"""tlg_example_data(): the example datasets (zeal.tlg.data), as R sees them."""
from __future__ import annotations

from ..frame import DF, as_df
from ..rfun import r
from ..vec import NULL
from .base import _str1

_CACHE: dict = {}


@r("tlg_example_data", "zeal::tlg_example_data", "zeal::tlg_example_data")
def tlg_example_data(dataset, adsl=NULL):
    from .. import data
    name = _str1(dataset).upper()
    full = _CACHE.get(name)
    if full is None:
        full = DF.from_pandas(data.example_data(name))
        _CACHE[name] = full
    if adsl is NULL or adsl is None:
        return full
    a = as_df(adsl)
    if "USUBJID" not in a.cols or "USUBJID" not in full.cols:
        return full
    ids = set(a.cols["USUBJID"].strings())
    import numpy as np
    keep = np.array([s in ids for s in full.cols["USUBJID"].strings()], bool)
    return full.where(keep) if keep.any() else full
