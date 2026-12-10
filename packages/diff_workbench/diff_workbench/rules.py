# SPDX-License-Identifier: MIT
"""Pure-stdlib YAML rule packs: a YAML-subset parser, a safe expression language, and an
evaluator for cross-column, conditional, tolerance and drift rules.

Sections
--------
1. ``parse_yaml`` - a dependency-free parser for the YAML 1.2 subset used by rule packs.
2. ``compile_expression`` - a whitelisted, side-effect-free expression language built on
   :mod:`ast` (no ``eval``): column names, literals, arithmetic, comparisons, ``and`` /
   ``or`` / ``not``, ``in``, ``is None``, conditional expressions and a few functions.
3. ``load_rule_pack`` / ``load_rule_packs`` - schema-checked rule pack loading.
4. ``evaluate_rules`` - row-level and baseline-vs-candidate drift evaluation producing a
   :class:`~diff_workbench.models.RulesReport`.

Rule pack format::

    name: ADLB derivation checks
    defaults: {severity: error}
    rules:
      - id: ADLB-CHG
        type: tolerance               # cross_column | conditional | tolerance | drift
        dataset: ADLB
        where: AVISITN > 0
        actual: CHG
        expected: AVAL - BASE
        abs_tol: 1.0e-9
"""
from __future__ import annotations

import ast
import datetime as dt
import math
import re
import statistics
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .models import (
    ContractIssue,
    ContractReport,
    DatasetTable,
    RuleFinding,
    RulesReport,
)
from .preprocess import blank_to_none, round_half_away, study_day


class YamlError(ValueError):
    """Raised for YAML syntax outside the supported subset."""


class RulesError(ValueError):
    """Raised for invalid rule packs or expressions."""


# ===========================================================================
# 1. YAML subset parser
# ===========================================================================
#
# Supported: block mappings and sequences (space indentation), "key:" followed by a
# same-indent "- item" sequence, flow collections ([a, b], {k: v}) that may span lines,
# plain / single-quoted / double-quoted scalars, literal (|) and folded (>) block scalars
# with chomping indicators, comments, and a leading "---" document marker.
# Scalars follow the YAML 1.2 core schema: null/~, true/false, ints (incl. 0x/0o), floats
# (incl. 1e-5, .inf, .nan); everything else is a string. In particular Y / N / yes / no /
# on / off stay strings, which matters for ADaM flags.
# Not supported (raises YamlError): anchors/aliases (&, *), tags (!), directives (%),
# complex keys (?), multiple documents, tabs used for indentation, and multi-line
# quoted scalars.

_NULLS = {"", "~", "null", "Null", "NULL"}
_TRUE = {"true", "True", "TRUE"}
_FALSE = {"false", "False", "FALSE"}
_INT_RE = re.compile(r"^[-+]?[0-9]+$")
_OCT_RE = re.compile(r"^0o[0-7]+$")
_HEX_RE = re.compile(r"^0x[0-9a-fA-F]+$")
_FLOAT_RE = re.compile(r"^[-+]?(\.[0-9]+|[0-9]+(\.[0-9]*)?)([eE][-+]?[0-9]+)?$")
_INF_RE = re.compile(r"^[-+]?\.(inf|Inf|INF)$")
_NAN_RE = re.compile(r"^\.(nan|NaN|NAN)$")
_DQ_ESCAPES = {
    "0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v",
    "f": "\f", "r": "\r", "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\",
    "N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029",
}
_HEX_ESCAPES = {"x": 2, "u": 4, "U": 8}


def _resolve_plain(text: str) -> Any:
    if text in _NULLS:
        return None
    if text in _TRUE:
        return True
    if text in _FALSE:
        return False
    if _INT_RE.match(text):
        return int(text)
    if _OCT_RE.match(text):
        return int(text[2:], 8)
    if _HEX_RE.match(text):
        return int(text[2:], 16)
    if _FLOAT_RE.match(text):
        return float(text)
    if _INF_RE.match(text):
        return -math.inf if text.startswith("-") else math.inf
    if _NAN_RE.match(text):
        return math.nan
    return text


@dataclass
class _Line:
    number: int
    indent: int
    text: str  # content after indentation (comments not yet stripped)


class _YamlParser:
    def __init__(self, source: str) -> None:
        if source.startswith("\ufeff"):
            source = source[1:]
        self.raw = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        self.lines: list[_Line] = []
        for number, raw in enumerate(self.raw, start=1):
            stripped = raw.lstrip(" ")
            self.lines.append(_Line(number, len(raw) - len(stripped), stripped.rstrip()))
        self.pos = 0

    # -- helpers -----------------------------------------------------------------
    def _error(self, line: _Line | int, message: str) -> YamlError:
        number = line.number if isinstance(line, _Line) else line
        return YamlError(f"line {number}: {message}")

    @staticmethod
    def _is_blank(line: _Line) -> bool:
        return not line.text or line.text.startswith("#")

    def _peek(self) -> _Line | None:
        while self.pos < len(self.lines) and self._is_blank(self.lines[self.pos]):
            self.pos += 1
        if self.pos >= len(self.lines):
            return None
        line = self.lines[self.pos]
        if line.text.startswith("\t"):
            raise self._error(line, "tabs are not allowed for indentation")
        return line

    @staticmethod
    def _is_seq_item(text: str) -> bool:
        return text == "-" or text.startswith("- ")

    @staticmethod
    def _is_doc_marker(line: _Line) -> bool:
        return line.indent == 0 and (
            line.text in ("---", "...") or line.text.startswith(("--- ", "... "))
        )

    # -- document ----------------------------------------------------------------
    def parse(self) -> Any:
        first = self._peek()
        if first is None:
            return None
        if first.indent == 0 and first.text.startswith("%"):
            raise self._error(first, "YAML directives (%) are not supported")
        if first.indent == 0 and (first.text == "---" or first.text.startswith("--- ")):
            rest = first.text[3:].strip()
            if rest and not rest.startswith("#"):
                raise self._error(first, "content on the '---' line is not supported")
            self.pos += 1
        value = self._parse_node(0)
        nxt = self._peek()
        if nxt is None:
            return value
        if nxt.indent == 0 and (nxt.text == "---" or nxt.text.startswith("--- ")):
            raise self._error(nxt, "multiple YAML documents are not supported")
        if nxt.indent == 0 and (nxt.text == "..." or nxt.text.startswith("... ")):
            self.pos += 1
            trailing = self._peek()
            if trailing is not None:
                raise self._error(trailing, "content after the document end marker")
            return value
        raise self._error(nxt, "unexpected content (check indentation)")

    def _parse_node(self, min_indent: int) -> Any:
        line = self._peek()
        if line is None or line.indent < min_indent:
            return None
        if self._is_doc_marker(line):
            return None
        if self._is_seq_item(line.text):
            return self._parse_sequence(line.indent)
        if self._split_key(line) is not None:
            return self._parse_mapping(line.indent)
        self.pos += 1
        return self._parse_inline_value(line.text, line, parent_indent=min_indent - 1)

    # -- block collections -------------------------------------------------------
    def _parse_sequence(self, indent: int) -> list[Any]:
        items: list[Any] = []
        while True:
            line = self._peek()
            if line is None or line.indent < indent or self._is_doc_marker(line):
                break
            if line.indent > indent:
                raise self._error(line, "unexpected indentation in sequence")
            if not self._is_seq_item(line.text):
                break
            content = line.text[1:]
            stripped = content.lstrip(" ")
            if not stripped or stripped.startswith("#"):
                self.pos += 1
                nxt = self._peek()
                items.append(self._parse_node(indent + 1) if nxt is not None and nxt.indent > indent else None)
                continue
            # Re-read the item content as a virtual line at its own column.
            line.indent = indent + 1 + (len(content) - len(stripped))
            line.text = stripped
            items.append(self._parse_node(indent + 1))
        return items

    def _split_key(self, line: _Line) -> tuple[str, str] | None:
        """Return (key, rest) if the line is a mapping entry, else None."""
        text = line.text
        if not text or text[0] in "[{" or self._is_seq_item(text):
            return None
        if text[0] in "\"'":
            key, end = self._scan_quoted(text, 0, line)
            rest = text[end:]
            stripped = rest.lstrip(" ")
            if stripped.startswith(":") and (len(stripped) == 1 or stripped[1] in " \t"):
                return key, stripped[1:]
            return None
        if text[0] == "?" and (len(text) == 1 or text[1] == " "):
            raise self._error(line, "complex mapping keys (?) are not supported")
        i = 0
        while i < len(text):
            ch = text[i]
            if ch == "#" and i > 0 and text[i - 1] in " \t":
                return None
            if ch == ":" and (i + 1 == len(text) or text[i + 1] in " \t"):
                key = text[:i].rstrip()
                if not key:
                    raise self._error(line, "empty mapping key")
                if key[0] in "&*!|>%@`":
                    raise self._error(line, f"unsupported key syntax {key!r}")
                return key, text[i + 1:]
            i += 1
        return None

    def _parse_mapping(self, indent: int) -> dict[str, Any]:
        result: dict[str, Any] = {}
        while True:
            line = self._peek()
            if line is None or line.indent < indent or self._is_doc_marker(line):
                break
            if line.indent > indent:
                raise self._error(line, "unexpected indentation in mapping")
            split = self._split_key(line)
            if split is None:
                if self._is_seq_item(line.text):
                    raise self._error(line, "sequence item where a mapping key was expected")
                raise self._error(line, f"expected 'key: value', got {line.text!r}")
            raw_key, rest = split
            key = raw_key if line.text[0] in "\"'" else _resolve_plain(raw_key)
            if not isinstance(key, str):
                key = str(raw_key)
            if key in result:
                raise self._error(line, f"duplicate key {key!r}")
            self.pos += 1
            rest_stripped = rest.strip()
            if not rest_stripped or rest_stripped.startswith("#"):
                nxt = self._peek()
                if nxt is not None and nxt.indent > indent:
                    result[key] = self._parse_node(indent + 1)
                elif nxt is not None and nxt.indent == indent and self._is_seq_item(nxt.text):
                    result[key] = self._parse_sequence(indent)
                else:
                    result[key] = None
            else:
                result[key] = self._parse_inline_value(rest_stripped, line, parent_indent=indent)
        return result

    # -- scalars & flow ------------------------------------------------------------
    def _scan_quoted(self, text: str, start: int, line: _Line) -> tuple[str, int]:
        quote = text[start]
        out: list[str] = []
        i = start + 1
        while i < len(text):
            ch = text[i]
            if quote == "'":
                if ch == "'":
                    if i + 1 < len(text) and text[i + 1] == "'":
                        out.append("'")
                        i += 2
                        continue
                    return "".join(out), i + 1
                out.append(ch)
                i += 1
                continue
            if ch == '"':
                return "".join(out), i + 1
            if ch == "\\":
                if i + 1 >= len(text):
                    break
                esc = text[i + 1]
                if esc in _DQ_ESCAPES:
                    out.append(_DQ_ESCAPES[esc])
                    i += 2
                    continue
                if esc in _HEX_ESCAPES:
                    width = _HEX_ESCAPES[esc]
                    digits = text[i + 2:i + 2 + width]
                    if len(digits) != width or not re.fullmatch(r"[0-9a-fA-F]+", digits):
                        raise self._error(line, f"invalid \\{esc} escape")
                    out.append(chr(int(digits, 16)))
                    i += 2 + width
                    continue
                raise self._error(line, f"unknown escape sequence \\{esc}")
            out.append(ch)
            i += 1
        raise self._error(
            line, "unterminated quoted scalar (multi-line quoted scalars are not supported; use | or >)"
        )

    def _check_trailing(self, rest: str, line: _Line) -> None:
        rest = rest.strip()
        if rest and not rest.startswith("#"):
            raise self._error(
                line, f"unexpected text after value: {rest!r} (quote the whole value if it contains quotes)"
            )

    def _parse_inline_value(self, text: str, line: _Line, *, parent_indent: int) -> Any:
        first = text[0]
        if first in "\"'":
            value, end = self._scan_quoted(text, 0, line)
            self._check_trailing(text[end:], line)
            return value
        if first in "[{":
            return self._parse_flow_value(text, line)
        if first in "|>":
            return self._parse_block_scalar(text, line, parent_indent)
        if first in "&*":
            raise self._error(line, "YAML anchors and aliases (& / *) are not supported")
        if first == "!":
            raise self._error(line, "YAML tags (!) are not supported")
        if first in "%@`":
            raise self._error(line, f"a plain value cannot start with {first!r}; quote it")
        if first in "]},":
            raise self._error(line, f"unexpected {first!r}")
        if first == "-" and (len(text) == 1 or text[1] == " "):
            raise self._error(line, "a block sequence cannot start on the same line as a key")
        parts = [self._plain_segment(text, line)]
        # Multi-line plain scalar: more-indented continuation lines are folded with spaces.
        while self.pos < len(self.lines):
            nxt = self.lines[self.pos]
            if not nxt.text:
                # blank line inside a plain scalar -> newline (only if continued afterwards)
                look = self.pos + 1
                while look < len(self.lines) and not self.lines[look].text:
                    look += 1
                if look < len(self.lines) and self.lines[look].indent > parent_indent and \
                        not self.lines[look].text.startswith("#"):
                    parts.append("\n" * (look - self.pos))
                    self.pos = look
                    continue
                break
            if nxt.indent <= parent_indent or nxt.text.startswith("#"):
                break
            if self._is_doc_marker(nxt):
                break
            parts.append(self._plain_segment(nxt.text, nxt))
            self.pos += 1
        joined = ""
        for part in parts:
            if part.startswith("\n"):
                joined += part
            elif joined and not joined.endswith("\n"):
                joined += " " + part
            else:
                joined += part
        return _resolve_plain(joined) if len(parts) == 1 else joined

    def _plain_segment(self, text: str, line: _Line) -> str:
        cut = len(text)
        for i, ch in enumerate(text):
            if ch == "#" and i > 0 and text[i - 1] in " \t":
                cut = i
                break
        segment = text[:cut].rstrip()
        if re.search(r":(\s|$)", segment):
            raise self._error(
                line, f"plain value contains ': ' ({segment!r}); wrap the value in quotes"
            )
        return segment

    def _parse_block_scalar(self, header: str, line: _Line, parent_indent: int) -> str:
        m = re.match(r"^([|>])([+-]?)([1-9]?)([+-]?)\s*(#.*)?$", header)
        if not m or (m.group(2) and m.group(4)):
            raise self._error(line, f"invalid block scalar header {header!r}")
        style = m.group(1)
        chomp = m.group(2) or m.group(4)
        explicit = int(m.group(3)) if m.group(3) else None

        body: list[_Line] = []
        while self.pos < len(self.lines):
            nxt = self.lines[self.pos]
            raw = self.raw[nxt.number - 1]
            if raw.strip() == "":
                body.append(nxt)
                self.pos += 1
                continue
            if nxt.indent <= parent_indent or self._is_doc_marker(nxt):
                break
            body.append(nxt)
            self.pos += 1

        content_lines = [self.raw[b.number - 1] for b in body]
        # Trailing blank lines belong to the scalar only for chomping purposes.
        non_blank = [ln for ln in content_lines if ln.strip()]
        if explicit is not None:
            block_indent = parent_indent + explicit if parent_indent >= 0 else explicit
        elif non_blank:
            block_indent = min(len(ln) - len(ln.lstrip(" ")) for ln in non_blank[:1])
        else:
            block_indent = parent_indent + 1
        texts: list[str] = []
        for ln in content_lines:
            if ln.strip() == "":
                texts.append("")
                continue
            ind = len(ln) - len(ln.lstrip(" "))
            if ind < block_indent:
                raise self._error(line, "block scalar line is less indented than its first line")
            texts.append(ln[block_indent:])

        # Split trailing empty lines for chomping.
        trailing = 0
        while texts and texts[-1] == "":
            texts.pop()
            trailing += 1
        if not texts:
            return "\n" * trailing if chomp == "+" else ""

        # Join content lines. Literal (|) keeps every line break. Folded (>) turns a single
        # break between two normally-indented lines into a space; k empty lines between them
        # become k newlines; breaks next to more-indented lines are kept.
        value = ""
        prev: str | None = None
        empties = 0
        for text in texts:
            if text == "":
                empties += 1
                continue
            if prev is None:
                value = "\n" * empties + text
            elif style == ">" and not prev.startswith((" ", "\t")) and not text.startswith((" ", "\t")):
                value += (" " if empties == 0 else "\n" * empties) + text
            else:
                value += "\n" + "\n" * empties + text
            prev = text
            empties = 0

        if chomp == "-":
            return value
        if chomp == "+":
            return value + "\n" + "\n" * trailing
        return value + "\n"

    def _parse_flow_value(self, text: str, line: _Line) -> Any:
        """Parse a flow collection, joining continuation lines until brackets balance."""
        buf = text
        while True:
            buf, depth = self._strip_flow_comments(buf)
            if depth <= 0:
                break
            if self.pos >= len(self.lines):
                raise self._error(line, "unterminated flow collection")
            buf += "\n" + self.lines[self.pos].text
            self.pos += 1
        value, end = self._flow_node(buf, 0, line)
        self._check_trailing(buf[end:], line)
        return value

    @staticmethod
    def _strip_flow_comments(buf: str) -> tuple[str, int]:
        """Remove '#' comments outside quotes; return (text, bracket depth)."""
        out: list[str] = []
        depth, in_q, i = 0, "", 0
        token_start = True  # quotes only open a scalar at the start of a flow token
        while i < len(buf):
            ch = buf[i]
            if in_q:
                out.append(ch)
                if in_q == "'" and ch == "'" and i + 1 < len(buf) and buf[i + 1] == "'":
                    out.append("'")
                    i += 2
                    continue
                if in_q == '"' and ch == "\\" and i + 1 < len(buf):
                    out.append(buf[i + 1])
                    i += 2
                    continue
                if ch == in_q:
                    in_q = ""
                i += 1
                continue
            if ch in "\"'" and token_start:
                in_q = ch
                token_start = False
            elif ch in "[{,":
                depth += ch != ","
                token_start = True
            elif ch in "]}":
                depth -= 1
                token_start = False
            elif ch == ":" and (i + 1 >= len(buf) or buf[i + 1] in " \t\n,]}"):
                token_start = True
            elif ch == "#" and (not out or out[-1] in " \t\n"):
                nl = buf.find("\n", i)
                i = len(buf) if nl == -1 else nl
                continue
            elif ch not in " \t\n":
                token_start = False
            out.append(ch)
            i += 1
        return "".join(out), depth

    def _flow_skip(self, s: str, i: int) -> int:
        while i < len(s) and s[i] in " \t\n":
            i += 1
        return i

    def _flow_node(self, s: str, i: int, line: _Line) -> tuple[Any, int]:
        i = self._flow_skip(s, i)
        if i >= len(s):
            raise self._error(line, "unexpected end of flow collection")
        ch = s[i]
        if ch == "[":
            items: list[Any] = []
            i = self._flow_skip(s, i + 1)
            if i < len(s) and s[i] == "]":
                return items, i + 1
            while True:
                value, i = self._flow_entry(s, i, line, in_mapping=False)
                items.append(value)
                i = self._flow_skip(s, i)
                if i < len(s) and s[i] == ",":
                    i = self._flow_skip(s, i + 1)
                    if i < len(s) and s[i] == "]":
                        return items, i + 1
                    continue
                if i < len(s) and s[i] == "]":
                    return items, i + 1
                raise self._error(line, "expected ',' or ']' in flow sequence")
        if ch == "{":
            mapping: dict[str, Any] = {}
            i = self._flow_skip(s, i + 1)
            if i < len(s) and s[i] == "}":
                return mapping, i + 1
            while True:
                key, i = self._flow_scalar(s, i, line, stop=",:}]")
                i = self._flow_skip(s, i)
                if i < len(s) and s[i] == ":":
                    value, i = self._flow_node_or_empty(s, i + 1, line)
                else:
                    value = None
                key = key if isinstance(key, str) else str(key)
                if key in mapping:
                    raise self._error(line, f"duplicate key {key!r} in flow mapping")
                mapping[key] = value
                i = self._flow_skip(s, i)
                if i < len(s) and s[i] == ",":
                    i = self._flow_skip(s, i + 1)
                    if i < len(s) and s[i] == "}":
                        return mapping, i + 1
                    continue
                if i < len(s) and s[i] == "}":
                    return mapping, i + 1
                raise self._error(line, "expected ',' or '}' in flow mapping")
        return self._flow_scalar(s, i, line, stop=",]}")

    def _flow_node_or_empty(self, s: str, i: int, line: _Line) -> tuple[Any, int]:
        j = self._flow_skip(s, i)
        if j < len(s) and s[j] in ",}":
            return None, j
        return self._flow_node(s, j, line)

    def _flow_entry(self, s: str, i: int, line: _Line, *, in_mapping: bool) -> tuple[Any, int]:
        i = self._flow_skip(s, i)
        if i < len(s) and s[i] in "[{":
            return self._flow_node(s, i, line)
        value, j = self._flow_scalar(s, i, line, stop=",]}:")
        k = self._flow_skip(s, j)
        if k < len(s) and s[k] == ":" and (k + 1 >= len(s) or s[k + 1] in " \t\n,]}"):
            # single-pair mapping inside a flow sequence: [a: 1]
            inner, k = self._flow_node_or_empty(s, k + 1, line)
            return {value if isinstance(value, str) else str(value): inner}, k
        return value, j

    def _flow_scalar(self, s: str, i: int, line: _Line, *, stop: str) -> tuple[Any, int]:
        i = self._flow_skip(s, i)
        if i < len(s) and s[i] in "\"'":
            value, end = self._scan_quoted(s, i, line)
            return value, end
        if i < len(s) and s[i] in "&*!":
            raise self._error(line, "anchors, aliases and tags are not supported")
        j = i
        while j < len(s):
            ch = s[j]
            if ch in ",[]{}":
                break
            if ch == ":" and ":" in stop and (j + 1 >= len(s) or s[j + 1] in " \t\n,]}"):
                break
            j += 1
        text = " ".join(part.strip() for part in s[i:j].split("\n")).strip()
        return _resolve_plain(text), j


def parse_yaml(text: str) -> Any:
    """Parse a YAML document (supported subset, see module notes) into Python objects."""
    return _YamlParser(text).parse()


def load_yaml_file(path: str | Path) -> Any:
    """Read and parse a UTF-8 YAML file."""
    p = Path(path)
    try:
        return parse_yaml(p.read_text(encoding="utf-8"))
    except YamlError as exc:
        raise YamlError(f"{p.name}: {exc}") from None


# ===========================================================================
# 2. Expression language
# ===========================================================================
#
# Expressions use Python syntax but are *interpreted* from a whitelisted AST (never
# eval'd). Semantics are chosen for clinical data QC:
#   * Bare names are column references; use col("ODD NAME") for other names.
#   * Null (missing / blank) handling:
#       - == and != treat null as a value: null == null is true, null == "Y" is false;
#       - <, <=, >, >=, arithmetic and functions propagate null ("unknown");
#       - and / or / not use three-valued (Kleene) logic;
#       - division by zero yields null (like SQL NULLIF).
#   * Numeric strings (untyped CSV) are coerced to numbers for arithmetic, ordering and
#     number-vs-string equality; two strings compare as strings with ==.
#   * ISO dates compare correctly as strings of equal precision; date(x) / days(a, b) /
#     study_day(date, ref) give explicit date handling.

class _EvalError(Exception):
    """Row-level evaluation failure (e.g. arithmetic on text)."""


def _as_number(value: Any) -> float | int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return None if (isinstance(value, float) and math.isnan(value)) else value
    if isinstance(value, str):
        try:
            parsed = float(value.strip())
        except ValueError:
            return None
        return parsed if math.isfinite(parsed) else None
    return None


def _as_date(value: Any) -> dt.date | None:
    if value is None:
        return None
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, str) and len(value) >= 10:
        try:
            return dt.date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def _truth(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


def _eq(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if isinstance(a, (dt.date, dt.datetime)) or isinstance(b, (dt.date, dt.datetime)):
        da, db = _as_date(a), _as_date(b)
        return da is not None and da == db
    a_num, b_num = isinstance(a, (int, float)), isinstance(b, (int, float))
    if a_num != b_num:  # number vs string: compare numerically when the string is numeric
        na, nb = _as_number(a), _as_number(b)
        return na is not None and nb is not None and na == nb
    return a == b


def _order(op: Callable[[Any, Any], bool], symbol: str, a: Any, b: Any) -> bool | None:
    if a is None or b is None:
        return None
    if isinstance(a, (dt.date, dt.datetime)) or isinstance(b, (dt.date, dt.datetime)):
        da, db = _as_date(a), _as_date(b)
        return None if da is None or db is None else op(da, db)
    na, nb = _as_number(a), _as_number(b)
    if na is not None and nb is not None:
        return op(na, nb)
    if isinstance(a, str) and isinstance(b, str):
        return op(a, b)
    raise _EvalError(f"cannot compare {a!r} {symbol} {b!r}")


def _arith(op: Callable[[Any, Any], Any], symbol: str, a: Any, b: Any) -> Any:
    if a is None or b is None:
        return None
    na, nb = _as_number(a), _as_number(b)
    if na is not None and nb is not None:
        try:
            result = op(na, nb)
        except ZeroDivisionError:
            return None
        except OverflowError as exc:
            raise _EvalError(f"numeric overflow in {symbol}") from exc
        if isinstance(result, complex):
            raise _EvalError(f"complex result for {na!r} {symbol} {nb!r}")
        return result
    if symbol == "+" and isinstance(a, str) and isinstance(b, str):
        return a + b
    raise _EvalError(f"cannot compute {a!r} {symbol} {b!r}")


def _f_round(x: Any, digits: Any = 0) -> Any:
    n = _as_number(x)
    if n is None:
        return None
    d = _as_number(digits)
    if d is None or int(d) != d:
        raise _EvalError("round() digits must be an integer")
    return round_half_away(float(n), int(d))


def _f_minmax(pick: Callable[..., Any]) -> Callable[..., Any]:
    def inner(*args: Any) -> Any:
        vals = [a for a in args if a is not None]
        if not vals:
            return None
        nums = [_as_number(v) for v in vals]
        if all(n is not None for n in nums):
            return pick(nums)
        try:
            return pick(vals)
        except TypeError as exc:
            raise _EvalError(str(exc)) from exc
    return inner


def _f_str(fn: Callable[[str], Any]) -> Callable[[Any], Any]:
    def inner(x: Any) -> Any:
        if x is None:
            return None
        if not isinstance(x, str):
            x = str(x)
        return fn(x)
    return inner


def _f_study_day(date_value: Any, ref_value: Any) -> int | None:
    d, r = _as_date(date_value), _as_date(ref_value)
    if d is None or r is None:
        return None
    return study_day(d.isoformat(), r.isoformat())


def _f_days(a: Any, b: Any) -> int | None:
    da, db = _as_date(a), _as_date(b)
    return None if da is None or db is None else (da - db).days


def _f_isclose(a: Any, b: Any, abs_tol: Any = 0.0, rel_tol: Any = 0.0) -> bool | None:
    na, nb = _as_number(a), _as_number(b)
    if a is None or b is None:
        return None
    if na is None or nb is None:
        raise _EvalError(f"isclose() needs numbers, got {a!r} and {b!r}")
    return math.isclose(float(na), float(nb), abs_tol=float(abs_tol or 0), rel_tol=float(rel_tol or 0))


_REGEX_CACHE: dict[str, re.Pattern[str]] = {}


def _f_matches(value: Any, pattern: Any) -> bool | None:
    if value is None:
        return None
    if not isinstance(pattern, str):
        raise _EvalError("matches() pattern must be a string")
    compiled = _REGEX_CACHE.get(pattern)
    if compiled is None:
        try:
            compiled = _REGEX_CACHE.setdefault(pattern, re.compile(pattern))
        except re.error as exc:
            raise _EvalError(f"invalid regex {pattern!r}: {exc}") from exc
    return compiled.fullmatch(str(value)) is not None


def _f_text(x: Any) -> str | None:
    if x is None:
        return None
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return str(x)


def _f_substr(x: Any, start: Any, length: Any = None) -> str | None:
    """SAS/R-style substring: 1-based ``start``, optional ``length``."""
    if x is None:
        return None
    try:
        begin = int(start)
        size = None if length is None else int(length)
    except (TypeError, ValueError):
        raise _EvalError(f"substr() needs whole-number positions, got {start!r}, {length!r}") from None
    if begin < 1 or (size is not None and size < 0):
        raise _EvalError("substr() start is 1-based and length cannot be negative")
    text = _f_text(x) or ""
    return text[begin - 1:] if size is None else text[begin - 1:begin - 1 + size]


#: name -> (callable, min args, max args or None for variadic)
FUNCTIONS: dict[str, tuple[Callable[..., Any], int, int | None]] = {
    "abs": (lambda x: None if _as_number(x) is None else abs(_as_number(x)), 1, 1),
    "round": (_f_round, 1, 2),
    "min": (_f_minmax(min), 1, None),
    "max": (_f_minmax(max), 1, None),
    "len": (_f_str(len), 1, 1),
    "upper": (_f_str(str.upper), 1, 1),
    "lower": (_f_str(str.lower), 1, 1),
    "strip": (_f_str(str.strip), 1, 1),
    "coalesce": (lambda *a: next((v for v in a if v is not None), None), 1, None),
    "is_null": (lambda x: x is None, 1, 1),
    "not_null": (lambda x: x is not None, 1, 1),
    "num": (_as_number, 1, 1),
    "text": (_f_text, 1, 1),
    "date": (_as_date, 1, 1),
    "days": (_f_days, 2, 2),
    "study_day": (_f_study_day, 2, 2),
    "isclose": (_f_isclose, 2, 4),
    "matches": (_f_matches, 2, 2),
    "substr": (_f_substr, 2, 3),
}

_BINOPS: dict[type, tuple[str, Callable[[Any, Any], Any]]] = {
    ast.Add: ("+", lambda a, b: a + b),
    ast.Sub: ("-", lambda a, b: a - b),
    ast.Mult: ("*", lambda a, b: a * b),
    ast.Div: ("/", lambda a, b: a / b),
    ast.FloorDiv: ("//", lambda a, b: a // b),
    ast.Mod: ("%", lambda a, b: a % b),
    ast.Pow: ("**", lambda a, b: a ** b),
}
_ORDER_OPS: dict[type, tuple[str, Callable[[Any, Any], bool]]] = {
    ast.Lt: ("<", lambda a, b: a < b),
    ast.LtE: ("<=", lambda a, b: a <= b),
    ast.Gt: (">", lambda a, b: a > b),
    ast.GtE: (">=", lambda a, b: a >= b),
}

Evaluator = Callable[[Mapping[str, Any]], Any]


@dataclass(frozen=True)
class Expression:
    """A compiled, side-effect-free row expression."""

    source: str
    columns: tuple[str, ...]
    _fn: Evaluator = field(repr=False, compare=False)

    def evaluate(self, row: Mapping[str, Any]) -> Any:
        return self._fn(row)


def compile_expression(source: Any) -> Expression:
    """Compile an expression string; raises RulesError on syntax or disallowed constructs."""
    if isinstance(source, bool) or not isinstance(source, (str, int, float)):
        raise RulesError(f"expression must be a string, got {source!r}")
    text = str(source).strip()
    if not text:
        raise RulesError("empty expression")
    try:
        tree = ast.parse(text.replace("\n", " "), mode="eval")
    except SyntaxError as exc:
        raise RulesError(f"invalid expression {text!r}: {exc.msg}") from None
    columns: dict[str, None] = {}
    fn = _compile_node(tree.body, text, columns)
    return Expression(source=text, columns=tuple(columns), _fn=fn)


def _compile_node(node: ast.AST, src: str, columns: dict[str, None]) -> Evaluator:
    def bad(what: str) -> RulesError:
        return RulesError(f"{what} is not allowed in rule expressions: {src!r}")

    if isinstance(node, ast.Constant):
        value = node.value
        if not (value is None or isinstance(value, (bool, int, float, str))):
            raise bad(f"constant {value!r}")
        return lambda row: value

    if isinstance(node, ast.Name):
        name = node.id
        columns[name] = None
        return lambda row: blank_to_none(row.get(name))

    if isinstance(node, (ast.Tuple, ast.List)):
        parts = [_compile_node(e, src, columns) for e in node.elts]
        return lambda row: tuple(p(row) for p in parts)

    if isinstance(node, ast.BoolOp):
        parts = [_compile_node(v, src, columns) for v in node.values]
        if isinstance(node.op, ast.And):
            def and_(row: Mapping[str, Any]) -> bool | None:
                result: bool | None = True
                for p in parts:
                    t = _truth(p(row))
                    if t is False:
                        return False
                    if t is None:
                        result = None
                return result
            return and_

        def or_(row: Mapping[str, Any]) -> bool | None:
            result: bool | None = False
            for p in parts:
                t = _truth(p(row))
                if t is True:
                    return True
                if t is None:
                    result = None
            return result
        return or_

    if isinstance(node, ast.UnaryOp):
        operand = _compile_node(node.operand, src, columns)
        if isinstance(node.op, ast.Not):
            return lambda row: (lambda t: None if t is None else not t)(_truth(operand(row)))
        if isinstance(node.op, (ast.USub, ast.UAdd)):
            sign = -1 if isinstance(node.op, ast.USub) else 1
            return lambda row: _arith(lambda a, b: a * b, "unary -" if sign < 0 else "unary +", sign, operand(row))
        raise bad(type(node.op).__name__)

    if isinstance(node, ast.BinOp):
        spec = _BINOPS.get(type(node.op))
        if spec is None:
            raise bad(f"operator {type(node.op).__name__}")
        symbol, op = spec
        left = _compile_node(node.left, src, columns)
        right = _compile_node(node.right, src, columns)
        return lambda row: _arith(op, symbol, left(row), right(row))

    if isinstance(node, ast.IfExp):
        test = _compile_node(node.test, src, columns)
        body = _compile_node(node.body, src, columns)
        orelse = _compile_node(node.orelse, src, columns)
        return lambda row: body(row) if _truth(test(row)) is True else orelse(row)

    if isinstance(node, ast.Compare):
        operands = [_compile_node(node.left, src, columns)]
        checks: list[Callable[[Any, Any], bool | None]] = []
        for op, comparator in zip(node.ops, node.comparators):
            if isinstance(op, (ast.Is, ast.IsNot)):
                if not (isinstance(comparator, ast.Constant) and comparator.value is None):
                    raise bad("'is' with anything but None")
                negate = isinstance(op, ast.IsNot)
                checks.append(lambda a, b, n=negate: (a is not None) if n else (a is None))
            elif isinstance(op, ast.Eq):
                checks.append(_eq)
            elif isinstance(op, ast.NotEq):
                checks.append(lambda a, b: not _eq(a, b))
            elif isinstance(op, (ast.In, ast.NotIn)):
                negate = isinstance(op, ast.NotIn)

                def member(a: Any, b: Any, n: bool = negate) -> bool | None:
                    if b is None:
                        return None
                    if isinstance(b, str):
                        if a is None:
                            return None
                        found = str(a) in b
                    elif isinstance(b, tuple):
                        found = any(_eq(a, item) for item in b)
                    else:
                        raise _EvalError(f"'in' needs a list or text on the right, got {b!r}")
                    return (not found) if n else found
                checks.append(member)
            elif type(op) in _ORDER_OPS:
                symbol, fn = _ORDER_OPS[type(op)]
                checks.append(lambda a, b, f=fn, s=symbol: _order(f, s, a, b))
            else:
                raise bad(f"comparison {type(op).__name__}")
            operands.append(_compile_node(comparator, src, columns))

        def compare(row: Mapping[str, Any]) -> bool | None:
            values = [operands[0](row)]
            result: bool | None = True
            for i, check in enumerate(checks):
                values.append(operands[i + 1](row))
                outcome = check(values[i], values[i + 1])
                if outcome is False:
                    return False
                if outcome is None:
                    result = None
            return result
        return compare

    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name):
            raise bad("calling anything but a built-in function")
        fname = node.func.id
        if node.keywords:
            raise bad("keyword arguments")
        if any(isinstance(a, ast.Starred) for a in node.args):
            raise bad("*args")
        if fname == "col":
            if len(node.args) != 1 or not (isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                raise RulesError(f"col() takes one quoted column name: {src!r}")
            name = node.args[0].value
            columns[name] = None
            return lambda row: blank_to_none(row.get(name))
        if fname not in FUNCTIONS:
            raise RulesError(
                f"unknown function {fname}() in {src!r}; available: {', '.join(sorted(FUNCTIONS))}, col"
            )
        func, lo, hi = FUNCTIONS[fname]
        if len(node.args) < lo or (hi is not None and len(node.args) > hi):
            expected = f"{lo}" if lo == hi else (f"{lo}+" if hi is None else f"{lo}-{hi}")
            raise RulesError(f"{fname}() takes {expected} argument(s): {src!r}")
        args = [_compile_node(a, src, columns) for a in node.args]

        def call(row: Mapping[str, Any]) -> Any:
            try:
                return func(*[a(row) for a in args])
            except _EvalError:
                raise
            except (TypeError, ValueError, OverflowError) as exc:
                raise _EvalError(f"{fname}(): {exc}") from exc
        return call

    raise bad(type(node).__name__)


# ===========================================================================
# 3. Rule packs
# ===========================================================================

RULE_TYPES = ("cross_column", "conditional", "tolerance", "drift")
SEVERITIES = ("error", "warning", "info")
ON_NULL = ("skip", "fail", "pass")
DRIFT_METRICS = (
    "row_count", "mean", "median", "std", "min", "max", "sum",
    "null_rate", "distinct_count", "category_share",
)
_COMMON_KEYS = {
    "id", "type", "description", "severity", "dataset", "datasets", "where",
    "on_null", "max_failures", "message", "enabled", "tags",
}
_TYPE_KEYS = {
    "cross_column": {"assert"},
    "conditional": {"when", "then", "otherwise"},
    "tolerance": {"actual", "expected", "abs_tol", "rel_tol"},
    "drift": {"metric", "column", "by", "max_abs_change", "max_rel_change"},
}
_PACK_KEYS = {"name", "version", "description", "defaults", "rules"}
_DEFAULT_KEYS = {"severity", "on_null", "dataset", "datasets", "max_failures"}


@dataclass(frozen=True)
class Rule:
    """One validated rule from a pack."""

    id: str
    type: str
    pack: str
    severity: str = "error"
    datasets: tuple[str, ...] | None = None  # None = every dataset
    description: str = ""
    where: Expression | None = None
    on_null: str = "skip"
    max_failures: int = 0
    message: str | None = None
    assert_: Expression | None = None
    when: Expression | None = None
    then: Expression | None = None
    otherwise: Expression | None = None
    actual: Expression | None = None
    expected: Expression | None = None
    abs_tol: float = 0.0
    rel_tol: float = 0.0
    metric: str | None = None
    column: str | None = None
    by: tuple[str, ...] = ()
    max_abs_change: float | None = None
    max_rel_change: float | None = None

    @property
    def expressions(self) -> tuple[Expression, ...]:
        return tuple(
            e for e in (self.where, self.assert_, self.when, self.then, self.otherwise,
                        self.actual, self.expected) if e is not None
        )

    def required_columns(self) -> list[str]:
        cols: dict[str, None] = {}
        for expr in self.expressions:
            cols.update(dict.fromkeys(expr.columns))
        if self.column:
            cols[self.column] = None
        cols.update(dict.fromkeys(self.by))
        return list(cols)

    def summary(self) -> str:
        if self.type == "cross_column":
            return f"assert {self.assert_.source}"  # type: ignore[union-attr]
        if self.type == "conditional":
            text = f"when {self.when.source} then {self.then.source}"  # type: ignore[union-attr]
            return text + (f" otherwise {self.otherwise.source}" if self.otherwise else "")
        if self.type == "tolerance":
            return (
                f"{self.actual.source} ~= {self.expected.source} "  # type: ignore[union-attr]
                f"(abs_tol={self.abs_tol:g}, rel_tol={self.rel_tol:g})"
            )
        limits = []
        if self.max_abs_change is not None:
            limits.append(f"max_abs_change={self.max_abs_change:g}")
        if self.max_rel_change is not None:
            limits.append(f"max_rel_change={self.max_rel_change:g}")
        target = f"({self.column})" if self.column else ""
        by = f" by {', '.join(self.by)}" if self.by else ""
        return f"drift {self.metric}{target}{by} {' '.join(limits)}"


@dataclass(frozen=True)
class RulePack:
    name: str
    source: str
    rules: tuple[Rule, ...]
    description: str = ""
    version: Any = None


@dataclass(frozen=True)
class RuleSet:
    """One or more packs evaluated together (rule ids unique across packs)."""

    packs: tuple[RulePack, ...]

    @property
    def rules(self) -> tuple[Rule, ...]:
        return tuple(r for p in self.packs for r in p.rules)

    @property
    def names(self) -> list[str]:
        return [p.name for p in self.packs]


def _number(value: Any, where: str, *, allow_none: bool = False) -> float | None:
    if value is None and allow_none:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise RulesError(f"{where} must be a finite, non-negative number, got {value!r}")
    return float(value)


def _dataset_list(value: Any, where: str) -> tuple[str, ...] | None:
    if value is None or value == "*":
        return None
    if isinstance(value, str):
        return (value.strip().upper(),)
    if isinstance(value, list) and value and all(isinstance(v, str) and v.strip() for v in value):
        return tuple(v.strip().upper() for v in value)
    raise RulesError(f"{where} must be a dataset name or a list of names, got {value!r}")


def _parse_rule(raw: Any, index: int, pack: str, defaults: Mapping[str, Any]) -> Rule | None:
    where = f"{pack}: rules[{index}]"
    if not isinstance(raw, dict):
        raise RulesError(f"{where} must be a mapping")
    rid = raw.get("id")
    if not isinstance(rid, (str, int)) or isinstance(rid, bool) or not str(rid).strip():
        raise RulesError(f"{where}: 'id' is required")
    rid = str(rid).strip()
    where = f"{pack}: rule {rid!r}"
    rtype = raw.get("type")
    if rtype not in RULE_TYPES:
        raise RulesError(f"{where}: 'type' must be one of {', '.join(RULE_TYPES)}, got {rtype!r}")
    allowed = _COMMON_KEYS | _TYPE_KEYS[rtype]
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise RulesError(f"{where}: unknown key(s) {unknown} for a {rtype} rule; allowed: {sorted(allowed)}")
    enabled = raw.get("enabled", True)
    if not isinstance(enabled, bool):
        raise RulesError(f"{where}: 'enabled' must be true or false")
    if not enabled:
        return None
    if "dataset" in raw and "datasets" in raw:
        raise RulesError(f"{where}: use either 'dataset' or 'datasets'")

    severity = raw.get("severity", defaults.get("severity", "error"))
    if severity not in SEVERITIES:
        raise RulesError(f"{where}: severity must be one of {', '.join(SEVERITIES)}, got {severity!r}")
    on_null = raw.get("on_null", defaults.get("on_null", "skip"))
    if on_null not in ON_NULL:
        raise RulesError(f"{where}: on_null must be one of {', '.join(ON_NULL)}, got {on_null!r}")
    max_failures = raw.get("max_failures", defaults.get("max_failures", 0))
    if isinstance(max_failures, bool) or not isinstance(max_failures, int) or max_failures < 0:
        raise RulesError(f"{where}: max_failures must be a non-negative integer")
    ds_raw = raw.get("dataset", raw.get("datasets", defaults.get("dataset", defaults.get("datasets"))))
    datasets = _dataset_list(ds_raw, f"{where}: dataset")
    for text_key in ("description", "message"):
        if text_key in raw and not isinstance(raw[text_key], str):
            raise RulesError(f"{where}: {text_key!r} must be text")
    tags = raw.get("tags", [])
    if not isinstance(tags, list):
        raise RulesError(f"{where}: 'tags' must be a list")

    def expr(key: str, required: bool) -> Expression | None:
        if key not in raw or raw[key] is None:
            if required:
                raise RulesError(f"{where}: {key!r} is required for a {rtype} rule")
            return None
        try:
            return compile_expression(raw[key])
        except RulesError as exc:
            raise RulesError(f"{where}: {key}: {exc}") from None

    kwargs: dict[str, Any] = {
        "id": rid,
        "type": rtype,
        "pack": pack,
        "severity": severity,
        "datasets": datasets,
        "description": raw.get("description", "") or "",
        "where": expr("where", False),
        "on_null": on_null,
        "max_failures": max_failures,
        "message": raw.get("message"),
    }
    if rtype == "cross_column":
        kwargs["assert_"] = expr("assert", True)
    elif rtype == "conditional":
        kwargs["when"] = expr("when", True)
        kwargs["then"] = expr("then", True)
        kwargs["otherwise"] = expr("otherwise", False)
    elif rtype == "tolerance":
        kwargs["actual"] = expr("actual", True)
        kwargs["expected"] = expr("expected", True)
        kwargs["abs_tol"] = _number(raw.get("abs_tol", 1e-9), f"{where}: abs_tol")
        kwargs["rel_tol"] = _number(raw.get("rel_tol", 0.0), f"{where}: rel_tol")
    else:
        metric = raw.get("metric")
        if metric not in DRIFT_METRICS:
            raise RulesError(f"{where}: metric must be one of {', '.join(DRIFT_METRICS)}, got {metric!r}")
        column = raw.get("column")
        if metric != "row_count" and (not isinstance(column, str) or not column.strip()):
            raise RulesError(f"{where}: 'column' is required for metric {metric}")
        if metric == "row_count" and column is not None:
            raise RulesError(f"{where}: 'column' is not used by metric row_count")
        by = raw.get("by", [])
        if isinstance(by, str):
            by = [by]
        if not isinstance(by, list) or not all(isinstance(b, str) and b.strip() for b in by):
            raise RulesError(f"{where}: 'by' must be a column name or a list of column names")
        max_abs = _number(raw.get("max_abs_change"), f"{where}: max_abs_change", allow_none=True)
        max_rel = _number(raw.get("max_rel_change"), f"{where}: max_rel_change", allow_none=True)
        if max_abs is None and max_rel is None:
            raise RulesError(f"{where}: set max_abs_change and/or max_rel_change")
        if metric == "category_share" and max_rel is not None:
            raise RulesError(f"{where}: category_share supports max_abs_change only (shares are already proportions)")
        kwargs.update(
            metric=metric,
            column=column.strip() if isinstance(column, str) else None,
            by=tuple(b.strip() for b in by),
            max_abs_change=max_abs,
            max_rel_change=max_rel,
        )
    return Rule(**kwargs)


def load_rule_pack(source: str | Path | Mapping[str, Any], *, name: str | None = None) -> RulePack:
    """Load and validate one rule pack from a YAML file path or an already-parsed mapping."""
    if isinstance(source, Mapping):
        data: Any = dict(source)
        origin = name or str(data.get("name") or "inline")
    else:
        path = Path(source)
        if not path.is_file():
            raise RulesError(f"Rule pack not found: {path}")
        try:
            data = load_yaml_file(path)
        except YamlError as exc:
            raise RulesError(f"Invalid YAML in rule pack {path}: {exc}") from None
        origin = str(path)
    if not isinstance(data, dict):
        raise RulesError(f"{origin}: a rule pack must be a mapping with a 'rules' list")
    unknown = sorted(set(data) - _PACK_KEYS)
    if unknown:
        raise RulesError(f"{origin}: unknown top-level key(s) {unknown}; allowed: {sorted(_PACK_KEYS)}")
    pack_name = str(data.get("name") or name or Path(origin).stem)
    defaults = data.get("defaults") or {}
    if not isinstance(defaults, dict):
        raise RulesError(f"{origin}: 'defaults' must be a mapping")
    bad_defaults = sorted(set(defaults) - _DEFAULT_KEYS)
    if bad_defaults:
        raise RulesError(f"{origin}: unknown default(s) {bad_defaults}; allowed: {sorted(_DEFAULT_KEYS)}")
    raw_rules = data.get("rules")
    if not isinstance(raw_rules, list) or not raw_rules:
        raise RulesError(f"{origin}: 'rules' must be a non-empty list")
    rules: list[Rule] = []
    seen: set[str] = set()
    for idx, raw in enumerate(raw_rules):
        rule = _parse_rule(raw, idx, pack_name, defaults)
        if rule is None:
            continue
        if rule.id in seen:
            raise RulesError(f"{origin}: duplicate rule id {rule.id!r}")
        seen.add(rule.id)
        rules.append(rule)
    description = data.get("description") or ""
    return RulePack(name=pack_name, source=origin, rules=tuple(rules),
                    description=str(description), version=data.get("version"))


def load_rule_packs(sources: Iterable[str | Path] | str | Path) -> RuleSet:
    """Load rule packs from files and/or directories (every *.yaml / *.yml inside, sorted)."""
    if isinstance(sources, (str, Path)):
        sources = [sources]
    packs: list[RulePack] = []
    for src in sources:
        path = Path(src)
        if path.is_dir():
            files = sorted(p for p in path.iterdir() if p.suffix.lower() in (".yaml", ".yml") and p.is_file())
            if not files:
                raise RulesError(f"No *.yaml rule packs found in {path}")
            packs.extend(load_rule_pack(f) for f in files)
        else:
            packs.append(load_rule_pack(path))
    owner: dict[str, str] = {}
    for pack in packs:
        for rule in pack.rules:
            if rule.id in owner:
                raise RulesError(
                    f"Rule id {rule.id!r} is defined in both {owner[rule.id]!r} and {pack.name!r}"
                )
            owner[rule.id] = pack.name
    return RuleSet(packs=tuple(packs))


def _as_ruleset(rules: RuleSet | RulePack | Sequence[RulePack]) -> RuleSet:
    if isinstance(rules, RuleSet):
        return rules
    if isinstance(rules, RulePack):
        return RuleSet(packs=(rules,))
    return RuleSet(packs=tuple(rules))


# ===========================================================================
# 4. Evaluation
# ===========================================================================

def _example_key_columns(table: DatasetTable, key_columns: Sequence[str] | None) -> list[str]:
    if key_columns:
        return [c for c in key_columns if c in table.columns]
    if "RECORD_ID" in table.columns:
        return ["RECORD_ID"]
    return [c for c in ("USUBJID", "PARAMCD", "AVISIT") if c in table.columns]


def _row_example(idx: int, row: Mapping[str, Any], keys: Sequence[str], cols: Sequence[str]) -> dict[str, Any]:
    example: dict[str, Any] = {"row": idx}
    for c in list(keys) + [c for c in cols if c not in keys]:
        example[c] = blank_to_none(row.get(c))
    return example


def _evaluate_row_rule(
    rule: Rule,
    table: DatasetTable,
    *,
    side: str,
    key_cols: Sequence[str],
    max_examples: int,
) -> RuleFinding:
    cols = rule.required_columns()
    finding = RuleFinding(
        rule_id=rule.id, rule_type=rule.type, dataset=table.name, severity=rule.severity,
        status="pass", side=side, description=rule.description, pack=rule.pack,
    )
    for idx, row in enumerate(table.rows):
        try:
            if rule.where is not None and _truth(rule.where.evaluate(row)) is not True:
                continue
            extra: dict[str, Any] = {}
            if rule.type == "cross_column":
                finding.checked += 1
                outcome = _truth(rule.assert_.evaluate(row))  # type: ignore[union-attr]
            elif rule.type == "conditional":
                cond = _truth(rule.when.evaluate(row))  # type: ignore[union-attr]
                if cond is True:
                    branch = rule.then
                elif cond is False and rule.otherwise is not None:
                    branch = rule.otherwise
                else:
                    continue
                finding.checked += 1
                outcome = _truth(branch.evaluate(row))  # type: ignore[union-attr]
            else:  # tolerance
                finding.checked += 1
                actual = rule.actual.evaluate(row)  # type: ignore[union-attr]
                expected = rule.expected.evaluate(row)  # type: ignore[union-attr]
                extra = {"actual": actual, "expected": expected}
                if actual is None and expected is None:
                    outcome = True
                elif actual is None or expected is None:
                    outcome = None
                else:
                    na, ne = _as_number(actual), _as_number(expected)
                    if na is None or ne is None:
                        raise _EvalError(f"tolerance rule needs numbers, got {actual!r} and {expected!r}")
                    extra["delta"] = float(na) - float(ne)
                    outcome = math.isclose(float(na), float(ne), abs_tol=rule.abs_tol, rel_tol=rule.rel_tol)
        except _EvalError as exc:
            finding.errors += 1
            if len(finding.examples) < max_examples:
                ex = _row_example(idx, row, key_cols, cols)
                ex["error"] = str(exc)
                finding.examples.append(ex)
            continue

        if outcome is None:
            if rule.on_null == "skip":
                finding.skipped += 1
                continue
            outcome = rule.on_null == "pass"
        if outcome is False:
            finding.failed += 1
            if len(finding.examples) < max_examples:
                ex = _row_example(idx, row, key_cols, cols)
                ex.update(extra)
                finding.examples.append(ex)

    summary = rule.summary()
    if finding.errors:
        finding.status = "error"
        finding.message = (
            f"{rule.id}: {finding.errors} of {finding.checked} row(s) could not be evaluated ({summary})"
        )
    elif finding.failed > rule.max_failures:
        finding.status = "fail"
        lead = rule.message or summary
        allowance = f", {rule.max_failures} allowed" if rule.max_failures else ""
        finding.message = f"{rule.id}: {finding.failed} of {finding.checked} row(s) failed{allowance} - {lead}"
    else:
        finding.message = f"{rule.id}: {finding.checked} row(s) checked, {finding.failed} failed - {summary}"
    return finding


def _metric(rule: Rule, rows: Sequence[Mapping[str, Any]]) -> Any:
    metric = rule.metric
    if metric == "row_count":
        return len(rows)
    values = [blank_to_none(r.get(rule.column)) for r in rows]  # type: ignore[arg-type]
    if metric == "null_rate":
        return (sum(1 for v in values if v is None) / len(values)) if values else None
    present = [v for v in values if v is not None]
    if metric == "distinct_count":
        return len({str(v) for v in present})
    if metric == "category_share":
        if not present:
            return {}
        counts: dict[str, int] = {}
        for v in present:
            counts[str(v)] = counts.get(str(v), 0) + 1
        return {k: c / len(present) for k, c in counts.items()}
    nums = [_as_number(v) for v in present]
    if any(n is None for n in nums):
        raise _EvalError(f"drift metric {metric} needs numeric values in {rule.column}")
    nums_f = [float(n) for n in nums if n is not None]
    if not nums_f:
        return None
    if metric == "mean":
        return statistics.fmean(nums_f)
    if metric == "median":
        return statistics.median(nums_f)
    if metric == "std":
        return statistics.stdev(nums_f) if len(nums_f) > 1 else None
    if metric == "min":
        return min(nums_f)
    if metric == "max":
        return max(nums_f)
    return math.fsum(nums_f)  # sum


def _evaluate_drift_rule(
    rule: Rule,
    baseline: DatasetTable,
    candidate: DatasetTable,
    *,
    max_examples: int,
) -> RuleFinding:
    finding = RuleFinding(
        rule_id=rule.id, rule_type=rule.type, dataset=candidate.name, severity=rule.severity,
        status="pass", side="comparison", description=rule.description, pack=rule.pack,
    )

    def scoped(table: DatasetTable) -> dict[tuple[str | None, ...], list[Mapping[str, Any]]]:
        groups: dict[tuple[str | None, ...], list[Mapping[str, Any]]] = {}
        for row in table.rows:
            if rule.where is not None and _truth(rule.where.evaluate(row)) is not True:
                continue
            key = tuple(
                None if blank_to_none(row.get(b)) is None else str(row.get(b)) for b in rule.by
            )
            groups.setdefault(key, []).append(row)
        if not rule.by and not groups:
            groups[()] = []
        return groups

    try:
        b_groups, c_groups = scoped(baseline), scoped(candidate)
        keys = sorted(set(b_groups) | set(c_groups), key=lambda k: tuple((v is not None, v or "") for v in k))
        group_rows: list[dict[str, Any]] = []
        for key in keys:
            b_val = _metric(rule, b_groups.get(key, []))
            c_val = _metric(rule, c_groups.get(key, []))
            abs_change: float | None
            rel_change: float | None = None
            if rule.metric == "category_share":
                cats = set(b_val) | set(c_val)
                abs_change = max((abs(c_val.get(k, 0.0) - b_val.get(k, 0.0)) for k in cats), default=0.0)
            elif b_val is None and c_val is None:
                abs_change = 0.0
            elif b_val is None or c_val is None:
                abs_change = None  # metric available on one side only
            else:
                abs_change = abs(float(c_val) - float(b_val))
                rel_change = (abs_change / abs(float(b_val))) if b_val else (0.0 if abs_change == 0 else math.inf)
            violated = abs_change is None or (
                (rule.max_abs_change is not None and abs_change > rule.max_abs_change)
                or (rule.max_rel_change is not None and rel_change is not None and rel_change > rule.max_rel_change)
            )
            entry = {
                "group": dict(zip(rule.by, key)),
                "baseline": b_val,
                "candidate": c_val,
                "abs_change": abs_change,
                "rel_change": None if rel_change is None or math.isinf(rel_change) else rel_change,
                "violated": violated,
            }
            group_rows.append(entry)
            finding.checked += 1
            if violated:
                finding.failed += 1
                if len(finding.examples) < max_examples:
                    finding.examples.append(entry)
        finding.details = {
            "metric": rule.metric,
            "column": rule.column,
            "by": list(rule.by),
            "max_abs_change": rule.max_abs_change,
            "max_rel_change": rule.max_rel_change,
            "groups": group_rows[:50],
        }
    except _EvalError as exc:
        finding.status = "error"
        finding.errors = 1
        finding.message = f"{rule.id}: could not be evaluated - {exc}"
        return finding

    summary = rule.summary()
    if finding.failed > rule.max_failures:
        finding.status = "fail"
        lead = rule.message or summary
        finding.message = f"{rule.id}: {finding.failed} of {finding.checked} group(s) drifted - {lead}"
    else:
        finding.message = f"{rule.id}: {finding.checked} group(s) within limits - {summary}"
    return finding


def evaluate_rules(
    rules: RuleSet | RulePack | Sequence[RulePack],
    datasets: Mapping[str, DatasetTable],
    *,
    baseline: Mapping[str, DatasetTable] | None = None,
    check_baseline: bool = True,
    key_columns: Mapping[str, Sequence[str] | str] | None = None,
    max_examples: int = 5,
) -> RulesReport:
    """Evaluate rule packs against datasets (and optionally a baseline for drift rules).

    * Row rules (cross_column, conditional, tolerance) run on every targeted dataset; with
      a ``baseline`` they run on both sides (``side`` = ``baseline`` / ``candidate``)
      unless ``check_baseline`` is False.
    * Drift rules compare ``baseline`` vs ``datasets`` and are ``not_applicable`` without
      a baseline.
    * A rule naming a dataset that is not supplied is ``not_applicable``. A rule that targets
      a dataset explicitly but references missing columns is an ``error``; a rule with no
      dataset filter is ``not_applicable`` on datasets lacking its columns.
    """
    ruleset = _as_ruleset(rules)
    findings: list[RuleFinding] = []
    names = {n.upper(): n for n in datasets}
    base_names = {n.upper(): n for n in (baseline or {})}
    keys_map = {
        k.upper(): ([v] if isinstance(v, str) else list(v)) for k, v in (key_columns or {}).items()
    }

    def na(rule: Rule, dataset: str, side: str, message: str) -> RuleFinding:
        return RuleFinding(
            rule_id=rule.id, rule_type=rule.type, dataset=dataset, severity=rule.severity,
            status="not_applicable", side=side, message=f"{rule.id}: {message}",
            description=rule.description, pack=rule.pack,
        )

    for rule in ruleset.rules:
        explicit = rule.datasets is not None
        targets = list(rule.datasets) if explicit else sorted(names)
        for target in targets:
            if target not in names:
                findings.append(na(rule, target, "dataset", f"dataset {target} not provided"))
                continue
            table = datasets[names[target]]
            base_table = baseline[base_names[target]] if baseline is not None and target in base_names else None

            if rule.type == "drift":
                if base_table is None:
                    findings.append(na(rule, target, "comparison", "drift rules need a baseline dataset"))
                    continue
                missing = [c for c in rule.required_columns()
                           if c not in table.columns or c not in base_table.columns]
                if missing:
                    if explicit:
                        findings.append(RuleFinding(
                            rule_id=rule.id, rule_type=rule.type, dataset=target, severity=rule.severity,
                            status="error", side="comparison", pack=rule.pack, description=rule.description,
                            message=f"{rule.id}: column(s) {', '.join(missing)} missing in {target}",
                            details={"missing_columns": missing},
                        ))
                    else:
                        findings.append(na(rule, target, "comparison", f"column(s) {', '.join(missing)} not in {target}"))
                    continue
                findings.append(_evaluate_drift_rule(rule, base_table, table, max_examples=max_examples))
                continue

            sides: list[tuple[str, DatasetTable]] = []
            if base_table is not None and check_baseline:
                sides.append(("baseline", base_table))
            sides.append(("candidate" if baseline is not None else "dataset", table))
            for side, tbl in sides:
                missing = [c for c in rule.required_columns() if c not in tbl.columns]
                if missing:
                    if explicit:
                        findings.append(RuleFinding(
                            rule_id=rule.id, rule_type=rule.type, dataset=target, severity=rule.severity,
                            status="error", side=side, pack=rule.pack, description=rule.description,
                            message=f"{rule.id}: column(s) {', '.join(missing)} missing in {target}",
                            details={"missing_columns": missing},
                        ))
                    else:
                        findings.append(na(rule, target, side, f"column(s) {', '.join(missing)} not in {target}"))
                    continue
                key_cols = _example_key_columns(tbl, keys_map.get(target))
                finding = _evaluate_row_rule(rule, tbl, side=side, key_cols=key_cols, max_examples=max_examples)
                finding.dataset = target
                findings.append(finding)

    return RulesReport(packs=ruleset.names, findings=findings)


def merge_rules_into_contract(report: ContractReport, rules_report: RulesReport) -> ContractReport:
    """Return a copy of a ContractReport with rule violations appended as ContractIssues."""
    extra = rules_report.to_contract_issues()
    issues = list(report.issues) + extra
    summaries = {k: dict(v) for k, v in report.dataset_summaries.items()}
    for issue in extra:
        summary = summaries.get(issue.dataset)
        if summary is None:
            continue
        key = "errors" if issue.severity == "error" else ("warnings" if issue.severity == "warning" else None)
        if key:
            summary[key] = summary.get(key, 0) + 1
        summary["verdict"] = "FAIL" if summary.get("errors") else ("WARN" if summary.get("warnings") else "PASS")
    has_errors = any(i.severity == "error" for i in issues)
    has_warnings = any(i.severity == "warning" for i in issues)
    return ContractReport(
        verdict="FAIL" if has_errors else ("WARN" if has_warnings else "PASS"),
        checked_datasets=list(report.checked_datasets),
        missing_datasets=list(report.missing_datasets),
        extra_datasets=list(report.extra_datasets),
        issues=issues,
        missing_defaults=list(report.missing_defaults),
        orphan_subjects=dict(report.orphan_subjects),
        dataset_summaries=summaries,
    )


def format_rules_report(report: RulesReport, *, indent: str = "  ", show_passing: bool = False) -> str:
    """Plain-text summary of a RulesReport (violations first)."""
    counts = report.status_counts()
    packs = ", ".join(report.packs) if len(report.packs) <= 3 else f"{len(report.packs)} packs"
    lines = [
        f"{indent}rules [{report.verdict}] ({packs or 'no packs'}): "
        f"{counts['pass']} pass, {counts['fail']} fail, {counts['error']} error, "
        f"{counts['not_applicable']} not applicable"
    ]
    for f in report.findings:
        if f.is_violation or (show_passing and f.status == "pass"):
            lines.append(f"{indent}  [{f.effective_severity.upper()}] {f.dataset} ({f.side}) {f.message}")
    return "\n".join(lines)
