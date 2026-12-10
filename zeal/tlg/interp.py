# SPDX-License-Identifier: MIT
"""An interpreter for the R the templates are written in.

It evaluates R's language objects (zeal.r.ast) with R's semantics where the
templates rely on them: lexical scope, closures, lazy ``if``/``&&``/``||``,
``%>%`` and ``|>`` pipes with the ``.`` placeholder, replacement functions
(``x$a[i] <- v``), formulas, and data masking (a column is a variable inside
dplyr's verbs; ``.data`` and ``.env`` pronouns).

Only the functions registered in zeal.tlg (pure functions on vectors, data
frames, tables and plots) can be called: there is no file, network or
system access, no eval(parse()), no loops without bound (``while`` and
``repeat`` are refused) and a limit on the depth of calls.
"""
from __future__ import annotations

import numpy as np

from ..r import parse
from ..r.ast import MISSING, Arg, Call, Const, Func, Node, Sym
from . import vec as rv
from .frame import DF
from .rfun import BUILTINS, MISSING_ARG, Builtin, Named, Q
from .vec import NULL, RError, RList, V

MAX_DEPTH = 200
MAX_ITER = 100000


class Lit(Node):
    """A value inside an expression (what a pipe passes on)."""

    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __repr__(self):
        return f"Lit({self.value!r})"

    def __eq__(self, other):
        return isinstance(other, Lit) and other.value is self.value


_CONSTANTS: dict = {}


def base_constants() -> dict:
    """R's base constants: letters, LETTERS, month.name, month.abb, pi, T, F."""
    if not _CONSTANTS:
        import calendar
        import math as _m
        import string
        from . import vec as _v
        _CONSTANTS.update({
            "letters": _v.chr_(list(string.ascii_lowercase)), "LETTERS": _v.chr_(list(string.ascii_uppercase)),
            "month.name": _v.chr_(list(calendar.month_name)[1:]), "month.abb": _v.chr_(list(calendar.month_abbr)[1:]),
            "pi": _v.num([_m.pi]), "T": _v.lgl([True]), "F": _v.lgl([False]),
        })
    return _CONSTANTS


class Env:
    __slots__ = ("vars", "parent", "name")

    def __init__(self, vars=None, parent=None, name=""):
        self.vars = dict(vars or {})
        self.parent = parent
        self.name = name

    def lookup(self, name):
        e = self
        while e is not None:
            v = e.get_local(name)
            if v is not _NOT_FOUND:
                return v
            e = e.parent
        builtin = BUILTINS.get(name)
        if builtin is not None:
            return builtin
        c = base_constants().get(name)
        if c is not None:
            return c
        raise RError(f"object '{name}' not found")

    def get_local(self, name):
        return self.vars.get(name, _NOT_FOUND)


    def lookup_fn(self, name):
        e = self
        while e is not None:
            v = e.get_local(name)
            if v is not _NOT_FOUND and callable_value(v):
                return v
            e = e.parent
        b = BUILTINS.get(name)
        if b is None:
            raise RError(f'could not find function "{name}"')
        return b

    def has(self, name):
        e = self
        while e is not None:
            if e.get_local(name) is not _NOT_FOUND:
                return True
            e = e.parent
        return name in BUILTINS or name in base_constants()

    def assign(self, name, value):
        self.vars[name] = value

    def assign_super(self, name, value):
        if self.parent is None:
            # R: <<- at the top level assigns in the global environment
            self.vars[name] = value
            return
        e = self.parent
        while e is not None:
            if name in e.vars:
                e.vars[name] = value
                return
            if e.parent is None:
                e.vars[name] = value
                return
            e = e.parent


_NOT_FOUND = object()


class Mask(Env):
    """A data mask: the columns of a data frame (rows ``idx``) before the
    variables of the environment."""

    __slots__ = ("df", "idx", "cache", "group_key")

    def __init__(self, df: DF, idx=None, parent=None, group_key=None):
        super().__init__({}, parent, "mask")
        self.df = df
        self.idx = idx
        self.cache = {}
        self.group_key = group_key

    @property
    def size(self):
        return self.df.nrow if self.idx is None else len(self.idx)

    def column(self, name):
        if name in self.cache:
            return self.cache[name]
        v = self.df.cols[name]
        if self.idx is not None:
            v = v.take(self.idx)
            v.names = None
        self.cache[name] = v
        return v

    def get_local(self, name):
        if name in self.vars:
            return self.vars[name]
        if name in self.df.cols:
            return self.column(name)
        if name == ".data":
            return Pronoun(self, "data")
        if name == ".env":
            return Pronoun(self.parent, "env")
        return _NOT_FOUND


class Pronoun:
    def __init__(self, src, kind):
        self.src = src
        self.kind = kind

    def get(self, name):
        if self.kind == "data":
            if name not in self.src.df.cols:
                raise RError(f"Column `{name}` not found in `.data`.")
            return self.src.column(name)
        return self.src.lookup(name)


class Closure:
    __slots__ = ("params", "body", "env", "name")

    def __init__(self, params, body, env, name=""):
        self.params = params
        self.body = body
        self.env = env
        self.name = name

    def __repr__(self):
        return f"<function {self.name}>"


class Formula:
    __slots__ = ("lhs", "rhs", "env")

    def __init__(self, lhs, rhs, env):
        self.lhs = lhs
        self.rhs = rhs
        self.env = env

    def __repr__(self):
        from ..r import text
        return (text(self.lhs) + " " if self.lhs is not None else "") + "~" + text(self.rhs)


class PyFunction:
    """A Python callable passed as an R function (e.g. tern's score functions)."""

    def __init__(self, fn, name=""):
        self.fn = fn
        self.name = name


def callable_value(v):
    return isinstance(v, (Closure, Builtin, PyFunction)) or (callable(v) and not isinstance(v, (V, DF, type)))


class _Return(Exception):
    def __init__(self, value):
        self.value = value


class _Break(Exception):
    pass


class _Next(Exception):
    pass


class Interp:
    def __init__(self, globals_: Env | None = None, seed_state=None):
        self.globals = globals_ or Env(name="global")
        self.depth = 0
        self.masks: list[Mask] = []
        from . import rng
        self.rng = rng.RRandom()

    # -- entry points -------------------------------------------------------------
    def run(self, code: str, env: Env | None = None):
        env = env or self.globals
        out = NULL
        for st in parse(code).statements:
            out = self.eval(st.expr, env)
        return out


    # -- evaluation ---------------------------------------------------------------
    def eval(self, e, env: Env):
        if isinstance(e, Const):
            return const_value(e)
        if isinstance(e, Sym):
            if e.name == "...":
                raise RError("'...' used in an incorrect context")
            v = env.lookup(e.name)
            if isinstance(v, _Promise):
                v = v.force(self)
            elif v is _MISSING_VAL:
                raise RError(f'argument "{e.name}" is missing, with no default')
            return v
        if isinstance(e, Lit):
            return e.value
        if isinstance(e, Call):
            return self.eval_call(e, env)
        if isinstance(e, Func):
            return Closure(e.params, e.body, env)
        if e is MISSING:
            return MISSING_ARG
        if isinstance(e, Q):
            return self.eval(e.expr, e.env or env)
        if isinstance(e, _Promise):
            return e.force(self)
        raise RError(f"cannot evaluate {type(e).__name__}")

    def eval_call(self, e: Call, env: Env):
        fn = e.fn
        if isinstance(fn, Sym):
            name = fn.name
            special = SPECIALS.get(name)
            if special is not None and not _shadowed(env, name):
                return special(self, e, env)
            f = env.lookup_fn(name)
        elif isinstance(fn, Call) and fn.fname in ("::", ":::"):
            name = fn.args[1].value.name if isinstance(fn.args[1].value, Sym) else str(fn.args[1].value.value)
            ns = fn.args[0].value.name if isinstance(fn.args[0].value, Sym) else ""
            f = BUILTINS.get(f"{ns}::{name}") or BUILTINS.get(name)
            if f is None:
                raise RError(f"'{name}' is not an exported object from 'namespace:{ns}'")
            special = SPECIALS.get(name)
            if special is not None and name in ("quote",):
                return special(self, e, env)
        else:
            f = self.eval(fn, env)
            name = getattr(f, "name", "")
        return self.apply(f, e.args, env, call=e)

    def apply(self, f, args: list[Arg], env: Env, call=None):
        """Call f with the (unevaluated) arguments args, written in env."""
        if isinstance(f, Builtin):
            rargs = []
            for a in args:
                if isinstance(a.value, Sym) and a.value.name == "...":
                    rargs.extend(self.dots(env))
                    continue
                rargs.append((a.name, a.value))
            return self.call_builtin(f, rargs, env)
        if isinstance(f, Closure):
            rargs = []
            for a in args:
                if isinstance(a.value, Sym) and a.value.name == "...":
                    for n, v in self.dots(env):
                        rargs.append((n, v if isinstance(v, (Node, _Promise)) else Lit(v)))
                    continue
                rargs.append((a.name, a.value))
            return self.call_closure(f, rargs, env)
        if isinstance(f, PyFunction) or callable(f):
            fn = f.fn if isinstance(f, PyFunction) else f
            vals = [self.eval(a.value, env) for a in args]
            kw = {a.name: v for a, v in zip(args, vals) if a.name}
            pos = [v for a, v in zip(args, vals) if not a.name]
            return fn(*pos, **kw)
        raise RError("attempt to apply non-function")

    def dots(self, env):
        d = env.lookup("...") if env.has("...") else None
        if d is None:
            return []
        out = []
        for n, v in d:
            out.append((n, v))
        return out

    def call_builtin(self, f: Builtin, rargs, env):
        # evaluate (unless quoted), then match
        args, kwargs = f.match(rargs)
        for k in list(kwargs):
            kwargs[k] = self._arg_value(kwargs[k], env, quoted=f.quotes(k))
        pos_names = [p.name for p in f.params if p.kind == p.POSITIONAL_OR_KEYWORD]
        out_args = []
        for i, a in enumerate(args):
            if isinstance(a, Named):
                out_args.append(Named(a.name, self._arg_value(a.value, env, quoted=f.quotes(f.var_pos))))
            elif i < len(pos_names):
                out_args.append(self._arg_value(a, env, quoted=f.quotes(pos_names[i])))
            else:
                out_args.append(self._arg_value(a, env, quoted=f.quotes(f.var_pos)))
        if f.ctx:
            kwargs["_ctx"] = Ctx(self, env)
        self.depth += 1
        if self.depth > MAX_DEPTH:
            self.depth = 0
            raise RError("evaluation nested too deeply")
        try:
            out = f.fn(*out_args, **kwargs)
        finally:
            self.depth -= 1
        return NULL if out is None else out

    def _arg_value(self, x, env, quoted):
        if x is MISSING_ARG or x is MISSING:
            return MISSING_ARG
        if isinstance(x, _Promise):
            if quoted:
                return Q(x.expr, x.env)
            return x.force(self)
        if not isinstance(x, (Node, Arg)) and not isinstance(x, Q):
            return x  # already a value (defaults)
        if quoted:
            if isinstance(x, Q):
                return x
            if isinstance(x, Lit):
                return Q(x, env)
            return Q(x, env)
        if isinstance(x, Q):
            return self.eval(x.expr, x.env)
        return self.eval(x, env)

    def call_closure(self, f: Closure, rargs, env):
        fenv = Env({}, f.env, "function")
        # match: exact names, partial, positional
        formals = [p.name for p in f.params]
        has_dots = "..." in formals
        bound = {}
        rest = []
        for n, v in rargs:
            if n and n in formals and n != "...":
                bound[n] = v
            elif n and not has_dots:
                cands = [p for p in formals if p.startswith(n) and p not in bound]
                if len(cands) == 1:
                    bound[cands[0]] = v
                else:
                    raise RError(f"unused argument ({n} = ...)")
            else:
                rest.append((n, v))
        dots = []
        fi = 0
        free = [p for p in formals if p not in bound]
        for n, v in rest:
            if n is None:
                while fi < len(free) and free[fi] == "..." and False:
                    fi += 1
                if fi < len(free) and free[fi] != "...":
                    bound[free[fi]] = v
                    fi += 1
                    continue
                if has_dots:
                    dots.append((None, v))
                    continue
                raise RError("unused argument")
            dots.append((n, v))
        for p in f.params:
            if p.name == "...":
                fenv.vars["..."] = [(n, _Promise(v, env) if isinstance(v, Node) else v) for n, v in dots]
            elif p.name in bound:
                v = bound[p.name]
                fenv.vars[p.name] = _Promise(v, env) if isinstance(v, Node) else v
            elif p.value is not MISSING:
                fenv.vars[p.name] = _Promise(p.value, fenv)
            else:
                fenv.vars[p.name] = _MISSING_VAL
        self.depth += 1
        if self.depth > MAX_DEPTH:
            self.depth = 0
            raise RError("evaluation nested too deeply / infinite recursion")
        try:
            out = self.eval(f.body, fenv)
        except _Return as r:
            out = r.value
        finally:
            self.depth -= 1
        return out

    def call_value(self, f, *args, **kwargs):
        """Call an R function value with Python values."""
        rargs = [(None, Lit(a)) for a in args] + [(k, Lit(v)) for k, v in kwargs.items()]
        if isinstance(f, Builtin):
            return self.call_builtin(f, [(n, v.value) for n, v in rargs], self.globals)
        if isinstance(f, Closure):
            return self.call_closure(f, rargs, self.globals)
        if isinstance(f, PyFunction):
            return f.fn(*args, **kwargs)
        if isinstance(f, Formula):
            return self.call_value(lambda_of(f), *args, **kwargs)
        if callable(f):
            return f(*args, **kwargs)
        raise RError("not a function")

    # -- masks ----------------------------------------------------------------------
    def eval_mask(self, q, df: DF, idx=None, extra=None, group_key=None):
        """Evaluate a quoted expression with the columns of df (rows idx) in scope."""
        expr, env = (q.expr, q.env) if isinstance(q, Q) else (q, self.globals)
        if isinstance(expr, str):
            expr = parse(expr).statements[0].expr
        m = Mask(df, idx, env or self.globals, group_key)
        if extra:
            m.vars.update(extra)
        self.masks.append(m)
        try:
            return self.eval(expr, m)
        finally:
            self.masks.pop()

    @property
    def mask(self) -> Mask | None:
        return self.masks[-1] if self.masks else None


class _Promise:
    __slots__ = ("expr", "env", "value", "done")

    def __init__(self, expr, env):
        self.expr = expr
        self.env = env
        self.done = False
        self.value = None

    def force(self, interp):
        if not self.done:
            self.value = interp.eval(self.expr, self.env)
            self.done = True
        return self.value


class _MissingVal:
    def __repr__(self):
        return "<missing>"


_MISSING_VAL = _MissingVal()


class Ctx:
    """What a builtin declared with ctx=True receives: the interpreter and the
    caller's environment."""

    __slots__ = ("interp", "env")

    def __init__(self, interp, env):
        self.interp = interp
        self.env = env

    def eval(self, q, env=None):
        if isinstance(q, Q):
            return self.interp.eval(q.expr, q.env or env or self.env)
        if isinstance(q, str):
            return self.interp.eval(parse(q).statements[0].expr, env or self.env)
        return self.interp.eval(q, env or self.env)

    def mask(self, q, df, idx=None, extra=None, group_key=None):
        if isinstance(q, str):
            q = Q(parse(q).statements[0].expr, self.env)
        return self.interp.eval_mask(q, df, idx, extra, group_key)

    def call(self, f, *args, **kwargs):
        return self.interp.call_value(f, *args, **kwargs)

    @property
    def current_mask(self):
        return self.interp.mask

    @property
    def rng(self):
        return self.interp.rng


def _shadowed(env, name):
    return False


def const_value(c: Const):
    k = c.kind
    if k == "null":
        return NULL
    if k == "str":
        return rv.chr_([c.value])
    if k == "num":
        return rv.num([c.value])
    if k == "int":
        return rv.int_([c.value])
    if k == "lgl":
        return rv.lgl([c.value])
    if k == "cplx":
        raise RError("complex numbers are not supported")
    return rv.as_v(c.value)


def lambda_of(f):
    """A purrr-style lambda (``~ .x + 1``) or a function value, as a Closure."""
    if isinstance(f, Formula):
        body = Call(Sym("{"), [Arg(None, Call(Sym("<-"), [Arg(None, Sym(".")), Arg(None, Sym(".x"))])),
                               Arg(None, f.rhs)])
        return Closure([Arg(".x", MISSING), Arg(".y", Const(None, "null")), Arg("...", MISSING)], body,
                       f.env, "lambda")
    return f


# -- special forms ------------------------------------------------------------------
def _assign(interp, e, env, superassign=False):
    target, value_expr = e.args[0].value, e.args[1].value
    value = interp.eval(value_expr, env)
    if isinstance(value, Closure) and isinstance(target, Sym):
        value.name = target.name
    _assign_to(interp, target, value, env, superassign)
    return value


def _assign_to(interp, target, value, env, superassign=False):
    if isinstance(target, Const) and target.kind == "str":
        target = Sym(target.value)
    if isinstance(target, Sym):
        if superassign:
            env.assign_super(target.name, value)
        else:
            env.assign(target.name, value)
        return
    if isinstance(target, Call):
        fname = target.fname
        obj_expr = target.args[0].value
        obj = interp.eval(obj_expr, env)
        if fname in ("$", "@"):
            key = target.args[1].value
            key = key.name if isinstance(key, Sym) else key.value
            new = BUILTINS["$<-"].fn(obj, key, value)
        elif fname in ("[", "[["):
            idx = [interp.eval(a.value, env) if a.value is not MISSING else MISSING_ARG for a in target.args[1:]]
            new = BUILTINS[fname + "<-"].fn(obj, *idx, value=value)
        elif fname is not None and (fname + "<-") in BUILTINS:
            extra = [interp.eval(a.value, env) for a in target.args[1:]]
            new = BUILTINS[fname + "<-"].fn(obj, *extra, value=value)
        else:
            raise RError(f"invalid assignment target {fname}")
        _assign_to(interp, obj_expr, new, env, superassign)
        return
    raise RError("invalid assignment target")


def _sp_assign(interp, e, env):
    return _assign(interp, e, env)


def _sp_superassign(interp, e, env):
    return _assign(interp, e, env, superassign=True)


def _sp_brace(interp, e, env):
    out = NULL
    for a in e.args:
        out = interp.eval(a.value, env)
    return out


def _sp_paren(interp, e, env):
    return interp.eval(e.args[0].value, env)


def _sp_if(interp, e, env):
    cond = interp.eval(e.args[0].value, env)
    if isinstance(cond, V) and len(cond) > 1:
        raise RError("the condition has length > 1")
    if rv.is_true(cond):
        return interp.eval(e.args[1].value, env)
    if len(e.args) > 2:
        return interp.eval(e.args[2].value, env)
    return NULL


def _sp_for(interp, e, env):
    var = e.args[0].value.name
    seq = interp.eval(e.args[1].value, env)
    items = seq.values if isinstance(seq, RList) else [seq.take([i]) for i in range(len(seq))] if isinstance(seq, V) else []
    if len(items) > MAX_ITER:
        raise RError("loop too long")
    for it in items:
        env.assign(var, it)
        try:
            interp.eval(e.args[2].value, env)
        except _Break:
            break
        except _Next:
            continue
    return NULL


def _sp_refuse(interp, e, env):
    raise RError(f"`{e.fname}` loops are not supported (use for, or vectorised code)")


def _sp_formula(interp, e, env):
    if len(e.args) == 1:
        return Formula(None, e.args[0].value, env)
    return Formula(e.args[0].value, e.args[1].value, env)


def _flag(x, op):
    """One TRUE, FALSE or NA (None) for && and ||, as R 4.3 reads it."""
    x = rv.as_v(x)
    if len(x) != 1:
        raise RError(f"invalid 'x' type in 'x {op} y'" if len(x) == 0 else f"'length = {len(x)}' in coercion to 'logical(1)'")
    x1 = rv.as_logical(x) if x.t != "lgl" else x
    return None if x1.na[0] else bool(x1.a[0])


def _sp_and2(interp, e, env):
    a = _flag(interp.eval(e.args[0].value, env), "&&")
    if a is False:
        return rv.lgl([False])
    b = _flag(interp.eval(e.args[1].value, env), "&&")
    return rv.lgl([False if b is False else None if a is None or b is None else True])


def _sp_or2(interp, e, env):
    a = _flag(interp.eval(e.args[0].value, env), "||")
    if a is True:
        return rv.lgl([True])
    b = _flag(interp.eval(e.args[1].value, env), "||")
    return rv.lgl([True if b is True else None if a is None or b is None else False])


def _has_dot(args):
    return any(isinstance(a.value, Sym) and a.value.name == "." for a in args)


def _sp_pipe(interp, e, env):
    lhs = interp.eval(e.args[0].value, env)
    rhs = e.args[1].value
    penv = Env({".": lhs}, env, "pipe")
    if isinstance(rhs, Call) and rhs.fname not in ("function",):
        if isinstance(rhs.fn, Sym) and rhs.fn.name in ("{", "("):
            return interp.eval(rhs, penv)
        if _has_dot(rhs.args):
            return interp.eval(Call(rhs.fn, rhs.args), penv)
        return interp.eval(Call(rhs.fn, [Arg(None, Lit(lhs))] + list(rhs.args)), penv)
    if isinstance(rhs, Sym) or (isinstance(rhs, Call) and rhs.fname in ("::",)):
        return interp.eval(Call(rhs, [Arg(None, Lit(lhs))]), penv)
    f = interp.eval(rhs, env)
    return interp.call_value(f, lhs)


def _sp_dollar(interp, e, env):
    obj = interp.eval(e.args[0].value, env)
    key = e.args[1].value
    key = key.name if isinstance(key, Sym) else (key.value if isinstance(key, Const) else str(key))
    return dollar(obj, key)


def dollar(obj, key):
    if isinstance(obj, Pronoun):
        return obj.get(key)
    if isinstance(obj, DF):
        v = obj.cols.get(key)
        return v if v is not None else NULL
    if isinstance(obj, RList):
        v = obj.get(key, None)
        if v is None and obj.names:
            cands = [n for n in obj.names if n.startswith(key)]
            if len(cands) == 1:
                return obj.get(cands[0])
        return NULL if v is None else v
    if isinstance(obj, Env):
        return obj.vars.get(key, NULL)
    if isinstance(obj, dict):
        return obj.get(key, NULL)
    if hasattr(obj, "r_dollar"):
        return obj.r_dollar(key)
    if hasattr(obj, key):
        return getattr(obj, key)
    if obj is NULL:
        return NULL
    raise RError(f"$ operator is invalid for atomic vectors" if isinstance(obj, V) else f"no field {key}")


def _sp_quote(interp, e, env):
    return Q(e.args[0].value, env)


def _sp_missing(interp, e, env):
    name = e.args[0].value.name
    v = env.vars.get(name, _NOT_FOUND)
    return rv.lgl([v is _MISSING_VAL])


def _sp_return(interp, e, env):
    raise _Return(interp.eval(e.args[0].value, env) if e.args else NULL)


def _sp_break(interp, e, env):
    raise _Break()


def _sp_next(interp, e, env):
    raise _Next()


def _sp_switch(interp, e, env):
    x = interp.eval(e.args[0].value, env)
    rest = e.args[1:]
    if isinstance(x, V) and x.t in ("num", "int", "lgl") and len(x) == 1:
        # R: a number picks the argument in that position (names or not); none: NULL
        k = None if x.na[0] else int(x.a[0])
        return interp.eval(rest[k - 1].value, env) if k is not None and 1 <= k <= len(rest) and rest[k - 1].value is not MISSING else NULL
    key = rv.as_character(x).get(0) if isinstance(x, V) else None
    for i, a in enumerate(rest):
        if a.name == key:
            j = i
            while j < len(rest) and rest[j].value is MISSING:
                j += 1
            return interp.eval(rest[j].value, env) if j < len(rest) else NULL
    default = [a for a in rest if not a.name]
    return interp.eval(default[0].value, env) if default else NULL


def _sp_local(interp, e, env):
    return interp.eval(e.args[0].value, Env({}, env, "local"))


def _sp_ns(interp, e, env):
    name = e.args[1].value.name
    ns = e.args[0].value.name
    b = BUILTINS.get(f"{ns}::{name}") or BUILTINS.get(name)
    if b is None:
        raise RError(f"'{name}' is not an exported object from 'namespace:{ns}'")
    return b


def _sp_walrus(interp, e, env):
    raise RError("`:=` can only be used within a quoted argument (mutate(), summarise())")


SPECIALS = {
    "<-": _sp_assign, "=": _sp_assign, "<<-": _sp_superassign, "{": _sp_brace, "(": _sp_paren,
    "if": _sp_if, "for": _sp_for, "while": _sp_refuse, "repeat": _sp_refuse, "~": _sp_formula,
    "&&": _sp_and2, "||": _sp_or2, "%>%": _sp_pipe, "$": _sp_dollar, "@": _sp_dollar,
    "quote": _sp_quote, "missing": _sp_missing, "return": _sp_return, "break": _sp_break,
    "next": _sp_next, "switch": _sp_switch, "local": _sp_local, "::": _sp_ns, ":::": _sp_ns,
    ":=": _sp_walrus,
}


def new_interp(datasets: dict | None = None) -> Interp:
    """An interpreter with the runtime's functions and the datasets as globals."""
    from . import lib  # noqa: F401  (registers the functions)
    g = Env({}, None, "global")
    for k, v in (datasets or {}).items():
        g.assign(k, v if isinstance(v, DF) else DF.from_pandas(v))
    return Interp(g)


__all__ = ["Interp", "Env", "Mask", "Closure", "Formula", "Lit", "Ctx", "new_interp", "dollar", "lambda_of",
           "PyFunction", "np"]
