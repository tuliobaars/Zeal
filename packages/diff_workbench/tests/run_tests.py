#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Run the test suite with nothing to install.

    python3 tests/run_tests.py              # whole suite
    python3 tests/run_tests.py -k rules -x  # filter (pytest -k syntax: and / or / not) and stop on failure
    python3 -m diff_workbench selftest      # same, via the CLI

If pytest is importable it is used as-is. Otherwise a small standard-library runner takes over:
it implements the subset of pytest this suite relies on (fixtures with function/module scope and
yield teardown, ``mark.parametrize`` on functions and classes, ``mark.skipif``, ``raises``,
``approx``, ``skip``, ``importorskip``, and the ``tmp_path`` / ``monkeypatch`` fixtures).
Use ``--shim`` to force the built-in runner even when pytest is installed.
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import inspect
import io
import itertools
import math
import os
import re
import shutil
import sys
import tempfile
import time
import traceback
import types
from pathlib import Path
from typing import Any, Callable, Iterator

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"


# ---------------------------------------------------------------------------
# The pytest subset
# ---------------------------------------------------------------------------


class OutcomeException(BaseException):
    """Like pytest's outcomes: BaseException, so ``except Exception`` / ``raises(AssertionError)`` miss them."""


class Skipped(OutcomeException):
    """Raised to skip the current test."""


class Failed(OutcomeException):
    """Raised by ``pytest.fail`` and by ``raises()`` when nothing was raised."""


def skip(reason: str = "") -> None:
    raise Skipped(reason)


def fail(reason: str = "") -> None:
    raise Failed(reason)


def importorskip(modname: str, minversion: str | None = None, reason: str | None = None) -> Any:
    try:
        module = importlib.import_module(modname)
    except ImportError:
        raise Skipped(reason or f"could not import {modname!r}") from None
    return module


class _RaisesContext:
    def __init__(self, expected: type[BaseException] | tuple[type[BaseException], ...], match: str | None):
        self.expected = expected
        self.match = match
        self.value: BaseException | None = None
        self.type: type[BaseException] | None = None

    def __enter__(self) -> _RaisesContext:
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        if exc_type is None:
            raise Failed(f"DID NOT RAISE {self.expected}")
        if not issubclass(exc_type, self.expected):
            return False
        self.value, self.type = exc, exc_type
        if self.match is not None and not re.search(self.match, str(exc)):
            raise AssertionError(f"Regex pattern did not match.\n Regex: {self.match!r}\n Input: {str(exc)!r}")
        return True


def raises(expected, *args: Any, match: str | None = None, **kwargs: Any):
    if args:  # legacy form: raises(Exc, func, *args)
        with _RaisesContext(expected, match) as ctx:
            args[0](*args[1:], **kwargs)
        return ctx
    return _RaisesContext(expected, match)


class approx:  # noqa: N801 - mirrors pytest.approx
    def __init__(self, expected: Any, rel: float | None = None, abs: float | None = None):  # noqa: A002
        self.expected = expected
        if rel is None and abs is None:
            rel, abs = 1e-6, 1e-12
        self.rel = rel or 0.0
        self.abs = abs or 0.0

    def _close(self, actual: Any, expected: Any) -> bool:
        if isinstance(expected, (list, tuple)):
            return isinstance(actual, (list, tuple)) and len(actual) == len(expected) and all(
                self._close(a, e) for a, e in zip(actual, expected))
        if isinstance(expected, dict):
            return isinstance(actual, dict) and actual.keys() == expected.keys() and all(
                self._close(actual[k], v) for k, v in expected.items())
        try:
            if math.isinf(expected) or math.isinf(actual):
                return actual == expected
            return abs(actual - expected) <= max(self.rel * abs(expected), self.abs)
        except TypeError:
            return actual == expected

    def __eq__(self, actual: Any) -> bool:
        return self._close(actual, self.expected)

    __hash__ = None  # type: ignore[assignment]

    def __repr__(self) -> str:
        return f"approx({self.expected!r} ± max(rel={self.rel}, abs={self.abs}))"


class _Mark:
    def __init__(self, name: str, args: tuple, kwargs: dict):
        self.name, self.args, self.kwargs = name, args, kwargs


def _store_mark(obj: Any, mark: _Mark) -> Any:
    marks = list(getattr(obj, "_shim_marks", []))
    marks.append(mark)
    obj._shim_marks = marks
    return obj


class MarkDecorator:
    """Like pytest's: ``mark.x`` decorates directly, ``mark.x(args)`` returns a configured mark;
    either can also sit in a module's ``pytestmark``."""

    def __init__(self, mark: _Mark) -> None:
        self.mark = mark

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        if len(args) == 1 and not kwargs and (inspect.isfunction(args[0]) or inspect.isclass(args[0])):
            return _store_mark(args[0], self.mark)
        return MarkDecorator(_Mark(self.mark.name, self.mark.args + args, {**self.mark.kwargs, **kwargs}))


class _MarkGenerator:
    def __getattr__(self, name: str) -> MarkDecorator:
        return MarkDecorator(_Mark(name, (), {}))


mark = _MarkGenerator()


def fixture(func: Callable[..., Any] | None = None, *, scope: str = "function", autouse: bool = False,
            name: str | None = None) -> Any:
    def wrap(f: Callable[..., Any]) -> Callable[..., Any]:
        f._shim_fixture = {"scope": scope, "autouse": autouse, "name": name or f.__name__}
        return f
    return wrap(func) if func is not None else wrap


class TempPathFactory:
    """``tmp_path_factory``: numbered temporary folders under the session's base folder."""

    def __init__(self, base: Path) -> None:
        self._base = base
        self._counter = itertools.count()

    def getbasetemp(self) -> Path:
        return self._base

    def mktemp(self, basename: str, numbered: bool = True) -> Path:
        path = self._base / (f"{basename}{next(self._counter)}" if numbered else basename)
        path.mkdir(parents=True, exist_ok=not numbered)
        return path


class CaptureResult(tuple):
    """``capsys.readouterr()`` result: ``.out`` / ``.err`` like pytest's CaptureResult."""

    def __new__(cls, out: str, err: str) -> "CaptureResult":
        return super().__new__(cls, (out, err))

    @property
    def out(self) -> str:
        return self[0]

    @property
    def err(self) -> str:
        return self[1]


class CaptureFixture:
    """Minimal ``capsys``: swaps sys.stdout / sys.stderr for buffers until the test ends."""

    def __init__(self) -> None:
        self._out, self._err = io.StringIO(), io.StringIO()
        self._saved = (sys.stdout, sys.stderr)
        sys.stdout, sys.stderr = self._out, self._err

    def readouterr(self) -> CaptureResult:
        result = CaptureResult(self._out.getvalue(), self._err.getvalue())
        for buf in (self._out, self._err):
            buf.seek(0)
            buf.truncate()
        return result

    def close(self) -> None:
        if sys.stdout is self._out:
            sys.stdout = self._saved[0]
        if sys.stderr is self._err:
            sys.stderr = self._saved[1]


class MonkeyPatch:
    def __init__(self) -> None:
        self._undo: list[Callable[[], None]] = []

    def chdir(self, path: Any) -> None:
        old = os.getcwd()
        os.chdir(path)
        self._undo.append(lambda: os.chdir(old))

    def setattr(self, target: Any, name: str, value: Any, raising: bool = True) -> None:
        old = getattr(target, name, _MISSING)
        if old is _MISSING and raising:
            raise AttributeError(name)
        setattr(target, name, value)
        self._undo.append(lambda: delattr(target, name) if old is _MISSING else setattr(target, name, old))

    def setenv(self, name: str, value: str) -> None:
        old = os.environ.get(name)
        os.environ[name] = value
        self._undo.append(lambda: os.environ.pop(name, None) if old is None else os.environ.__setitem__(name, old))

    def delenv(self, name: str, raising: bool = True) -> None:
        if name not in os.environ:
            if raising:
                raise KeyError(name)
            return
        old = os.environ.pop(name)
        self._undo.append(lambda: os.environ.__setitem__(name, old))

    def undo(self) -> None:
        while self._undo:
            self._undo.pop()()


_MISSING = object()


def build_pytest_module() -> types.ModuleType:
    module = types.ModuleType("pytest")
    module.__dict__.update({
        "fixture": fixture, "mark": mark, "raises": raises, "approx": approx, "skip": skip, "fail": fail,
        "importorskip": importorskip, "MonkeyPatch": MonkeyPatch, "TempPathFactory": TempPathFactory,
        "__version__": "0-stdlib-shim",
        "__doc__": "Minimal stdlib stand-in for pytest used by tests/run_tests.py",
    })
    module.skip.Exception = Skipped  # type: ignore[attr-defined]
    return module


# ---------------------------------------------------------------------------
# Collection
# ---------------------------------------------------------------------------


def _param_id(value: Any, argname: str, index: int) -> str:
    if value is None or isinstance(value, (bool, int, float, str)):
        text = str(value)
        return text if text.isprintable() and len(text) <= 60 else f"{argname}{index}"
    return f"{argname}{index}"


def _expand(obj: Any) -> list[tuple[dict[str, Any], str]]:
    """Parameter combinations of all parametrize marks on ``obj`` (pytest order and ids)."""
    combos: list[tuple[dict[str, Any], str]] = [({}, "")]
    for m in reversed([m for m in getattr(obj, "_shim_marks", []) if m.name == "parametrize"]):
        argnames, argvalues = m.args[0], list(m.args[1])
        ids = m.kwargs.get("ids")
        names = [n.strip() for n in argnames.split(",")] if isinstance(argnames, str) else list(argnames)
        choices = []
        for i, value in enumerate(argvalues):
            values = (value,) if len(names) == 1 else tuple(value)
            pid = ids[i] if ids else "-".join(_param_id(v, n, i) for v, n in zip(values, names))
            choices.append((dict(zip(names, values)), str(pid)))
        new = []
        for (params, pid), (p2, id2) in itertools.product(combos, choices):
            new.append(({**params, **p2}, f"{pid}-{id2}" if pid else id2))
        combos = new
    return combos


class Item:
    def __init__(self, nodeid: str, module: types.ModuleType, func: Callable[..., Any], cls: type | None,
                 params: dict[str, Any], marks: list[_Mark]):
        self.nodeid, self.module, self.func, self.cls, self.params, self.marks = nodeid, module, func, cls, params, marks


def collect(paths: list[Path]) -> tuple[list[Item], list[tuple[str, str]]]:
    files: list[Path] = []
    for p in paths:
        files += sorted(p.glob("test_*.py")) if p.is_dir() else [p]
    items: list[Item] = []
    errors: list[tuple[str, str]] = []
    for path in files:
        try:
            rel = path.resolve().relative_to(ROOT).as_posix()
        except ValueError:  # a test file outside the project
            rel = path.name
        name = "shimtests_" + re.sub(r"\W", "_", rel[:-3])
        try:
            spec = importlib.util.spec_from_file_location(name, path)
            module = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
            sys.modules[name] = module
            spec.loader.exec_module(module)  # type: ignore[union-attr]
        except Skipped as exc:
            errors.append((rel, f"SKIPPED module: {exc}"))
            continue
        except Exception:  # noqa: BLE001 - report collection errors like pytest
            errors.append((rel, traceback.format_exc()))
            continue
        module_marks = getattr(module, "pytestmark", [])
        module_marks = [m.mark if isinstance(m, MarkDecorator) else m
                        for m in (module_marks if isinstance(module_marks, list) else [module_marks])]
        for attr, obj in list(vars(module).items()):
            if attr.startswith("test") and inspect.isfunction(obj):
                for params, pid in _expand(obj):
                    items.append(Item(f"{rel}::{attr}" + (f"[{pid}]" if pid else ""), module, obj, None, params,
                                      module_marks + list(getattr(obj, "_shim_marks", []))))
            elif attr.startswith("Test") and inspect.isclass(obj) and "__init__" not in vars(obj):
                cls_combos = _expand(obj)
                for mname, meth in vars(obj).items():
                    if not (mname.startswith("test") and inspect.isfunction(meth)):
                        continue
                    for cparams, cid in cls_combos:
                        for params, pid in _expand(meth):
                            full = "-".join(x for x in (pid, cid) if x)
                            items.append(Item(f"{rel}::{attr}::{mname}" + (f"[{full}]" if full else ""), module,
                                              meth, obj, {**cparams, **params},
                                              module_marks + list(getattr(obj, "_shim_marks", []))
                                              + list(getattr(meth, "_shim_marks", []))))
    return items, errors


# ---------------------------------------------------------------------------
# Fixtures and execution
# ---------------------------------------------------------------------------


class FixtureManager:
    def __init__(self, tmp_root: Path) -> None:
        self.tmp_root = tmp_root
        self.module_cache: dict[tuple[str, str], Any] = {}
        self.module_teardowns: list[Iterator[Any]] = []
        self.counter = itertools.count()
        self.tmp_factory = TempPathFactory(tmp_root / "factory")
        (tmp_root / "factory").mkdir()

    def _definitions(self, module: types.ModuleType) -> dict[str, Callable[..., Any]]:
        return {f._shim_fixture["name"]: f for f in vars(module).values()
                if callable(f) and hasattr(f, "_shim_fixture")}

    def resolve(self, name: str, item: Item, func_cache: dict[str, Any], teardowns: list[Callable[[], None]]) -> Any:
        if name in item.params:
            return item.params[name]
        if name in func_cache:
            return func_cache[name]
        if name == "tmp_path":
            path = self.tmp_root / f"t{next(self.counter)}"
            path.mkdir()
            func_cache[name] = path
            return path
        if name == "tmp_path_factory":
            return self.tmp_factory
        if name == "capsys":
            cap = CaptureFixture()
            teardowns.append(cap.close)
            func_cache[name] = cap
            return cap
        if name == "monkeypatch":
            mp = MonkeyPatch()
            teardowns.append(mp.undo)
            func_cache[name] = mp
            return mp
        definition = self._definitions(item.module).get(name)
        if definition is None:
            raise LookupError(f"fixture {name!r} not found")
        scope = definition._shim_fixture["scope"]
        key = (item.module.__name__, name)
        if scope in ("module", "session", "package", "class") and key in self.module_cache:
            return self.module_cache[key]
        kwargs = {p: self.resolve(p, item, func_cache, teardowns)
                  for p in inspect.signature(definition).parameters}
        value = definition(**kwargs)
        if inspect.isgenerator(value):
            gen = value
            value = next(gen)
            if scope == "function":
                teardowns.append(lambda g=gen: next(g, None))
            else:
                self.module_teardowns.append(gen)
        if scope == "function":
            func_cache[name] = value
        else:
            self.module_cache[key] = value
        return value

    def finish(self) -> None:
        for gen in reversed(self.module_teardowns):
            with contextlib.suppress(StopIteration):
                next(gen)


def _skip_reason(item: Item) -> str | None:
    for m in item.marks:
        if m.name == "skip":
            return m.kwargs.get("reason", "") or (m.args[0] if m.args else "")
        if m.name == "skipif" and m.args and m.args[0]:
            return m.kwargs.get("reason", "")
    return None


def run_item(item: Item, fixtures: FixtureManager) -> tuple[str, str]:
    reason = _skip_reason(item)
    if reason is not None:
        return "skipped", reason
    func_cache: dict[str, Any] = {}
    teardowns: list[Callable[[], None]] = []
    captured = io.StringIO()  # like pytest: show a test's output only when it fails
    try:
        with contextlib.redirect_stdout(captured), contextlib.redirect_stderr(captured):
            sig = inspect.signature(item.func)
            names = [p for p in sig.parameters if p != "self"]
            kwargs = {n: fixtures.resolve(n, item, func_cache, teardowns) for n in names}
            if item.cls is not None:
                item.func(item.cls(), **kwargs)
            else:
                item.func(**kwargs)
        return "passed", ""
    except Skipped as exc:
        return "skipped", str(exc)
    except (Exception, Failed):  # noqa: BLE001
        out = captured.getvalue()
        return "failed", traceback.format_exc() + (f"\n---- captured output ----\n{out[-4000:]}" if out else "")
    finally:
        for td in reversed(teardowns):
            with contextlib.suppress(Exception):
                td()


def _keyword_matcher(expr: str | None) -> Callable[[str], bool]:
    if not expr:
        return lambda nodeid: True
    tokens = re.findall(r"\(|\)|[^\s()]+", expr)
    parts = []
    for tok in tokens:
        if tok in ("(", ")", "and", "or", "not"):
            parts.append(tok)
        else:
            parts.append(f"({tok.lower()!r} in n)")
    code = compile(" ".join(parts), "<-k>", "eval")
    return lambda nodeid: bool(eval(code, {"__builtins__": {}}, {"n": nodeid.lower()}))  # noqa: S307


def run_shim(paths: list[Path], keyword: str | None, exitfirst: bool, verbose: bool) -> int:
    sys.modules["pytest"] = build_pytest_module()
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    started = time.perf_counter()
    items, errors = collect(paths)
    # A module that calls pytest.importorskip / pytest.skip at import time is skipped, like in pytest.
    module_skips = [(rel, detail[len("SKIPPED module: "):]) for rel, detail in errors
                    if detail.startswith("SKIPPED module: ")]
    errors = [(rel, detail) for rel, detail in errors if not detail.startswith("SKIPPED module: ")]
    match = _keyword_matcher(keyword)
    selected = [i for i in items if match(i.nodeid)]
    print(f"stdlib test runner (pytest not installed): collected {len(items)} items, {len(selected)} selected")
    tmp_root = Path(tempfile.mkdtemp(prefix="zdw-tests-"))
    fixtures = FixtureManager(tmp_root)
    counts = {"passed": 0, "failed": 0, "skipped": len(module_skips)}
    failures: list[tuple[str, str]] = []
    skips: list[tuple[str, str]] = [(rel, f"{rel}: {why}") for rel, why in module_skips]
    try:
        for item in selected:
            outcome, detail = run_item(item, fixtures)
            counts[outcome] += 1
            if verbose:
                print(f"{item.nodeid} {outcome.upper()}")
            else:
                print({"passed": ".", "failed": "F", "skipped": "s"}[outcome], end="", flush=True)
            if outcome == "failed":
                failures.append((item.nodeid, detail))
                if exitfirst:
                    break
            elif outcome == "skipped":
                skips.append((item.nodeid, detail))
    finally:
        fixtures.finish()
        shutil.rmtree(tmp_root, ignore_errors=True)
    print()
    for rel, detail in errors:
        print(f"\n==== collection error: {rel}\n{detail}")
    for nodeid, detail in failures:
        print(f"\n==== FAILED {nodeid}\n{detail}")
    if skips:
        reasons: dict[str, int] = {}
        for _, why in skips:
            reasons[why] = reasons.get(why, 0) + 1
        print("\nskipped: " + "; ".join(f"{n} x {why or 'no reason'}" for why, n in reasons.items()))
    elapsed = time.perf_counter() - started
    summary = ", ".join(f"{v} {k}" for k, v in counts.items() if v) or "no tests ran"
    if errors:
        summary += f", {len(errors)} collection error(s)"
    print(f"\n{summary} in {elapsed:.2f}s")
    return 1 if (counts["failed"] or errors or not (selected or module_skips)) else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the zeal-diff-workbench tests (pytest or stdlib fallback).")
    parser.add_argument("paths", nargs="*", help="Test files or folders (default: tests/)")
    parser.add_argument("-k", dest="keyword", help="Only run tests whose id matches (and / or / not)")
    parser.add_argument("-x", "--exitfirst", action="store_true", help="Stop at the first failure")
    parser.add_argument("-v", "--verbose", action="store_true", help="One line per test")
    parser.add_argument("-q", "--quiet", action="store_true", help="Accepted for pytest compatibility")
    parser.add_argument("--shim", action="store_true", help="Use the stdlib runner even if pytest is installed")
    args = parser.parse_args(argv)
    paths = [Path(p).resolve() for p in args.paths] or [TESTS]
    os.chdir(ROOT)
    if not args.shim:
        try:
            import pytest as real_pytest  # noqa: F401
        except ImportError:
            pass
        else:
            extra = (["-k", args.keyword] if args.keyword else []) + (["-x"] if args.exitfirst else [])
            extra += ["-v"] if args.verbose else ["-q"]
            return int(real_pytest.main([str(p) for p in paths] + extra))
    return run_shim(paths, args.keyword, args.exitfirst, args.verbose)


if __name__ == "__main__":
    raise SystemExit(main())
