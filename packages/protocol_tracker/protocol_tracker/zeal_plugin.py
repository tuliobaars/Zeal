# SPDX-License-Identifier: MIT
"""Integration surface for the main Zeal program.

The tracker already shares Zeal's design language: the same generated tokens
(``zeal_tokens.css`` from ``python -m zeal theme``), the same ``data-zl-theme`` attribute and
``zeal:theme`` local-storage key (so dark mode follows Zeal), and Zeal's team role names.
This module packages the remaining pieces so Zeal can host the tracker in-process:

* :data:`PLUGIN` - a descriptor (id, title, mount path, nav entry, roles, role map), also
  published as the ``zeal.plugins`` entry point ``protocol_tracker``. The entry-point group
  name is a proposal: wire it to whatever discovery mechanism Zeal uses.
* :func:`create_zeal_app` - the embedded WSGI app: Zeal's authenticated user is trusted
  in-process (single sign-on), Zeal roles are mapped onto tracker roles on first sight,
  and the UI runs in embed mode (Zeal provides the header, theme and login).
* :func:`subscribe` - committed tracker events (status changes, QC signatures, impact flags,
  ...) for Zeal notifications or its own audit trail.

Minimal host wiring (framework-neutral; ``zeal_session_user`` / ``zeal_roles_of`` are Zeal's)::

    from protocol_tracker import zeal_plugin
    tracker = zeal_plugin.create_zeal_app(
        "protocol_tracker.db",
        get_user=lambda environ: zeal_session_user(environ),
        get_roles=lambda username: zeal_roles_of(username),     # e.g. ["programmer"]
    )
    # mount `tracker` at zeal_plugin.PLUGIN["mount"] and add PLUGIN["nav"] to Zeal's navigation
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Iterable

from . import __version__
from .auth import ROLES, ZEAL_ROLE_MAP, map_roles
from .db import TrackerDatabase
from .wsgi import Environ, create_app

PLUGIN: dict[str, Any] = {
    "id": "protocol-tracker",
    "title": "Protocols & QC",
    "version": __version__,
    "mount": "/protocols",
    "nav": {"label": "Protocols & QC", "href": "/protocols/", "icon": "Z"},
    "roles": list(ROLES),
    "role_map": {k: list(v) for k, v in ZEAL_ROLE_MAP.items()},
    "theme": {"tokens": "zeal_tokens.css", "attribute": "data-zl-theme", "storage_key": "zeal:theme"},
    "factory": "protocol_tracker.zeal_plugin:create_zeal_app",
    "events": "protocol_tracker.zeal_plugin:subscribe",
}


def plugin() -> dict[str, Any]:
    """Entry-point target (``zeal.plugins``): returns the plugin descriptor."""
    return dict(PLUGIN)


def create_zeal_app(
    db: TrackerDatabase | str | Path,
    *,
    get_user: Callable[[Environ], str | None],
    get_roles: Callable[[str], Iterable[str]] | None = None,
    role_map: dict[str, tuple[str, ...]] | None = None,
    embed: bool = True,
    **db_options: Any,
) -> Callable[..., Iterable[bytes]]:
    """WSGI app for mounting inside Zeal, with Zeal's login as the single sign-on.

    ``get_user(environ)`` returns Zeal's authenticated username (or None -> 401).
    ``get_roles(username)`` returns Zeal roles; users are provisioned on first request
    with :func:`map_roles` (admin/lead -> lead, programmer -> programmer, viewer -> viewer).
    Without ``get_roles`` only users that already exist in the tracker are accepted.
    """
    database = db if isinstance(db, TrackerDatabase) else TrackerDatabase(db, **db_options)

    def provision(username: str) -> list[str]:
        return map_roles(get_roles(username), role_map) if get_roles else []

    return create_app(database, identity=get_user, provision=provision if get_roles else None, embed=embed)


def subscribe(db: TrackerDatabase, listener: Callable[[dict[str, Any]], None]) -> Callable[[], None]:
    """Receive committed tracker events (see :meth:`TrackerDatabase.subscribe`)."""
    return db.subscribe(listener)
