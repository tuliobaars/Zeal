# SPDX-License-Identifier: MIT
"""The Zeal protocol: JSON Schemas of the block graph, registry, block and run status, and a
standard-library validator for them.

The schemas live in ``schema/`` (``zeal-graph``, ``zeal-registry``, ``zeal-block``,
``zeal-status``). They are what the main Zeal program exchanges with its canvas; every
payload this package produces (templates, registry, run status) is checked against them, so
the blocks, templates and runtime can be loaded into Zeal as they are.

The validator covers the JSON Schema (2020-12) keywords the schemas use: ``type``, ``enum``,
``const``, ``required``, ``properties``, ``additionalProperties``, ``items``, ``prefixItems``,
``minItems`` / ``maxItems``, ``minLength``, ``pattern``, ``allOf`` / ``anyOf`` / ``oneOf``,
``if`` / ``then`` / ``else``, and ``$ref`` (``#/$defs/...`` and the other schema files).

    from zeal_sdtm import protocol
    protocol.validate(graph, "zeal-graph")        # -> list of problems, [] when valid
    protocol.check(registry, "zeal-registry")     # raises ProtocolError when not valid
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

SCHEMA_DIR = Path(__file__).resolve().parent / "schema"
if not SCHEMA_DIR.is_dir():  # running from a source checkout: the schemas are in the project root
    SCHEMA_DIR = Path(__file__).resolve().parent.parent / "schema"

SCHEMAS = ("zeal-graph", "zeal-registry", "zeal-block", "zeal-status")


class ProtocolError(ValueError):
    """A payload does not follow the Zeal protocol."""


@lru_cache(maxsize=None)
def schema(name: str) -> dict[str, Any]:
    """A schema by name (``zeal-graph`` or ``zeal-graph.schema.json``)."""
    stem = name.removesuffix(".json").removesuffix(".schema")
    path = SCHEMA_DIR / f"{stem}.schema.json"
    if not path.is_file():
        raise ProtocolError(f"unknown schema {name!r} (have {', '.join(SCHEMAS)})")
    return json.loads(path.read_text(encoding="utf-8"))


_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def _resolve(ref: str, root: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    doc, _, frag = ref.partition("#")
    base = schema(doc) if doc else root
    node: Any = base
    for part in [p for p in frag.split("/") if p]:
        node = node[part]
    return node, base


def _errors(v: Any, s: Any, root: dict[str, Any], path: str) -> list[str]:
    if s is True or s == {}:
        return []
    if s is False:
        return [f"{path}: not allowed"]
    out: list[str] = []
    if "$ref" in s:
        target, base = _resolve(s["$ref"], root)
        out += _errors(v, target, base, path)
    if "type" in s:
        types = s["type"] if isinstance(s["type"], list) else [s["type"]]
        if not any(_TYPES[t](v) for t in types):
            return out + [f"{path}: expected {' or '.join(types)}, got {type(v).__name__}"]
    if "const" in s and v != s["const"]:
        out.append(f"{path}: must be {s['const']!r}, not {v!r}")
    if "enum" in s and v not in s["enum"]:
        out.append(f"{path}: {v!r} is not one of {s['enum']}")
    if isinstance(v, str):
        if "minLength" in s and len(v) < s["minLength"]:
            out.append(f"{path}: shorter than {s['minLength']}")
        if "pattern" in s and not re.search(s["pattern"], v):
            out.append(f"{path}: {v!r} does not match {s['pattern']}")
    if isinstance(v, list):
        if "minItems" in s and len(v) < s["minItems"]:
            out.append(f"{path}: fewer than {s['minItems']} items")
        if "maxItems" in s and len(v) > s["maxItems"]:
            out.append(f"{path}: more than {s['maxItems']} items")
        prefix = s.get("prefixItems", [])
        for i, (item, sub) in enumerate(zip(v, prefix)):
            out += _errors(item, sub, root, f"{path}[{i}]")
        if "items" in s:
            for i, item in enumerate(v[len(prefix):], len(prefix)):
                out += _errors(item, s["items"], root, f"{path}[{i}]")
    if isinstance(v, dict):
        for k in s.get("required", []):
            if k not in v:
                out.append(f"{path}: missing {k!r}")
        props = s.get("properties", {})
        for k, item in v.items():
            if k in props:
                out += _errors(item, props[k], root, f"{path}.{k}")
            elif "additionalProperties" in s:
                ap = s["additionalProperties"]
                if ap is False:
                    out.append(f"{path}: unexpected key {k!r}")
                elif isinstance(ap, dict):
                    out += _errors(item, ap, root, f"{path}.{k}")
    for sub in s.get("allOf", []):
        out += _errors(v, sub, root, path)
    if "anyOf" in s and not any(not _errors(v, sub, root, path) for sub in s["anyOf"]):
        out.append(f"{path}: matches none of anyOf")
    if "oneOf" in s:
        n = sum(1 for sub in s["oneOf"] if not _errors(v, sub, root, path))
        if n != 1:
            out.append(f"{path}: matches {n} of oneOf (exactly one needed)")
    if "if" in s:
        branch = s.get("then") if not _errors(v, s["if"], root, path) else s.get("else")
        if branch is not None:
            out += _errors(v, branch, root, path)
    return out


def validate(instance: Any, name: str) -> list[str]:
    """Problems of ``instance`` against the schema ``name``; ``[]`` when it is valid."""
    s = schema(name)
    return _errors(instance, s, s, "$")


def check(instance: Any, name: str) -> Any:
    """Return ``instance`` when valid against ``name``; raise ``ProtocolError`` listing the problems."""
    problems = validate(instance, name)
    if problems:
        more = f" (+{len(problems) - 10} more)" if len(problems) > 10 else ""
        raise ProtocolError(f"not a valid {name}: " + "; ".join(problems[:10]) + more)
    return instance
