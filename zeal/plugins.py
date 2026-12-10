# SPDX-License-Identifier: MIT
"""Unified plugin host for the Zeal Suite modules:

- ``/sdtm``      -> ``zeal_sdtm`` (Raw EDC -> 19 SDTM domains, conformance, R/SAS codegen)
- ``/diff``      -> ``diff_workbench`` (ADaM parity, contracts, rules, drift, Lumen stories)
- ``/protocols`` -> ``protocol_tracker`` (Protocols, TLG catalog, deliverable QC tracker with Zeal SSO)

Each sub-application is initialized lazily on first access so ``python -m zeal serve``
keeps its fast cold-start time, and all three share Zeal's HTTP port, single sign-on
session gate, light/dark theme, and live cross-module bridges.
"""
from __future__ import annotations

import hashlib
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .paths import ensure_suite_paths

ensure_suite_paths()

PLUGINS: dict[str, dict[str, str]] = {
    "sdtm": {
        "id": "sdtm",
        "title": "SDTM Studio",
        "mount": "/sdtm",
        "internal": "/_plugins/sdtm",
        "description": "Raw EDC to 19 SDTM domains, conformance rules, and R/SAS codegen",
    },
    "diff": {
        "id": "diff",
        "title": "Diff Workbench",
        "mount": "/diff",
        "internal": "/_plugins/diff",
        "description": "ADaM dataset parity, contract validation, rules, and data-cut drift",
    },
    "protocols": {
        "id": "protocols",
        "title": "Protocols & QC",
        "mount": "/protocols",
        "internal": "/_plugins/protocols",
        "description": "Clinical trial protocols, TLG catalog, specs, and deliverable QC sign-off",
    },
}

ZEAL_ACTIVE_QC_STUDY_ID = "zeal-active-qc"


def _active_qc_study_meta(z: Any) -> dict[str, Any]:
    label = getattr(getattr(z, "app", None), "label", "Zeal study")
    return {
        "id": ZEAL_ACTIVE_QC_STUDY_ID,
        "title": f"Active Zeal Study: {label} (Production ADaM vs. Independent QC)",
        "kind": "compare",
        "source": "bundled",
        "description": (
            "Live parity check comparing Zeal's active production ADSL, ADAE, and ADLB "
            "derivations against Zeal's independent stdlib QC implementation."
        ),
        "baseline": "zeal://active/production",
        "candidate": "zeal://active/independent-qc",
        "dataset": None,
        "keys": [],
        "key_map": {
            "ADSL": ["USUBJID"],
            "ADAE": ["USUBJID", "AESEQ"],
            "ADLB": ["USUBJID", "PARAMCD", "LBSEQ"],
        },
        "tolerances": {},
        "rules": [],
        "cuts": [],
        "cut_labels": [],
        "thresholds": None,
        "folder": None,
    }


def _rows_to_dataset_table(name: str, rows_by_key: dict[str, dict[str, Any]], columns: list[str]) -> Any:
    from diff_workbench.models import DatasetTable

    rows = [dict(r) for r in rows_by_key.values()]
    seen = list(columns)
    for r in rows:
        for k in r:
            if k not in seen:
                seen.append(k)
    return DatasetTable(name=name, columns=seen, rows=rows)


def compare_zeal_qc(z: Any, request: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compare active Zeal production ADaM datasets against Zeal's independent QC derivations."""
    from diff_workbench.parity import run_bundle_parity
    from diff_workbench.report import build_report_payload
    from diff_workbench.server import DEFAULT_APP_SETTINGS, _version
    from . import adam, fixtures, graph, pipelines, qc

    req = request or {}
    t0 = time.perf_counter()

    # Determine SDTM folder to feed both Zeal's production ADaM pipelines and independent QC.
    sdtm_dir = Path(z.sdtm_dir)
    tmp_dir: Path | None = None
    if z.sdtm and z.key is not None:
        tmp_dir = Path(tempfile.mkdtemp(prefix="zeal-qc-sdtm-"))
        for dom, df in z.sdtm.items():
            df.to_csv(tmp_dir / f"{dom.lower()}.csv", index=False)
        sdtm_dir = tmp_dir
        sd = dict(z.sdtm)
    else:
        sd = fixtures.read_sdtm(sdtm_dir)

    try:
        g = pipelines.study_graph()
        res = graph.run(g, sd)
        ids = {n["name"]: n["id"] for n in g["nodes"] if n.get("name")}
        prod_adsl = res.values.get(ids.get("adsl"))
        prod_adae = res.values.get(ids.get("adae"))

        q_adsl = qc.qc_adsl(sdtm_dir)
        prod_bundle: dict[str, Any] = {}
        qc_bundle: dict[str, Any] = {}
        key_columns: dict[str, Any] = {}

        if prod_adsl is not None:
            s_adsl = adam.spec_of("ADSL")
            cols = [v["name"] for v in s_adsl["variables"]]
            prod_bundle["ADSL"] = _rows_to_dataset_table("ADSL", qc.normalize_prod(prod_adsl, s_adsl), cols)
            qc_bundle["ADSL"] = _rows_to_dataset_table("ADSL", q_adsl, cols)
            key_columns["ADSL"] = ("USUBJID",)

        if prod_adae is not None and (sdtm_dir / "ae.csv").is_file():
            s_adae = adam.spec_of("ADAE")
            cols = [v["name"] for v in s_adae["variables"]]
            prod_bundle["ADAE"] = _rows_to_dataset_table(
                "ADAE", qc.normalize_prod(prod_adae, s_adae, key=("USUBJID", "AESEQ")), cols
            )
            qc_bundle["ADAE"] = _rows_to_dataset_table("ADAE", qc.qc_adae(sdtm_dir, q_adsl), cols)
            key_columns["ADAE"] = ("USUBJID", "AESEQ")

        if prod_adsl is not None and "LB" in sd and (sdtm_dir / "lb.csv").is_file():
            lab = graph.run(pipelines.adlb_graph(), dict(sd, ADSL=prod_adsl))
            if lab.result is not None:
                s_adlb = adam.spec_of("ADLB")
                cols = [v["name"] for v in s_adlb["variables"]]
                prod_bundle["ADLB"] = _rows_to_dataset_table(
                    "ADLB", qc.normalize_prod(lab.result, s_adlb, key=("USUBJID", "PARAMCD", "LBSEQ")), cols
                )
                qc_bundle["ADLB"] = _rows_to_dataset_table("ADLB", qc.qc_adlb(sdtm_dir, q_adsl), cols)
                key_columns["ADLB"] = ("USUBJID", "PARAMCD", "LBSEQ")
    finally:
        if tmp_dir is not None:
            import shutil

            shutil.rmtree(tmp_dir, ignore_errors=True)

    settings = dict(DEFAULT_APP_SETTINGS)
    settings.update(req.get("settings") or {})
    report = run_bundle_parity(
        prod_bundle,
        qc_bundle,
        key_columns=key_columns,
        abs_tol=float(settings.get("abs_tol", 1e-6)),
        rel_tol=float(settings.get("rel_tol", 1e-9)),
        normalize=bool(settings.get("normalize", True)),
        validate_contracts=bool(settings.get("contracts", True)),
    )
    label = getattr(getattr(z, "app", None), "label", "Zeal study")
    payload = build_report_payload(report, title=req.get("title") or f"{label}: Production ADaM vs. Independent QC")
    payload["metadata"] = {
        **payload.get("metadata", {}),
        "mode": "compare",
        "study": ZEAL_ACTIVE_QC_STUDY_ID,
        "sources": {
            "baseline": f"Zeal Production ADaM ({label})",
            "candidate": "Zeal Independent QC (stdlib)",
            "dataset": None,
            "baseline_kind": "zeal-live",
            "candidate_kind": "zeal-qc",
        },
        "settings": settings,
        "rule_packs": [],
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "engine_version": _version(),
    }
    return payload


def _table_to_dataframe(table: Any):
    import pandas as pd

    cols = list(table.columns)
    raw_rows = table.rows() if callable(table.rows) else table.rows
    rows = [{c: row.get(c) for c in cols} for row in raw_rows]
    return pd.DataFrame(rows, columns=cols)


def load_sdtm_into_host(H: Any, sdtm_state: Any, domains: list[str] | None = None) -> dict[str, Any]:
    """Export mapped SDTM domains from SDTM Studio, derive ADaM via Zeal, and register a Host data key."""
    from . import adam, data_source, graph, pipelines

    available = dict(getattr(sdtm_state, "mapped_sdtm", None) or {})
    if not available:
        available = {k: v for k, v in (getattr(sdtm_state, "datasets", None) or {}).items() if not k.startswith("RAW_")}
    if domains:
        wanted = {d.upper() for d in domains}
        selected = {k.upper(): v for k, v in available.items() if k.upper() in wanted}
    else:
        selected = {k.upper(): v for k, v in available.items()}
    if "DM" not in selected:
        raise ValueError("No mapped DM domain is available in SDTM Studio.")

    sdtm_dfs = {k: _table_to_dataframe(v) for k, v in selected.items()}
    # Run Zeal's production ADaM pipelines on the mapped SDTM tables so every Zeal page works.
    g = pipelines.study_graph()
    res = graph.run(g, sdtm_dfs)
    ids = {n["name"]: n["id"] for n in g["nodes"] if n.get("name")}
    adsl = res.values.get(ids.get("adsl"))
    adae = res.values.get(ids.get("adae"))
    bridge_notes: list[str] = []
    if adsl is not None and adae is None and "AE" in sdtm_dfs and "USUBJID" in adsl.columns:
        # Raw EDC fixtures can include screen-failure AEs without TRT01A; retry ADAE on randomized/treated subjects.
        valid_ids = set(adsl.loc[adsl["TRT01A"].notna(), "USUBJID"]) if "TRT01A" in adsl.columns else set(adsl["USUBJID"])
        ae_filtered = sdtm_dfs["AE"][sdtm_dfs["AE"]["USUBJID"].isin(valid_ids)].copy()
        dropped = int(len(sdtm_dfs["AE"]) - len(ae_filtered))
        if dropped > 0:
            res2 = graph.run(g, dict(sdtm_dfs, AE=ae_filtered))
            adae = res2.values.get(ids.get("adae"))
            if adae is not None:
                bridge_notes.append(f"Excluded {dropped} screen-failure AE record(s) without treatment assignment.")
    if adsl is None or adae is None:
        errs = {nid: info.get("error") for nid, info in res.status["nodes"].items() if info.get("state") == "error"}
        raise ValueError(f"Could not derive ADSL/ADAE from the mapped SDTM domains: {errs}")

    adams_out = {"ADSL": (adsl, adam.spec_of("ADSL")), "ADAE": (adae, adam.spec_of("ADAE"))}
    if "LB" in sdtm_dfs:
        lab = graph.run(pipelines.adlb_graph(), dict(sdtm_dfs, ADSL=adsl))
        if lab.result is not None:
            adlb_df = lab.result.copy()
            for col in ("WGRLOVFL", "WGRLOFL", "WGRHIVFL", "WGRHIFL"):
                if col not in adlb_df.columns:
                    adlb_df[col] = ""
            adams_out["ADLB"] = (adlb_df, adam.spec_of("ADLB"))

    # Persist into a deterministic folder under Zeal's upload_root so Host.choose("folder", ...) loads cleanly.
    sig = hashlib.sha256(
        "|".join(f"{k}:{len(df)}:{list(df.columns)}" for k, df in sorted(sdtm_dfs.items())).encode("utf-8")
    ).hexdigest()[:12]
    folder = data_source.upload_root() / f"sdtm-studio-{sig}"
    folder.mkdir(parents=True, exist_ok=True)
    for dom, df in sdtm_dfs.items():
        df.to_csv(folder / f"{dom.lower()}.csv", index=False)
    for name, (df, spec) in adams_out.items():
        out = df.copy()
        for v in spec["variables"]:
            if v["name"] in out.columns and v["type"] == "date":
                out[v["name"]] = out[v["name"]].dt.strftime("%Y-%m-%d")
            elif v["name"] in out.columns and v["type"] == "datetime":
                out[v["name"]] = out[v["name"]].dt.strftime("%Y-%m-%dT%H:%M:%S")
        out.to_csv(folder / f"{name.lower()}.csv", index=False)

    chosen = H.choose("folder", {"dir": str(folder)})
    key = chosen["key"]
    return {
        "ok": True,
        "key": key,
        "label": chosen.get("label") or f"SDTM Studio ({sig})",
        "domains": sorted(sdtm_dfs.keys()),
        "adams": sorted(adams_out.keys()),
        "subjects": int(len(adsl)),
        "notes": bridge_notes,
        "url": f"/canvas?data={key}",
        "board_url": f"/board?data={key}",
    }


class SuiteManager:
    """Lazy, thread-safe manager holding the 3 mounted WSGI plugin applications for a Zeal Host."""

    def __init__(self, host_obj: Any):
        self.host = host_obj
        self._lock = threading.Lock()
        self._sdtm_state: Any = None
        self._sdtm_app: Any = None
        self._diff_app: Any = None
        self._proto_app: Any = None
        self._proto_db_path: Path | None = None

    def sdtm_state(self) -> Any:
        with self._lock:
            if self._sdtm_state is None:
                from zeal_sdtm.server import RuntimeState

                self._sdtm_state = RuntimeState()
            return self._sdtm_state

    def sdtm_app(self) -> Any:
        with self._lock:
            if self._sdtm_app is None:
                from zeal_sdtm.server import RuntimeState, wsgi_app

                if self._sdtm_state is None:
                    self._sdtm_state = RuntimeState()
                self._sdtm_app = wsgi_app(self._sdtm_state)
            return self._sdtm_app

    def diff_app(self) -> Any:
        with self._lock:
            if self._diff_app is None:
                from diff_workbench.server import wsgi_app

                def extra_studies(environ: dict[str, Any]) -> list[dict[str, Any]]:
                    z = environ.get("zeal.active") or self.host.default
                    return [_active_qc_study_meta(z)]

                def on_compare_study(req: dict[str, Any], environ: dict[str, Any]) -> dict[str, Any] | None:
                    if req.get("study") == ZEAL_ACTIVE_QC_STUDY_ID or req.get("baseline") == "zeal://active/production":
                        z = environ.get("zeal.active") or self.host.default
                        return compare_zeal_qc(z, req)
                    return None

                self._diff_app = wsgi_app(extra_studies=extra_studies, on_compare_study=on_compare_study)
            return self._diff_app

    def protocols_app(self) -> Any:
        from . import accounts

        db_path = accounts.state_dir() / "protocol_tracker.db"
        with self._lock:
            # Re-bind cleanly if ZEAL_STATE_DIR changed (e.g. in tests).
            if self._proto_app is None or self._proto_db_path != db_path:
                from protocol_tracker import zeal_plugin

                def get_user(environ: dict[str, Any]) -> str | None:
                    u = environ.get("zeal.user")
                    if isinstance(u, dict) and u.get("username"):
                        return str(u["username"])
                    s = accounts.store()
                    if accounts.count(s) == 0:
                        return "local"
                    return None

                def get_roles(username: str) -> list[str]:
                    s = accounts.store()
                    if accounts.count(s) == 0 and username == "local":
                        return ["admin"]
                    rows = s.q("SELECT role FROM users WHERE username = ? COLLATE NOCASE", (username,))
                    if rows:
                        return [str(rows[0]["role"])]
                    return ["viewer"]

                self._proto_app = zeal_plugin.create_zeal_app(
                    db_path,
                    get_user=get_user,
                    get_roles=get_roles,
                    embed=True,
                )
                self._proto_db_path = db_path
            return self._proto_app

    def get(self, name: str) -> Any:
        if name == "sdtm":
            return self.sdtm_app()
        if name == "diff":
            return self.diff_app()
        if name == "protocols":
            return self.protocols_app()
        raise KeyError(f"Unknown Zeal plugin: {name!r}")
