# SPDX-License-Identifier: MIT
"""R, read and written by Python: the language of the canvas's graphs.

The graphs keep R syntax on the wire (every argument is R code, Gen 4's
format) and the code outputs include R (v1 with tern, v2 with {cards}); so
Zeal reads R (``parse``), writes it exactly as R's ``deparse()`` does
(``deparse``), and evaluates the expression subset the templates use
(``zeal.r.evaluate``) on pandas. No R process is involved, and nothing is
evaluated by Python's own ``eval``.
"""
from .ast import MISSING, Arg, Call, Const, Func, Node, Sym, call, sym
from .parse import ParseError, parse, parse_one
from .deparse import deparse, text

__all__ = ["MISSING", "Arg", "Call", "Const", "Func", "Node", "Sym", "call", "sym",
           "ParseError", "parse", "parse_one", "deparse", "text"]
