# SPDX-License-Identifier: MIT
"""The registry of the runtime's R functions, and how R arguments reach them.

Every R function the templates call is a Python function registered here:

    @r("paste0")
    def paste0(*dots, collapse=None): ...

R's argument names become Python's: the leading dots go, the other dots
become underscores (``.stats`` -> ``stats``, ``na.rm`` -> ``na_rm``,
``ignore.case`` -> ``ignore_case``); the same functions are Zeal's Python
API (zeal.tlg.api), so a template's Python export calls them directly.

Arguments are matched as R matches them: by exact name, then by unique
partial name, then by position (the formals left, in order). Arguments a
function takes unevaluated (dplyr's data masking, tidyselect, ggplot's
aes()) are declared with ``quote=``: they arrive as ``Q`` (an R expression
and its environment); from Python, a string of R code is accepted instead.
"""
from __future__ import annotations

import inspect
import keyword
from dataclasses import dataclass

from .vec import RError

BUILTINS: dict = {}


@dataclass
class Q:
    """A quoted argument (a quosure): the expression and where it was written."""

    expr: object
    env: object = None

    def __repr__(self):
        from ..r import text
        try:
            return f"Q({text(self.expr)})"
        except Exception:
            return f"Q({self.expr!r})"


class Builtin:
    __slots__ = ("name", "fn", "quote", "ctx", "sig", "params", "var_pos", "var_kw", "raw")

    def __init__(self, name, fn, quote=(), ctx=False, raw=False):
        self.name = name
        self.fn = fn
        self.quote = set(quote)
        self.ctx = ctx
        self.raw = raw
        self.sig = inspect.signature(fn)
        self.params = [p for p in self.sig.parameters.values() if p.name != "_ctx"]
        self.var_pos = next((p.name for p in self.params if p.kind == p.VAR_POSITIONAL), None)
        self.var_kw = next((p.name for p in self.params if p.kind == p.VAR_KEYWORD), None)

    def __repr__(self):
        return f"<builtin {self.name}>"

    def quotes(self, pyname):
        return pyname in self.quote

    def match(self, rargs):
        """R's matching: [(name or None, value)] -> (args, kwargs) for the
        Python function; a quoted parameter's value is left as given."""
        named = {}
        positional = []
        pnames = [p.name for p in self.params if p.kind in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY)]
        for name, val in rargs:
            if name:
                pn = pyname(name)
                if pn in pnames:
                    if pn in named:
                        raise RError(f"formal argument \"{name}\" matched by multiple actual arguments")
                    named[pn] = val
                    continue
                # partial matching (formals before ...)
                before = [p.name for p in self.params if p.kind == p.POSITIONAL_OR_KEYWORD] if self.var_pos else pnames
                cands = [p for p in before if p.startswith(pn) and p not in named]
                if len(cands) == 1 and self.var_kw is None:
                    named[cands[0]] = val
                    continue
                if self.var_kw is not None:
                    named[name if not keyword.iskeyword(name) else name] = val
                    continue
                if self.var_pos is not None:
                    # R: extra named arguments go to ... (they keep their names)
                    positional.append((name, val))
                    continue
                raise RError(f"unused argument ({name} = ...) in {self.name}()")
            positional.append((None, val))
        args = []
        kwargs = {k: v for k, v in named.items()}
        free = [p for p in self.params if p.kind == p.POSITIONAL_OR_KEYWORD and p.name not in named]
        fi = 0
        dots = []
        for name, val in positional:
            if name is None and fi < len(free):
                kwargs[free[fi].name] = val
                fi += 1
            elif self.var_pos is not None:
                dots.append((name, val))
            else:
                raise RError(f"unused argument in {self.name}()")
        if self.var_pos is not None:
            # Python positionals must precede *dots: pass the positional-or-keyword
            # parameters positionally
            ordered = [p for p in self.params if p.kind == p.POSITIONAL_OR_KEYWORD]
            pre = []
            for p in ordered:
                if p.name in kwargs:
                    pre.append(kwargs.pop(p.name))
                else:
                    if p.default is inspect.Parameter.empty:
                        pre.append(MISSING_ARG)
                    else:
                        pre.append(p.default)
            args = pre + [Named(n, v) if n else v for n, v in dots]
        return args, kwargs


class _MissingArg:
    def __repr__(self):
        return "MISSING_ARG"


MISSING_ARG = _MissingArg()


@dataclass
class Named:
    """A named argument of ``...`` (``c(a = 1)``, ``list(x = 2)``, ``mutate(X = ...)``)."""

    name: str
    value: object


def pyname(rname: str) -> str:
    n = rname.lstrip(".").replace(".", "_")
    if not n:
        n = "dot_"
    if keyword.iskeyword(n):
        n += "_"
    return n


def r(*names, quote=(), ctx=False):
    """Register a Python function as the R function(s) ``names``."""

    def deco(fn):
        for n in names:
            BUILTINS[n] = Builtin(n, fn, quote=quote, ctx=ctx)
        fn.r_names = names
        return fn

    return deco


def dots_split(dots):
    """``...`` as ([(name or None, value)])."""
    out = []
    for d in dots:
        if isinstance(d, Named):
            out.append((d.name, d.value))
        else:
            out.append((None, d))
    return out
