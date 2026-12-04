# SPDX-License-Identifier: MIT
"""Zeal's TLG functions for Python: what the canvas's "Show Python" writes.

    from zeal.tlg import api as z
    ADSL, ADAE = z.datasets("ADSL", "ADAE")
    adsl = z.filter(ADSL, 'SAFFL == "Y"')
    lyt = z.basic_table(show_colcounts=True)
    lyt = z.split_cols_by(lyt, "ACTARM")
    ...
    print(z.text(result))

Every R function of the runtime is here, under its R name with the dots
as underscores (``z.as_data_frame``, ``z.set_seed``) and its arguments as
R's without the leading dot (``stats=``, ``labels=``, ``na_rm=``).

Values: pandas data frames, strings, numbers, lists and dicts are taken as
R's data frames, vectors and lists. Where R takes an expression (dplyr's
``filter(SAFFL == "Y")``, a formula, tidyselect), give the R code as a
string: it is evaluated with the columns in scope and, after them, the
variables of your script. ``z.R("code")`` evaluates R code the same way
(an assignment in it defines the variable in your script).
"""
from __future__ import annotations

import sys

import pandas as pd

from ..r import parse
from . import lib  # noqa: F401  (registers the functions)
from . import vec as rv
from .frame import DF
from .interp import _NOT_FOUND, Ctx, Env, Interp, Lit
from .rfun import BUILTINS, MISSING_ARG, Builtin, Named, Q, pyname
from .vec import NULL, RList, V

_INTERP = Interp(Env({}, None, "global"))


class _FrameEnv(Env):
    """The variables of the calling Python code, seen from R."""

    def __init__(self, f_globals, f_locals):
        super().__init__({}, None, "python")
        self.g = f_globals
        self.l = f_locals

    def get_local(self, name):
        import re as _re
        alt = _re.sub(r"[^0-9A-Za-z_]", "_", name)
        for d in (self.l, self.g):
            if name not in d and alt in d:
                name = alt
            if name in d:
                v = d[name]
                if callable(v) and getattr(v, "_zeal_r", None):
                    return BUILTINS[v._zeal_r]
                if isinstance(v, type(sys)):
                    return _NOT_FOUND
                return to_r(v)
        return _NOT_FOUND

    def assign(self, name, value):
        self.g[name] = value


def to_r(v):
    """A Python value as R's."""
    if isinstance(v, (V, DF, RList)) or v is NULL:
        return v
    if v is None:
        return NULL
    if isinstance(v, pd.DataFrame):
        from .run import _as_r
        return _as_r(v)
    if isinstance(v, (bool, int, float, str)):
        return rv.as_v(v)
    if isinstance(v, dict):
        # R's list(a = ...) (a named character vector c(a = ...) reads the same)
        return RList([to_r(x) for x in v.values()], [str(k) for k in v])
    if isinstance(v, (list, tuple)):
        if all(isinstance(x, (bool, int, float, str)) or x is None for x in v):
            return rv.as_v(list(v))
        return RList([to_r(x) for x in v])
    if callable(v) and getattr(v, "_zeal_r", None):
        return BUILTINS[v._zeal_r]
    return v


def _conv(v, quoted, env):
    if v is MISSING_ARG:
        return v
    if quoted:
        if v is None:
            return None
        if isinstance(v, str):
            return Q(parse(v).statements[0].expr, env)
        return Q(Lit(to_r(v)), env)
    return to_r(v)


def arg(name: str, value):
    """A named argument R allows and Python does not (a repeated name,
    ``mutate(label = ..., label = ...)``, or a name that is not an identifier)."""
    return Named(name, value)


def _invoke(b: Builtin, args, kwargs, env):
    rargs = [(None, a) for a in args] + [(k, v) for k, v in kwargs.items()]
    pos, kw = b.match(rargs)
    pos_params = [p for p in b.params if p.kind == p.POSITIONAL_OR_KEYWORD]
    pos_names = [p.name for p in pos_params]
    out_pos = []
    for i, a in enumerate(pos):
        if isinstance(a, Named):
            out_pos.append(Named(a.name, _conv(a.value, b.quotes(b.var_pos), env)))
        elif i < len(pos_names) and a is pos_params[i].default:
            out_pos.append(a)  # not given: the function's own default
        elif i < len(pos_names):
            out_pos.append(_conv(a, b.quotes(pos_names[i]), env))
        else:
            out_pos.append(_conv(a, b.quotes(b.var_pos), env))
    out_kw = {k: _conv(v, b.quotes(k), env) for k, v in kw.items()}
    if b.ctx:
        out_kw["_ctx"] = Ctx(_INTERP, env)
    out = b.fn(*out_pos, **out_kw)
    return NULL if out is None else out


def r_name(pyattr: str) -> str | None:
    if pyattr in BUILTINS:
        return pyattr
    dotted = pyattr.replace("_", ".")
    if dotted in BUILTINS:
        return dotted
    return None


def _wrap(rname):
    b = BUILTINS[rname]

    def f(*args, **kwargs):
        frame = sys._getframe(1)
        return _invoke(b, args, kwargs, _FrameEnv(frame.f_globals, frame.f_locals))

    f.__name__ = rname
    f.__doc__ = f"R's {rname}(), run by Zeal."
    f._zeal_r = rname
    return f


def __getattr__(name):
    rn = r_name(name)
    if rn is None:
        raise AttributeError(f"zeal.tlg.api has no function {name} (R: {name.replace('_', '.')})")
    return _wrap(rn)


def fn(name: str):
    """An R function as a value (``scorefun = z.fn("cont_n_allcols")``)."""
    return BUILTINS[name]


def R(code: str):
    """Evaluate R code with the script's variables in scope; an assignment
    defines the variable in the script. Returns the last value."""
    frame = sys._getframe(1)
    env = _FrameEnv(frame.f_globals, frame.f_locals)
    out = NULL
    for st in parse(code).statements:
        out = _INTERP.eval(st.expr, env)
    return out


def datasets(*names, source=None):
    """The study's datasets (zeal.tlg.data, or a folder / files read by
    zeal.tlg.io), as R data frames."""
    from . import data
    if source is not None:
        from . import io
        src = io.read_adams(source).datasets
    else:
        src = dict(data.study())
        from .. import fixtures
        from ..paths import FIXTURES
        sdtm = fixtures.read_sdtm(FIXTURES)
        for k, v in sdtm.items():
            src.setdefault(k, v)
    from .run import _as_r
    # SDTM domains stay pandas (Zeal's ADaM blocks take pandas); ADaMs become R data frames
    out = [src[n] if n in ("DM", "SUPPDM", "EX", "DS", "AE", "VS", "LB") and n not in data.study() else _as_r(src[n])
           for n in names]
    return out[0] if len(out) == 1 else out


def text(x) -> str:
    from .run import to_text
    return to_text(x)


def html(x) -> str:
    from .run import to_html
    return to_html(x)


def show(x):
    print(text(x))


def pandas(x):
    """A data frame (or an ARD, a listing) as pandas."""
    from .run import as_pandas
    if hasattr(x, "df") and hasattr(x, "key_cols"):
        return x.df.to_pandas()
    return as_pandas(x)


def set_seed(seed: int):
    _INTERP.rng.set_seed(int(seed))


__all__ = ["R", "arg", "fn", "datasets", "text", "html", "show", "pandas", "to_r", "set_seed"]
