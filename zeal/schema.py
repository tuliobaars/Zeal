# SPDX-License-Identifier: MIT
"""Validate against Zeal's JSON Schemas (schema/*.schema.json)."""
import functools
import json

import jsonschema
from referencing import Registry, Resource

from .paths import SCHEMA

NAMES = ("zeal-block", "zeal-registry", "zeal-graph", "zeal-status")


@functools.lru_cache(maxsize=1)
def _registry():
    res = []
    for n in NAMES:
        doc = json.loads((SCHEMA / f"{n}.schema.json").read_text())
        r = Resource.from_contents(doc)
        res += [(doc["$id"], r), (f"{n}.schema.json", r)]
    return Registry().with_resources(res)


def validator(name: str):
    doc = json.loads((SCHEMA / f"{name}.schema.json").read_text())
    return jsonschema.Draft202012Validator(doc, registry=_registry())


def errors(name: str, instance) -> list[str]:
    """Every problem, as 'path: message' (empty: valid)."""
    v = validator(name)
    return [f"{'/'.join(map(str, e.absolute_path)) or '(root)'}: {e.message}" for e in sorted(v.iter_errors(instance), key=lambda e: list(map(str, e.absolute_path)))]
