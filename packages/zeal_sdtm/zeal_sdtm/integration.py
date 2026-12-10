# SPDX-License-Identifier: MIT
"""Plugging zeal-sdtm into the main Zeal program.

zeal-sdtm speaks the Zeal protocol (``schema/``): block graphs version 1, the
``zeal-registry/1`` registry of its blocks, and ``zeal-status/1`` run reports. The main
program can take it in three ways:

1. **As a Python plugin** (entry point ``zeal.plugins`` -> ``zeal_sdtm.integration:manifest``):
   ``registry()`` gives the blocks to merge into Zeal's palette, ``templates()`` the canvas
   templates, ``run(graph, datasets)`` runs a graph and returns its status. All three are
   checked against the schemas.
2. **As a mounted web app**: ``wsgi_app()`` serves the canvas API (``/api/run``,
   ``/api/config``, ``/api/conformance``, ``/api/tlg``, ...) under any prefix.
3. **As a command / files**: ``python -m zeal_sdtm manifest`` prints this manifest;
   ``web/index.html`` with the ``web/`` assets is the canvas for a ``/static/`` mount, and
   ``python -m zeal_sdtm export-web`` a single-file offline canvas.

    from zeal_sdtm import integration
    m = integration.manifest()
    integration.check_all()          # {} when every payload follows the protocol
"""
from __future__ import annotations

from typing import Any

from . import __version__, blocks, fixtures, graph, protocol, runner

PLUGIN_ID = "zeal-sdtm"
STATUS_SCHEMA = "zeal-status/1"
GRAPH_VERSION = 1


def registry() -> dict[str, Any]:
    """The block registry (``zeal-registry/1``), checked against the schema."""
    return protocol.check(blocks.registry_client(), "zeal-registry")


def templates() -> list[dict[str, Any]]:
    """The canvas templates; each ``graph`` is checked against ``zeal-graph``."""
    out = graph.templates_catalog()
    for t in out:
        protocol.check(t["graph"], "zeal-graph")
    return out


def run(g: dict[str, Any], datasets: dict[str, Any] | None = None, *, rev: int = 0) -> dict[str, Any]:
    """Run a block graph (default data: the bundled raw EDC and SDTM) and return its ``zeal-status/1`` report."""
    protocol.check(g, "zeal-graph")
    if datasets is None:
        datasets = {**fixtures.read_sdtm_fixtures(), **fixtures.read_raw_edc_fixtures()}
    return protocol.check(runner.run(g, datasets, rev=rev).status, "zeal-status")


def wsgi_app(**kwargs: Any) -> Any:
    """The canvas API as a WSGI application (see ``zeal_sdtm.server.wsgi_app``)."""
    from .server import wsgi_app as _app

    return _app(**kwargs)


def manifest() -> dict[str, Any]:
    """What the plugin provides and how to call it."""
    from .server import STUDY_TEMPLATE, VIEWS

    reg = blocks.registry_client()
    return {
        "id": PLUGIN_ID,
        "name": "Zeal SDTM",
        "version": __version__,
        "description": "Raw EDC -> SDTM (19 domains + SUPPDM) -> ADaM (ADSL, ADAE) -> tables (TLG), with "
                       "SDTM conformance checks, and every pipeline as Python, R and SAS.",
        "runtime": "python",
        "protocol": {
            "graph": GRAPH_VERSION,
            "registry": blocks.SCHEMA_VERSION,
            "status": STATUS_SCHEMA,
            "schemas": [f"schema/{n}.schema.json" for n in protocol.SCHEMAS],
        },
        "entry_points": {
            "manifest": "zeal_sdtm.integration:manifest",
            "registry": "zeal_sdtm.integration:registry",
            "templates": "zeal_sdtm.integration:templates",
            "run": "zeal_sdtm.integration:run",
            "wsgi": "zeal_sdtm.integration:wsgi_app",
        },
        "categories": [c["id"] for c in reg["categories"]],
        "blocks": [b["fn"] for b in reg["blocks"]],
        "datasets": sorted(reg["datasets"]),
        "templates": [{"id": t["id"], "category": t["category"], "title": t["title"], "type": t["graph"].get("type")}
                      for t in graph.templates_catalog()],
        "study_template": STUDY_TEMPLATE,
        "http": {
            "GET": ["/", "/api/config", *(v["path"] for v in VIEWS), "/api/manifest", "/web/<asset>", "/static/<asset>"],
            "POST": ["/api/run", "/api/export"],
        },
        "web": {"index": "index.html", "static_index": "web/index.html", "assets": "web/",
                "offline": "python -m zeal_sdtm export-web --output <file>.html"},
        "cli": "python -m zeal_sdtm",
    }


def check_all(run_templates: bool = True) -> dict[str, list[str]]:
    """Protocol problems of every payload: registry, each template graph, and (optionally) each template's
    run status on the bundled data. Empty when everything follows the schemas."""
    problems: dict[str, list[str]] = {}
    p = protocol.validate(blocks.registry_client(), "zeal-registry")
    if p:
        problems["registry"] = p
    data = None
    for t in graph.templates_catalog():
        p = protocol.validate(t["graph"], "zeal-graph")
        if p:
            problems[f"template {t['id']}"] = p
        if run_templates:
            if data is None:
                data = {**fixtures.read_sdtm_fixtures(), **fixtures.read_raw_edc_fixtures()}
            p = protocol.validate(runner.run(t["graph"], data).status, "zeal-status")
            if p:
                problems[f"status {t['id']}"] = p
    return problems
