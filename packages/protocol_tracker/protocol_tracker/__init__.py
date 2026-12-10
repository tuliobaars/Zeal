# SPDX-License-Identifier: MIT
"""Zeal Protocol & Deliverable Tracker (v1).

Offline SQLite-backed (optionally PostgreSQL 16) clinical trial study, TLG catalog, deliverable workflow,
and specification metadata tracker built with pure Python 3.11+ stdlib.
"""
from __future__ import annotations

from . import (
    catalog,
    db,
    deliverables,
    exporter,
    models,
    protocol_diff,
    protocol_import,
    protocol_parser,
    protocol_versions,
    seed,
    server,
    specs,
    storage,
    studies,
    synthetic,
)
from .db import TrackerDatabase
from .models import (
    AuditEvent,
    CatalogTemplate,
    ConflictError,
    Deliverable,
    DeliverableSpec,
    Milestone,
    NotFoundError,
    SpecValidationIssue,
    SpecValidationReport,
    StorageBackendError,
    Study,
    StudyArm,
    TrackerError,
    ValidationError,
)

__version__ = "1.0.0"

__all__ = [
    "__version__",
    "AuditEvent",
    "CatalogTemplate",
    "ConflictError",
    "Deliverable",
    "DeliverableSpec",
    "Milestone",
    "NotFoundError",
    "SpecValidationIssue",
    "SpecValidationReport",
    "StorageBackendError",
    "Study",
    "StudyArm",
    "TrackerDatabase",
    "TrackerError",
    "ValidationError",
    "catalog",
    "db",
    "deliverables",
    "exporter",
    "models",
    "protocol_diff",
    "protocol_import",
    "protocol_parser",
    "protocol_versions",
    "seed",
    "server",
    "specs",
    "storage",
    "studies",
    "synthetic",
]
