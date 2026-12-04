# SPDX-License-Identifier: MIT
"""Zeal (Gen 5): ADaM pipelines, the TLG Catalog and the block canvas, in
Python and JavaScript, without R.

    import zeal
    res = zeal.load_data()                      # the analysis-ready datasets (zeal.pipeline)
    data = zeal.build_data(study="oncology")    # datasets, join keys, reproducible code (zeal.appdata)
"""
__version__ = "0.6.0"


def load_data(*args, **kwargs):
    """zeal.pipeline.load_data(): the app's analysis-ready data."""
    from .pipeline import load_data as f
    return f(*args, **kwargs)


def build_data(*args, **kwargs):
    """zeal.appdata.build_data(): the data with join keys and the code that reproduces them."""
    from .appdata import build_data as f
    return f(*args, **kwargs)
