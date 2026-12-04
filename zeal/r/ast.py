# SPDX-License-Identifier: MIT
"""R's language objects: constants, symbols, calls, functions.

As in R, an operator is a call (``a + b`` is ``call("+", a, b)``), ``(x)`` is
a call to ``(``, ``{...}`` a call to ``{``, ``if`` a call to ``if``; only
``function`` has a node of its own (its formals are a list of parameters).
"""
from __future__ import annotations

from dataclasses import dataclass, field


class _Missing:
    """The empty argument: ``x[, 1]``, ``function(x)``'s formal without default."""

    _inst = None

    def __new__(cls):
        if cls._inst is None:
            cls._inst = super().__new__(cls)
        return cls._inst

    def __repr__(self):
        return "MISSING"


MISSING = _Missing()


class Node:
    pass


@dataclass(eq=True)
class Const(Node):
    """A constant: kind is num (double), int, str, lgl, null, cplx; NA's kind
    is lgl with value None (NA_integer_ ... keep their kind, value None)."""

    value: object
    kind: str


@dataclass(eq=True, frozen=True)
class Sym(Node):
    name: str


@dataclass(eq=True)
class Arg:
    name: str | None
    value: object  # Node or MISSING


@dataclass(eq=True)
class Call(Node):
    fn: Node
    args: list = field(default_factory=list)

    @property
    def fname(self) -> str | None:
        """The function's name when it is a symbol (an operator too)."""
        return self.fn.name if isinstance(self.fn, Sym) else None

    def arg_values(self):
        return [a.value for a in self.args]


@dataclass(eq=True)
class Func(Node):
    params: list  # [Arg(name, default or MISSING)]
    body: Node


def sym(name: str) -> Sym:
    return Sym(name)


def call(fn, *args, **kwargs) -> Call:
    f = Sym(fn) if isinstance(fn, str) else fn
    out = [Arg(None, a) for a in args] + [Arg(k, v) for k, v in kwargs.items()]
    return Call(f, out)


def is_call(e, name: str | None = None, n: int | None = None) -> bool:
    if not isinstance(e, Call):
        return False
    if name is not None and e.fname != name:
        return False
    return n is None or len(e.args) == n


def all_names(e) -> list[str]:
    """R's all.names(): every symbol, function names included, in order."""
    out: list[str] = []

    def walk(x):
        if isinstance(x, Sym):
            out.append(x.name)
        elif isinstance(x, Call):
            walk(x.fn)
            for a in x.args:
                if a.value is not MISSING:
                    walk(a.value)
        elif isinstance(x, Func):
            out.append("function")
            for p in x.params:
                if p.value is not MISSING:
                    walk(p.value)
            walk(x.body)

    walk(e)
    return out
