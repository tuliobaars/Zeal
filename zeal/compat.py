# SPDX-License-Identifier: MIT
"""What differs between the pandas versions Zeal runs on (2.0 to 3.x).

pandas 3 stores text in its own string dtype ("str", missing values NaN)
where pandas 2 used ``object`` (missing values None or NaN): a column of
text is either.
"""
from __future__ import annotations

import pandas as pd


def is_text(x) -> bool:
    """A column (or dtype) of text: object (pandas 2) or the string dtype (pandas 3); not categorical."""
    dtype = getattr(x, "dtype", x)
    if isinstance(dtype, pd.CategoricalDtype):
        return False
    return dtype == object or pd.api.types.is_string_dtype(dtype)
