# SPDX-License-Identifier: MIT
"""Command-line interface for zeal-diff-workbench (pure Python stdlib)."""
from __future__ import annotations

import argparse
import contextlib
import csv
import html
import io
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Any, Callable, Sequence

from .contract import validate_adam, validate_table
from .diff_engine import DiffEngineError, NullPolicy
from .domains import HOME_DOMAINS, RULES_DIR, generate_study_scenario, resolve_domains
from .drift import (
    DriftError,
    export_drift_report,
    format_drift_report,
    load_drift_config,
    profile_cuts,
)
from .fixtures import CUT_DATES, CUT_SCENARIO_ALERTS, bundled_sdtm_dir, generate_synthetic_cuts
from .ingest import (
    IngestError,
    ingest_folder,
    read_dataset,
    write_dataset_csv,
    write_dataset_json,
    write_dataset_xpt,
)
from .parity import (
    derive_qc_adsl,
    infer_default_key,
    format_diff_report,
    format_parity_report,
    run_bundle_parity,
    run_parity_check,
)
from .preprocess import preprocess_adsl, preprocess_adae, preprocess_advs, preprocess_adqs, preprocess_adaette, preprocess_adcm, normalize_table
from .models import ColumnTolerance
from .report import export_html, export_json, export_markdown
from .rules import RuleSet, evaluate_rules, format_rules_report, load_rule_packs, merge_rules_into_contract
from .workbench import (
    check_parity_report,
    check_validation_report,
    domain_tolerance_flags,
    PROJECT_ROOT,
    key_map_argument,
    make_server,
    quickstart_expectations,
    run_study_parity,
    study_rules,
    write_web_samples,
)
from .specs import load_schema_file, schema_from_adam_spec
from .bundles import input_kind, load_bundle
from .lumen import LUMEN_KEYS, LumenError, data_fingerprint, read_lumen_story, story_summary
from .report import build_report_payload


def _parse_key_spec(raw: str, *, separators: str = ",+") -> str | tuple[str, ...]:
    """Parse ``USUBJID`` or ``USUBJID,PARAMCD,AVISIT`` / ``USUBJID+PARAMCD+AVISIT``."""
    cols = [c.strip() for c in re.split(f"[{re.escape(separators)}]", raw)]
    if not cols or any(not c for c in cols):
        raise ValueError(f"Invalid key specification {raw!r}; expected COL or COL1,COL2,...")
    return cols[0] if len(cols) == 1 else tuple(cols)


def _parse_key_map(raw: str | None) -> dict[str, str | tuple[str, ...]]:
    """Parse ``ADSL=USUBJID,ADLB=USUBJID+PARAMCD+AVISIT`` (``+`` joins composite keys)."""
    out: dict[str, str | tuple[str, ...]] = {}
    if not raw:
        return out
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            raise ValueError(f"Invalid --key-map entry {part!r}; expected DATASET=COLUMN[+COLUMN...]")
        ds, col = part.split("=", 1)
        out[ds.strip().upper()] = _parse_key_spec(col, separators="+")
    return out


_DATASET_QUALIFIER_RE = re.compile(r"^([A-Z][A-Z0-9_]*)\.(.+)$")


def _split_dataset_tolerances(
    tols: dict[str, ColumnTolerance],
) -> tuple[dict[str, ColumnTolerance], dict[str, dict[str, ColumnTolerance]]]:
    """Split ``{"AVAL": t, "ADTTE.AVAL": t2}`` into global and per-dataset tolerances."""
    global_tols: dict[str, ColumnTolerance] = {}
    per_ds: dict[str, dict[str, ColumnTolerance]] = {}
    for col, tol in tols.items():
        m = _DATASET_QUALIFIER_RE.match(col)
        if m:
            per_ds.setdefault(m.group(1), {})[m.group(2)] = tol
        else:
            global_tols[col] = tol
    return global_tols, per_ds


def _parse_col_tols(entries: Sequence[str] | None) -> dict[str, ColumnTolerance]:
    """Parse repeated ``--col-tol [DATASET.]COLUMN:abs=X[,rel=Y]`` options into ColumnTolerance specs."""
    out: dict[str, ColumnTolerance] = {}
    for entry in entries or ():
        column, sep, body = entry.partition(":")
        column = column.strip()
        if not sep or not column or not body.strip():
            raise ValueError(
                f"Invalid --col-tol {entry!r}; expected COLUMN:abs=X, COLUMN:rel=Y or COLUMN:abs=X,rel=Y"
            )
        values: dict[str, float] = {}
        for item in body.split(","):
            name, eq, num = item.partition("=")
            name = name.strip().lower()
            if not eq or name not in ("abs", "rel"):
                raise ValueError(f"Invalid --col-tol component {item!r} in {entry!r}; use abs=X or rel=Y")
            if name in values:
                raise ValueError(f"Duplicate {name!r} in --col-tol {entry!r}")
            try:
                values[name] = float(num)
            except ValueError:
                raise ValueError(f"Invalid number {num.strip()!r} in --col-tol {entry!r}") from None
        if column in out:
            raise ValueError(f"--col-tol given more than once for column {column!r}")
        try:
            out[column] = ColumnTolerance(abs_tol=values.get("abs"), rel_tol=values.get("rel"))
        except ValueError as exc:
            raise ValueError(f"Invalid --col-tol for column {column!r}: {exc}") from None
    return out


def _load_rules(paths: Sequence[str] | None) -> RuleSet | None:
    """Rule packs from files / folders or built-in names (``--rules lumen``, ``--rules synthetic``)."""
    return load_rule_packs([resolve_rule_path(p) for p in paths]) if paths else None


def _write_json(args: argparse.Namespace, payload: Any) -> None:
    """Write a JSON payload to ``--json PATH``; ``--json -`` writes it to standard output."""
    text = json.dumps(payload, indent=2, default=str) + "\n"
    if args.json == "-":
        stream = getattr(args, "_json_stream", None) or sys.stdout
        stream.write(text)
        stream.flush()
        return
    target = Path(args.json)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text, encoding="utf-8")
    print(f"JSON report written to: {args.json}")


def _write_reports(args: argparse.Namespace, report: Any, *, title: str | None = None) -> None:
    """Write the --json / --html / --md outputs a command was asked for."""
    if getattr(args, "json", None):
        _write_json(args, build_report_payload(report, title=title))
    if getattr(args, "html", None):
        export_html(report, args.html, title=title)
        print(f"HTML report written to: {args.html}")
    if getattr(args, "md", None):
        export_markdown(report, args.md, title=title)
        print(f"Markdown report written to: {args.md}")


def _single_table(path: str, dataset: str | None, schema: Any) -> tuple[Any, Any]:
    """(table, schema) for ``diff``: a dataset file, or one dataset of a folder / Lumen story."""
    kind = input_kind(path)
    if kind in ("lumen", "folder"):
        if not dataset:
            bundle = load_bundle(path)
            raise ValueError(f"{path} holds several datasets ({', '.join(bundle.datasets)}); "
                             "choose one with --dataset")
        bundle = load_bundle(path, datasets=[dataset])
        table = bundle.only(dataset)
        return table, schema or bundle.schema_for(table.name)
    return read_dataset(path, name=dataset, schema=schema), schema


def _null_policy_from_args(args: argparse.Namespace) -> NullPolicy | None:
    """A NullPolicy when any NA-handling flag is given; None keeps the v1 semantics."""
    if args.na_values is None and args.empty is None and args.zero is None and args.na_vs_na is None:
        return None
    codes = tuple(v.strip() for v in (args.na_values or "").split(",") if v.strip())
    return NullPolicy(empty=args.empty or "na", zero=args.zero or "value",
                      na_vs_na=args.na_vs_na or "equal", na_values=codes)


def _comparison_options(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "row_filter": args.where,
        "null_policy": _null_policy_from_args(args),
        "exclude_columns": [c.strip() for c in args.exclude_columns.split(",") if c.strip()]
        if args.exclude_columns else None,
    }


def _add_comparison_flags(p: argparse.ArgumentParser) -> None:
    p.add_argument("--where", metavar="EXPR",
                   help='Only compare rows matching a rule expression, e.g. \'SAFFL == "Y"\'')
    p.add_argument("--exclude-columns", metavar="COLS", help="Comma-separated columns left out of the comparison")
    p.add_argument("--na-values", metavar="CODES", help='Extra text codes meaning missing, e.g. "NA,.,N/A"')
    p.add_argument("--empty", choices=("na", "value"), help="Empty text: treat as missing (na) or as a value")
    p.add_argument("--zero", choices=("value", "na"), help="Numeric 0: a value, or treated as missing (0 == NA)")
    p.add_argument("--na-vs-na", choices=("equal", "different"), help="Whether two missing values match")


def _cmd_diff(args: argparse.Namespace) -> int:
    schema = load_schema_file(args.schema) if args.schema else None
    ds_name = args.dataset.upper() if args.dataset else None
    baseline, b_schema = _single_table(args.baseline, ds_name, schema)
    candidate, c_schema = _single_table(args.candidate, ds_name or baseline.name, schema)
    if candidate.name != baseline.name and input_kind(args.candidate) == "file" and not ds_name:
        candidate.name = baseline.name
    schema = schema or b_schema or c_schema
    if args.keys or args.key:
        key: Any = _parse_key_spec(args.keys or args.key)
    elif input_kind(args.baseline) == "lumen" and baseline.name in LUMEN_KEYS:
        key = LUMEN_KEYS[baseline.name]
    else:
        key = infer_default_key(baseline, candidate)

    global_tols, per_ds_tols = _split_dataset_tolerances(_parse_col_tols(args.col_tol))
    result = run_parity_check(
        baseline,
        candidate,
        key_column=key,
        schema=schema,
        abs_tol=args.tol,
        rel_tol=args.rel_tol,
        tolerances={**global_tols, **per_ds_tols.get(baseline.name.upper(), {})},
        normalize=not args.no_normalize,
        validate_contracts=not args.no_contract,
        ignore_whitespace=args.ignore_whitespace,
        rules=_load_rules(args.rules),
        **_comparison_options(args),
    )

    print(format_diff_report(result.diff))
    if result.rules is not None:
        print(format_rules_report(result.rules))
    _write_reports(args, result, title=args.title)
    return 0 if result.verdict != "FAIL" else 1


def _cmd_validate(args: argparse.Namespace) -> int:
    target = Path(args.target)
    ruleset = _load_rules(args.rules)
    kind = input_kind(target)
    if kind in ("folder", "lumen"):
        bundle = load_bundle(target, datasets=[d.strip() for d in args.dataset.split(",")] if args.dataset else None)
        datasets = bundle.datasets
        if bundle.kind == "lumen" and ruleset is None and not args.no_default_rules and LUMEN_RULES_DIR.is_dir():
            ruleset = load_rule_packs([LUMEN_RULES_DIR])
            print(f"Lumen story {target.name}: {len(datasets)} datasets; story contracts + built-in rule pack 'lumen'")
        report = validate_adam(
            datasets,
            contract=bundle.contract,
            schemas=bundle.schemas,
            require_all=args.require_all,
            check_defaults=not args.no_defaults and bundle.check_defaults,
        )
        schemas = bundle.schemas or {name: schema_from_adam_spec(name) for name in datasets}
    else:
        schema = load_schema_file(args.schema) if args.schema else None
        ds_name = args.dataset.upper() if args.dataset else (schema.name if schema else None)
        table = read_dataset(target, name=ds_name, schema=schema)
        if schema is None:
            schema = schema_from_adam_spec(table.name)
        report = validate_table(table, schema)
        datasets = {table.name: table}
        schemas = {table.name: schema}

    if ruleset is not None:
        # Rules see typed values: normalize with the same schema used for contract checks.
        typed = {name: normalize_table(tbl, schema=schemas.get(name)) for name, tbl in datasets.items()}
        rules_report = evaluate_rules(ruleset, typed)
        print(format_rules_report(rules_report, indent=""))
        report = merge_rules_into_contract(report, rules_report)

    print(f"Contract validation verdict: {report.verdict} (errors={len(report.errors)}, warnings={len(report.warnings)})")
    for issue in report.issues:
        print(f"  [{issue.severity.upper()}] {issue.dataset} ({issue.rule}): {issue.message}")

    _write_reports(args, report, title=args.title or f"Validation - {target.name}")
    return 0 if report.verdict != "FAIL" else 1


def _cmd_preprocess(args: argparse.Namespace) -> int:
    table = read_dataset(args.input, name=args.dataset.upper() if args.dataset else None)
    ds = table.name.upper()
    processors = {
        "ADSL": lambda t: preprocess_adsl(t, age_cutoff=args.age_cutoff),
        "ADAE": preprocess_adae,
        "ADVS": preprocess_advs,
        "ADQS": preprocess_adqs,
        "ADAETTE": preprocess_adaette,
        "ADCM": preprocess_adcm,
    }
    processed = processors[ds](table) if ds in processors else normalize_table(table)
    out_path = Path(args.output)
    fmt = args.format or out_path.suffix.lower().lstrip(".") or "csv"
    if fmt == "json":
        write_dataset_json(processed, out_path)
    else:
        write_dataset_csv(processed, out_path)
    print(f"Preprocessed {ds} ({len(processed)} rows, {len(processed.columns)} cols) -> {out_path}")
    return 0


def _cmd_parity(args: argparse.Namespace) -> int:
    global_tols, per_ds_tols = _split_dataset_tolerances(_parse_col_tols(args.col_tol))
    datasets = [d.strip() for d in args.datasets.split(",")] if args.datasets else None
    b_bundle = load_bundle(args.baseline_dir, datasets=datasets)
    c_bundle = load_bundle(args.candidate_dir, datasets=datasets)
    if "file" in (b_bundle.kind, c_bundle.kind):
        raise ValueError("parity compares folders or Lumen story files; use `diff` for two dataset files")
    baseline_ds, candidate_ds = b_bundle.datasets, c_bundle.datasets
    # Format-specific natural keys (e.g. Lumen ADAE: USUBJID+AESEQ); --key-map wins.
    key_map = {**b_bundle.key_map, **_parse_key_map(args.key_map)}
    schemas = b_bundle.schemas or c_bundle.schemas
    rules = _load_rules(args.rules)
    if rules is None and "lumen" in (b_bundle.kind, c_bundle.kind) and not args.no_default_rules \
            and LUMEN_RULES_DIR.is_dir():
        rules = load_rule_packs([LUMEN_RULES_DIR])
    report = run_bundle_parity(
        baseline_ds,
        candidate_ds,
        title=args.title or ("Lumen Story Parity Report" if b_bundle.kind == "lumen" else "ADaM Folder Parity Report"),
        key_columns=key_map,
        schemas=schemas,
        contract=b_bundle.contract or c_bundle.contract,
        check_defaults=b_bundle.check_defaults and c_bundle.check_defaults,
        default_key=_parse_key_spec(args.keys) if args.keys else None,
        abs_tol=args.tol,
        rel_tol=args.rel_tol,
        tolerances=global_tols,
        dataset_tolerances=per_ds_tols,
        normalize=not args.no_normalize,
        validate_contracts=not args.no_contract,
        rules=rules,
        **_comparison_options(args),
        metadata={
            "baseline_dir": str(Path(args.baseline_dir).resolve()),
            "candidate_dir": str(Path(args.candidate_dir).resolve()),
            "baseline_kind": b_bundle.kind,
            "candidate_kind": c_bundle.kind,
        },
    )
    print(format_parity_report(report))
    _write_reports(args, report)
    return 0 if report.verdict != "FAIL" else 1


def _cmd_sdtm_parity(args: argparse.Namespace) -> int:
    qc_adsl = derive_qc_adsl(args.sdtm_dir, age_cutoff=args.age_cutoff)
    cand_adsl = read_dataset(args.candidate_adsl, name="ADSL", schema=schema_from_adam_spec("ADSL"))
    res = run_parity_check(
        qc_adsl,
        cand_adsl,
        key_column="USUBJID",
        abs_tol=args.tol,
    )
    print(format_diff_report(res.diff))
    title = "SDTM Double-Programming ADSL Parity"
    if args.json:
        _write_json(args, build_report_payload(res, title=title))
    if args.html:
        export_html(res, args.html, title=title)
    return 0 if res.verdict != "FAIL" else 1


def _cmd_demo(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    domains = resolve_domains(args.domains)
    baseline, candidate, _ = generate_study_scenario(domains, n_subjects=args.subjects, seed=args.seed)

    base_dir = out_dir / "baseline"
    cand_dir = out_dir / "candidate"
    for ds_name, tbl in baseline.items():
        write_dataset_csv(tbl, base_dir / f"{ds_name.lower()}.csv")
    for ds_name, tbl in candidate.items():
        write_dataset_csv(tbl, cand_dir / f"{ds_name.lower()}.csv")
    print(f"Synthetic study ({', '.join(baseline)}) written to {base_dir} and {cand_dir}")
    sdtm = bundled_sdtm_dir()
    if sdtm is not None:
        production = derive_qc_adsl(sdtm)
        production.rows[0]["AGEGR1"] = "<45"  # the classic age-45 boundary bug of a production program
        prod_csv = write_dataset_csv(production, out_dir / "production_adsl.csv")
        print(f"Production ADSL for SDTM double programming (1 injected AGEGR1 error): {prod_csv}")

    if args.cuts:
        for label, bundle in generate_synthetic_cuts(n_subjects=args.cut_subjects, seed=args.seed):
            for name, tbl in bundle.items():
                write_dataset_csv(tbl, out_dir / "cuts" / label / f"{name.lower()}.csv")
        print(f"Synthetic data cuts ({', '.join(CUT_DATES)}; {args.cut_subjects} subjects) written to {out_dir / 'cuts'}")

    if args.write_web_sample:
        home = resolve_domains(args.home_domains) if args.home_domains else list(HOME_DOMAINS)
        info = write_web_samples(n_subjects=args.subjects, seed=args.seed, home_domains=home)
        print(f"Web app samples refreshed: homepage loads {', '.join(info['home'])}; "
              f"{len(info['catalog'])} domains available on demand.")

    if args.data_only:
        return 0

    report = run_study_parity(
        baseline,
        candidate,
        title="Synthetic Study Parity Walkthrough (STUDY-001)",
        rules=study_rules(domains),
        metadata={"mode": "synthetic_demo", "subjects": args.subjects, "seed": args.seed},
    )
    json_path = export_json(report, out_dir / "report.json")
    html_path = export_html(report, out_dir / "report.html")
    md_path = export_markdown(report, out_dir / "report.md")

    print(format_parity_report(report))
    print(f"\nDemo artifacts written to {out_dir}:")
    print(f"  - {json_path.name}")
    print(f"  - {html_path.name}")
    print(f"  - {md_path.name}")
    return 0


def _display_path(path: Path) -> str:
    """Path relative to the working directory when it lies below it (shorter commands)."""
    try:
        return str(Path(path).resolve().relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(Path(path).resolve())


from .resources import APP_DIR, DRIFT_THRESHOLDS, LUMEN_RULES_DIR, resolve_rule_path  # noqa: E402


def _load_cut(path: Path, datasets: list[str] | None, normalize: bool) -> dict[str, Any]:
    """One data cut: a folder of datasets, a Lumen story export or a single dataset file."""
    if input_kind(path) == "missing":
        raise IngestError(f"Data cut not found: {path}")
    loaded = load_bundle(path)
    bundle = loaded.datasets
    if datasets:
        bundle = {k: v for k, v in bundle.items() if k.upper() in datasets}
    if normalize:
        bundle = {k: normalize_table(v, schema=loaded.schema_for(k) or schema_from_adam_spec(k))
                  for k, v in bundle.items()}
    return bundle


def _cmd_drift(args: argparse.Namespace) -> int:
    paths = [Path(p) for p in args.cuts]
    if len(paths) < 2:
        raise ValueError("drift needs at least two data cuts (oldest first)")
    if args.labels:
        labels = [x.strip() for x in args.labels.split(",")]
        if len(labels) != len(paths) or not all(labels):
            raise ValueError(f"--labels needs {len(paths)} non-empty comma-separated labels")
    else:
        labels = [(p.resolve().name if p.is_dir() else (p.stem if input_kind(p) == "lumen" else p.parent.resolve().name))
                  or f"CUT{i + 1}" for i, p in enumerate(paths)]
        if len(set(labels)) != len(labels):
            labels = [f"CUT{i + 1}" for i in range(len(paths))]
    datasets = [d.strip().upper() for d in args.datasets.split(",")] if args.datasets else None
    cfg = load_drift_config(args.thresholds)
    if args.by:
        cfg.by.update({k: (v if isinstance(v, tuple) else (v,)) for k, v in _parse_key_map(args.by).items()})
    if args.subject_column:
        cfg.subject_column = args.subject_column
    if args.status_column is not None:
        cfg.status_column = args.status_column
    cuts = [(label, _load_cut(p, datasets, not args.no_normalize)) for label, p in zip(labels, paths)]
    report = profile_cuts(cuts, cfg, datasets=datasets, title=args.title or "Data-cut drift profile")
    print(format_drift_report(report))
    for flag, fmt in (("json", "json"), ("md", "md"), ("html", "html")):
        target = getattr(args, flag)
        if target == "-" and flag == "json":
            _write_json(args, report.to_dict())
        elif target:
            export_drift_report(report, target, fmt)
            print(f"{fmt.upper()} report written to: {target}")
    return 1 if report.verdict == "FAIL" else 0


def _cmd_lumen(args: argparse.Namespace) -> int:
    """Inspect Lumen story exports, or export their data as ADaM datasets."""
    if args.lumen_command == "info":
        summaries = []
        for path in args.stories:
            story = read_lumen_story(path)
            summaries.append(story_summary(story))
        groups: dict[str, list[str]] = {}
        for s in summaries:
            groups.setdefault(s["fingerprint"], []).append(Path(s["source"]).name)
        for s in summaries:
            print(f"{Path(s['source']).name}: study {s['study_id']}, area {s['area'] or '-'}, "
                  f"{s['subjects']} subjects (declared n={s['declared_subjects']}), arms {', '.join(s['arms'])}")
            print("  " + ", ".join(f"{k} {v['rows']}" for k, v in s["datasets"].items()))
            print(f"  data fingerprint {s['fingerprint'][:16]} (ignores meta.setup)")
        if len(summaries) > 1:
            print("")
            for fp, names in groups.items():
                if len(names) > 1:
                    print(f"Identical embedded data ({fp[:16]}): {', '.join(names)}")
            if len(groups) == 1:
                print("All stories embed the same study data; they differ only in meta.setup (the therapeutic-area "
                      "profile Lumen applies in the browser).")
        if args.json:
            _write_json(args, {"stories": summaries, "identical_groups": [v for v in groups.values() if len(v) > 1]})
        return 0

    story = read_lumen_story(args.story)
    wanted = [d.strip().upper() for d in args.datasets.split(",")] if args.datasets else None
    tables = story.to_adam(datasets=wanted)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    writers = {"csv": write_dataset_csv, "json": write_dataset_json, "xpt": write_dataset_xpt}
    for name, table in tables.items():
        target = writers[args.format](table, out / f"{name.lower()}.{args.format}")
        print(f"  {name:<6} {len(table):>6} rows, {len(table.columns):>2} columns -> {target}")
    manifest = {"source": str(Path(args.story).resolve()), "study_id": story.study_id, "area": story.area,
                "fingerprint": data_fingerprint(story), "datasets": list(tables), "keys": {
                    k: list(v) if isinstance(v, tuple) else [v] for k, v in LUMEN_KEYS.items() if k in tables}}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Lumen story {Path(args.story).name} ({story.study_id}, {story.n_subjects} subjects) -> {out}")
    return 0


def _run_step(argv: list[str], log_path: Path) -> int:
    """Run one CLI command in-process, capturing its console output to a log file."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = main(argv)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(buf.getvalue(), encoding="utf-8")
    return rc


def _verdict_from(path: Path) -> str:
    try:
        return str(json.loads(path.read_text(encoding="utf-8")).get("verdict", "?"))
    except (OSError, ValueError):
        return "ERROR"


def _cmd_quickstart(args: argparse.Namespace) -> int:
    """Generate a synthetic study, run every workbench command on it and check each outcome."""
    out = Path(_display_path(Path(args.out_dir)))
    out.mkdir(parents=True, exist_ok=True)
    domains = resolve_domains(args.domains)
    prog = "python3 -m diff_workbench"
    data = out / "data"
    base, cand = data / "baseline", data / "candidate"
    rule_args = ["--rules", _display_path(RULES_DIR)] if RULES_DIR.is_dir() else []
    expected = quickstart_expectations(domains, n_subjects=args.subjects, seed=args.seed)
    if not rule_args:
        for entry in expected.values():
            entry["rules"] = set()

    steps: list[dict[str, Any]] = []

    def step(title: str, argv: list[str], outputs: dict[str, str],
             check: Callable[[], tuple[bool, str]] | None = None, verdict_file: str | None = None) -> None:
        number = len(steps) + 1
        slug = f"{number:02d}"
        rc = _run_step(argv, out / "logs" / f"{slug}.log")
        verdict = _verdict_from(out / verdict_file) if verdict_file and rc != 2 else "-"
        if rc == 2:
            status, detail = "ERROR", f"the command failed - see logs/{slug}.log"
        elif check is None:
            status, detail = "OK", "done"
        else:
            try:
                ok, detail = check()
            except (OSError, ValueError, KeyError) as exc:
                ok, detail = False, f"could not check the report: {exc}"
            status = "OK" if ok else "UNEXPECTED"
        steps.append({
            "step": number, "title": title, "status": status, "detail": detail, "rc": rc,
            "verdict": verdict, "command": " ".join([prog] + [shlex.quote(a) for a in argv]),
            "outputs": outputs, "log": f"logs/{slug}.log",
        })
        shown = f"  report verdict {verdict} (expected)" if status == "OK" and verdict not in ("-", "PASS") else ""
        print(f"  [{number}] {title}")
        print(f"      {status}{shown} - {detail}")

    def load(name: str) -> dict[str, Any]:
        return json.loads((out / name).read_text(encoding="utf-8"))

    print(f"Zeal Diff Workbench quickstart -> {out}")
    print("The synthetic candidate transfer contains known, injected errors. Every step checks that the\n"
          "workbench finds exactly those - so a report verdict of FAIL is the expected result.\n")
    step("Generate a synthetic study (baseline + candidate transfers)",
         ["demo", "--out-dir", str(data), "--subjects", str(args.subjects), "--seed", str(args.seed),
          "--domains", ",".join(domains) or "", "--data-only", "--cuts"],
         {"baseline": "data/baseline", "candidate": "data/candidate", "cuts": "data/cuts"},
         lambda: (True, f"ADSL, ADAE{', ' + ', '.join(domains) if domains else ''} written as CSV"))
    step("Validate one dataset (ADSL contract + YAML rules)",
         ["validate", str(cand / "adsl.csv"), "--dataset", "ADSL", *rule_args, "--json", str(out / "validate_adsl.json")],
         {"json": "validate_adsl.json"},
         lambda: check_validation_report(load("validate_adsl.json"), expected, ["ADSL"]), "validate_adsl.json")
    step("Validate the candidate folder (all contracts + rules)",
         ["validate", str(cand), *rule_args, "--json", str(out / "validate_candidate.json")],
         {"json": "validate_candidate.json"},
         lambda: check_validation_report(load("validate_candidate.json"), expected, list(expected)),
         "validate_candidate.json")
    step("Diff ADSL on its single key (USUBJID)",
         ["diff", str(base / "adsl.csv"), str(cand / "adsl.csv"), "--dataset", "ADSL", "--key", "USUBJID",
          *rule_args, "--json", str(out / "diff_adsl.json"), "--html", str(out / "diff_adsl.html")],
         {"html": "diff_adsl.html", "json": "diff_adsl.json"},
         lambda: check_parity_report(load("diff_adsl.json"), expected), "diff_adsl.json")
    if "ADLB" in domains:
        step("Diff ADLB on USUBJID+PARAMCD+AVISIT with per-column tolerances",
             ["diff", str(base / "adlb.csv"), str(cand / "adlb.csv"), "--dataset", "ADLB",
              "--keys", "USUBJID,PARAMCD,AVISIT", *domain_tolerance_flags(["ADLB"], qualified=False), *rule_args,
              "--json", str(out / "diff_adlb.json"), "--html", str(out / "diff_adlb.html")],
             {"html": "diff_adlb.html", "json": "diff_adlb.json"},
             lambda: check_parity_report(load("diff_adlb.json"), expected), "diff_adlb.json")
    step("Folder parity: every dataset, natural keys, tolerances, rules, drift",
         ["parity", str(base), str(cand), "--key-map", "ADSL=USUBJID,ADAE=RECORD_ID" + (
             "," + key_map_argument(domains) if domains else ""),
          *domain_tolerance_flags(domains, qualified=True), *rule_args,
          "--json", str(out / "parity.json"), "--html", str(out / "parity.html"), "--md", str(out / "parity.md")],
         {"html": "parity.html", "json": "parity.json", "md": "parity.md"},
         lambda: check_parity_report(load("parity.json"), expected), "parity.json")
    sdtm = bundled_sdtm_dir()
    prod_csv = data / "production_adsl.csv"
    if sdtm is not None and not args.no_sdtm and prod_csv.is_file():
        with prod_csv.open(encoding="utf-8", newline="") as handle:
            mutated = next(csv.DictReader(handle))["USUBJID"]
        sdtm_expected = {"ADSL": {"cells": {(mutated, "AGEGR1")}, "added": [], "removed": [], "rules": set()}}
        step("SDTM double programming: independent QC ADSL vs production ADSL",
             ["sdtm-parity", _display_path(sdtm), str(prod_csv), "--json", str(out / "sdtm_parity.json"),
              "--html", str(out / "sdtm_parity.html")],
             {"html": "sdtm_parity.html", "json": "sdtm_parity.json"},
             lambda: check_parity_report(load("sdtm_parity.json"), sdtm_expected), "sdtm_parity.json")

    cuts_dir = data / "cuts"
    if all((cuts_dir / label).is_dir() for label in CUT_DATES):
        th_args = ["--thresholds", _display_path(DRIFT_THRESHOLDS)] if DRIFT_THRESHOLDS.is_file() else []

        def check_drift() -> tuple[bool, str]:
            payload = load("drift.json")
            got = {(a["id"], a["dataset"], a["column"], tuple(sorted((a["group"] or {}).items())),
                    a["from_cut"], a["to_cut"]) for a in payload["alerts"]}
            if not th_args:
                return True, f"{len(got)} alert(s) with the built-in thresholds"
            if got == CUT_SCENARIO_ALERTS:
                return True, f"raised exactly the {len(got)} alerts of the injected drift"
            return False, (f"alerts missing: {sorted(CUT_SCENARIO_ALERTS - got)[:3]}; "
                           f"unexpected: {sorted(got - CUT_SCENARIO_ALERTS)[:3]}")

        step("Longitudinal drift across three data cuts (IA1 -> IA2 -> FINAL)",
             ["drift", *(str(cuts_dir / label) for label in CUT_DATES), *th_args,
              "--json", str(out / "drift.json"), "--html", str(out / "drift.html"), "--md", str(out / "drift.md")],
             {"html": "drift.html", "json": "drift.json", "md": "drift.md"}, check_drift, "drift.json")

    (out / "commands.sh").write_text(
        "#!/bin/sh\n# Individual commands run by `quickstart` (re-run or adapt them to your own data).\nset -u\n"
        + "\n".join(s["command"] for s in steps) + "\n",
        encoding="utf-8",
    )
    ok = sum(1 for s in steps if s["status"] == "OK")
    (out / "summary.json").write_text(json.dumps({"ok": ok, "total": len(steps), "steps": steps}, indent=2) + "\n",
                                      encoding="utf-8")
    (out / "index.html").write_text(_quickstart_index_html(steps, domains), encoding="utf-8")

    print(f"\nQuickstart: {ok}/{len(steps)} steps OK"
          + (" - every injected difference was found and nothing else was flagged." if ok == len(steps) else "."))
    print(f"Reports: open {out / 'index.html'} in a browser, or run `{prog} serve --open`.")
    print(f"Individual commands: {out / 'commands.sh'}")
    if any(s["status"] == "ERROR" for s in steps):
        return 2
    return 0 if ok == len(steps) else 1


def _cmd_selftest(args: argparse.Namespace) -> int:
    """Run the test suite: pytest when installed, otherwise the bundled stdlib runner."""
    runner = PROJECT_ROOT / "tests" / "run_tests.py"
    if not runner.is_file():
        raise ValueError("The test suite ships with the source checkout only (tests/run_tests.py not found).")
    cmd = [sys.executable, str(runner), *args.paths]
    cmd += (["-k", args.keyword] if args.keyword else []) + (["-x"] if args.exitfirst else [])
    cmd += (["-v"] if args.verbose else []) + (["--shim"] if args.shim else [])
    return subprocess.call(cmd, cwd=str(PROJECT_ROOT))


def _cmd_serve(args: argparse.Namespace) -> int:
    """Serve the app (index.html) and generated reports on http://127.0.0.1:<port>/."""
    directory = Path(args.dir).resolve() if args.dir else APP_DIR
    if not directory.is_dir():
        raise ValueError(f"Directory not found: {directory}")
    try:
        server = make_server(directory, args.host, args.port, quiet=not args.verbose, studies=args.studies,
                             api=not args.no_api)
    except OSError as exc:
        if args.port == 0:
            raise
        print(f"Port {args.port} is unavailable ({exc.strerror}); using a free port instead.")
        server = make_server(directory, args.host, 0, quiet=not args.verbose, studies=args.studies,
                             api=not args.no_api)
    host, port = server.server_address[:2]
    base = f"http://{'127.0.0.1' if host in ('0.0.0.0', '') else host}:{port}/"
    print(f"Serving {directory}")
    pages = [("App", "index.html")] if (directory / "index.html").is_file() else []
    for sub_dir in sorted(p for p in directory.iterdir() if p.is_dir() and (p / "summary.json").is_file()):
        pages.append((f"Quickstart ({sub_dir.name})", f"{sub_dir.name}/index.html"))
    width = max((len(label) for label, _ in pages), default=5) + 2
    for label, rel in pages or [("Files", "")]:
        print(f"  {label:<{width}} {base}{rel}")
    if not args.no_api:
        print("  The app can load files, browse local folders, upload data and run comparisons here.")
        if args.studies:
            print(f"  Study folders: {', '.join(args.studies)}")
    print("Press Ctrl+C to stop.")
    if args.open:
        import webbrowser

        webbrowser.open(base + (pages[0][1] if pages else ""))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    finally:
        server.server_close()
    return 0


def _quickstart_index_html(steps: list[dict[str, Any]], domains: list[str]) -> str:
    def badge(v: str) -> str:
        cls = {"OK": "pass", "PASS": "pass", "WARN": "warn", "FAIL": "info", "UNEXPECTED": "fail",
               "ERROR": "fail"}.get(v, "info")
        return f'<span class="b {cls}">{html.escape(v)}</span>'

    rows = []
    for s in steps:
        links = " ".join(
            f'<a href="{html.escape(path)}">{html.escape(kind)}</a>' for kind, path in s["outputs"].items()
        )
        verdict = "" if s["verdict"] == "-" else f"<div class='n'>report verdict {badge(s['verdict'])}" + (
            " (expected: injected errors)" if s["status"] == "OK" and s["verdict"] != "PASS" else "") + "</div>"
        rows.append(
            f"<tr><td>{s['step']}</td><td><b>{html.escape(s['title'])}</b>"
            f"<code>{html.escape(s['command'])}</code></td>"
            f"<td>{badge(s['status'])}<div class='n'>{html.escape(s['detail'])}</div>{verdict}</td>"
            f"<td>{links} <a href=\"{html.escape(s['log'])}\">log</a></td></tr>"
        )
    ok = sum(1 for s in steps if s["status"] == "OK")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Zeal Diff Workbench - Quickstart</title>
<style>
body{{font:14px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;margin:2rem auto;max-width:1150px;padding:0 1rem;color:#1d2b28}}
h1{{margin-bottom:.2rem}} p.s{{color:#5b6b67;margin-top:0}}
table{{border-collapse:collapse;width:100%}} td,th{{border-bottom:1px solid #dfe7e4;padding:.55rem;vertical-align:top;text-align:left}}
code{{display:block;margin-top:.35rem;padding:.35rem .5rem;background:#f3f7f5;border-radius:6px;font-size:12px;white-space:pre-wrap;word-break:break-all}}
.n{{color:#5b6b67;margin-top:.25rem}} .b{{display:inline-block;padding:.1rem .55rem;border-radius:999px;font-weight:600;font-size:12px}}
.pass{{background:#d8f5e6;color:#0d6b3f}} .warn{{background:#fff1cc;color:#7a5600}} .fail{{background:#fde0e0;color:#9b1c1c}} .info{{background:#e6ecff;color:#2c3e91}}
</style></head><body>
<h1>Zeal Diff Workbench &middot; Quickstart: {ok}/{len(steps)} steps OK</h1>
<p class="s">Synthetic study with ADSL, ADAE{html.escape(', ' + ', '.join(domains) if domains else '')}.
The candidate transfer carries known, injected errors and every step checks that the workbench finds exactly
those - a report verdict of FAIL is therefore expected. Each step is a regular CLI command (see
<a href="commands.sh">commands.sh</a>).</p>
<table><thead><tr><th>#</th><th>Step &amp; command</th><th>Result</th><th>Outputs</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
</body></html>
"""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="diff_workbench",
        description=(
            "Zeal Diff Workbench (v2): pure-stdlib ADaM contract validation, preprocessing, "
            "single/composite-key diffing with per-column numeric tolerances, and offline parity reporting."
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_diff = sub.add_parser("diff", help="Compare two CSV/JSON datasets on a single or composite key.")
    p_diff.add_argument("baseline", help="Baseline dataset file (.csv, .tsv, .json, .ndjson, .xpt), or a folder / Lumen story .html with --dataset")
    p_diff.add_argument("candidate", help="Candidate dataset file (.csv, .tsv, .json, .ndjson, .xpt), or a folder / Lumen story .html with --dataset")
    key_group = p_diff.add_mutually_exclusive_group()
    key_group.add_argument(
        "--key",
        help="Key column, or a composite key joined by ',' or '+' (e.g. USUBJID,PARAMCD,AVISIT). "
             "Default: automatic (the dataset's natural key, e.g. USUBJID for ADSL, USUBJID+PARAMCD+AVISIT for ADLB)",
    )
    key_group.add_argument(
        "--keys",
        help="Composite key columns (alias of --key), e.g. --keys USUBJID,PARAMCD,AVISIT",
    )
    p_diff.add_argument("--dataset", help="Dataset name override (e.g., ADSL)")
    p_diff.add_argument("--schema", help="Path to custom JSON schema file")
    p_diff.add_argument("--tol", type=float, default=1e-9, help="Default absolute numeric tolerance (default: 1e-9)")
    p_diff.add_argument("--rel-tol", type=float, default=0.0, help="Default relative numeric tolerance (default: 0)")
    p_diff.add_argument("--col-tol", action="append", metavar="[DS.]COL:abs=X[,rel=Y]",
                        help="Per-column numeric tolerance [DATASET.]COLUMN:abs=X[,rel=Y] (repeatable), e.g. "
                        "--col-tol AVAL:rel=1e-6 --col-tol ADTTE.AVAL:rel=1e-4. Unset parts inherit --tol/--rel-tol.")
    p_diff.add_argument("--no-normalize", action="store_true", help="Skip string/type normalization")
    p_diff.add_argument("--no-contract", action="store_true", help="Skip schema contract validation")
    p_diff.add_argument("--ignore-whitespace", action="store_true", help="Ignore leading/trailing whitespace differences")
    p_diff.add_argument("--rules", action="append", metavar="PATH", help="YAML rule pack file or folder of *.yaml packs, or a built-in pack name (synthetic, lumen); repeatable")
    p_diff.add_argument("--title", help="Custom report title")
    p_diff.add_argument("--json", help="Output path for JSON report ('-' = standard output)")
    p_diff.add_argument("--html", help="Output path for self-contained offline HTML report")
    p_diff.add_argument("--md", help="Output path for Markdown summary")
    _add_comparison_flags(p_diff)
    p_diff.set_defaults(func=_cmd_diff)

    p_val = sub.add_parser("validate", help="Validate a dataset file or ADaM folder against schema contracts.")
    p_val.add_argument("target", help="Dataset file, folder of ADaM files, or Lumen story .html")
    p_val.add_argument("--dataset", help="Dataset name override for single-file validation (folders / stories: only these datasets, e.g. ADSL,ADLB)")
    p_val.add_argument("--schema", help="Path to custom JSON schema file")
    p_val.add_argument("--require-all", action="store_true", help="Require every dataset in the full ADaM contract")
    p_val.add_argument("--no-defaults", action="store_true", help="Skip default filter value checks")
    p_val.add_argument("--rules", action="append", metavar="PATH", help="YAML rule pack file or folder of *.yaml packs, or a built-in pack name (synthetic, lumen); repeatable")
    p_val.add_argument("--no-default-rules", action="store_true",
                       help="Do not apply the built-in 'lumen' rule pack to Lumen story files")
    p_val.add_argument("--title", help="Custom report title")
    p_val.add_argument("--json", help="Output path for JSON contract report ('-' = standard output)")
    p_val.add_argument("--html", help="Output path for a self-contained offline HTML report")
    p_val.add_argument("--md", help="Output path for a Markdown summary")
    p_val.set_defaults(func=_cmd_validate)

    p_prep = sub.add_parser("preprocess", help="Normalize and derive analysis-ready columns for an ADaM dataset.")
    p_prep.add_argument("input", help="Input CSV/JSON dataset file")
    p_prep.add_argument("-o", "--output", required=True, help="Output file path")
    p_prep.add_argument("--dataset", help="Dataset name override (e.g., ADSL, ADAE, ADVS)")
    p_prep.add_argument("--age-cutoff", type=float, default=45.0, help="AGEGR1 cutoff for ADSL (default: 45)")
    p_prep.add_argument("--format", choices=("csv", "json"), help="Output format override")
    p_prep.set_defaults(func=_cmd_preprocess)

    p_par = sub.add_parser("parity", help="Compare two folders of ADaM datasets and generate a parity report.")
    p_par.add_argument("baseline_dir", help="Folder containing baseline ADaM files (or a Lumen story .html)")
    p_par.add_argument("candidate_dir", help="Folder containing candidate ADaM files (or a Lumen story .html)")
    p_par.add_argument(
        "--key-map",
        help=(
            "Comma-separated DATASET=KEY pairs; join composite keys with '+' "
            "(e.g., ADSL=USUBJID,ADAE=RECORD_ID,ADLB=USUBJID+PARAMCD+AVISIT). "
            "Unmapped BDS datasets default to USUBJID+PARAMCD[+AVISIT]."
        ),
    )
    p_par.add_argument(
        "--keys",
        help="Default key for datasets not listed in --key-map (overrides inference), e.g. USUBJID,PARAMCD,AVISIT",
    )
    p_par.add_argument("--tol", type=float, default=1e-9, help="Default absolute numeric tolerance (default: 1e-9)")
    p_par.add_argument("--rel-tol", type=float, default=0.0, help="Default relative numeric tolerance (default: 0)")
    p_par.add_argument("--col-tol", action="append", metavar="[DS.]COL:abs=X[,rel=Y]",
                        help="Per-column numeric tolerance [DATASET.]COLUMN:abs=X[,rel=Y] (repeatable), e.g. "
                        "--col-tol AVAL:rel=1e-6 --col-tol ADTTE.AVAL:rel=1e-4. Unset parts inherit --tol/--rel-tol.")
    p_par.add_argument("--no-normalize", action="store_true", help="Skip normalization")
    p_par.add_argument("--no-contract", action="store_true", help="Skip contract validation")
    p_par.add_argument("--rules", action="append", metavar="PATH", help="YAML rule pack file or folder of *.yaml packs, or a built-in pack name (synthetic, lumen); repeatable")
    p_par.add_argument("--no-default-rules", action="store_true",
                       help="Do not apply the built-in 'lumen' rule pack when comparing Lumen story files")
    p_par.add_argument("--datasets", help="Only compare these datasets, e.g. ADSL,ADLB")
    p_par.add_argument("--title", help="Custom report title")
    p_par.add_argument("--json", help="Output path for JSON report ('-' = standard output)")
    p_par.add_argument("--html", help="Output path for self-contained offline HTML report")
    p_par.add_argument("--md", help="Output path for Markdown summary")
    _add_comparison_flags(p_par)
    p_par.set_defaults(func=_cmd_parity)

    p_sdtm = sub.add_parser("sdtm-parity", help="Derive independent QC ADSL from SDTM CSVs and compare against candidate ADSL.")
    p_sdtm.add_argument("sdtm_dir", help="Directory containing SDTM CSV files (dm.csv, ex.csv, ...)")
    p_sdtm.add_argument("candidate_adsl", help="Candidate ADSL CSV/JSON file")
    p_sdtm.add_argument("--age-cutoff", type=int, default=45, help="Age cutoff for AGEGR1 (default: 45)")
    p_sdtm.add_argument("--tol", type=float, default=1e-9, help="Absolute numeric tolerance")
    p_sdtm.add_argument("--json", help="Output path for JSON report ('-' = standard output)")
    p_sdtm.add_argument("--html", help="Output path for self-contained offline HTML report")
    p_sdtm.set_defaults(func=_cmd_sdtm_parity)

    p_demo = sub.add_parser("demo", help="Generate synthetic baseline/candidate fixtures and sample reports.")
    p_demo.add_argument("--out-dir", default="demo_output", help="Output folder for generated demo files")
    p_demo.add_argument("--subjects", type=int, default=24, help="Number of synthetic subjects (default: 24)")
    p_demo.add_argument("--seed", type=int, default=20260501, help="Random seed")
    p_demo.add_argument(
        "--domains", default="",
        help="Extra prepared domains besides ADSL and ADAE: comma-separated (e.g. ADLB,ADEX) or 'all'",
    )
    p_demo.add_argument("--data-only", action="store_true", help="Only write the baseline/candidate CSVs")
    p_demo.add_argument("--cuts", action="store_true",
                        help="Also write three longitudinal data cuts (cuts/IA1, cuts/IA2, cuts/FINAL) for `drift`")
    p_demo.add_argument("--cut-subjects", type=int, default=48, help="Subjects in the data-cut study (default: 48)")
    p_demo.add_argument("--write-web-sample", action="store_true",
                        help="Also refresh the web app samples (web/sample_report.* and web/samples/)")
    p_demo.add_argument("--home-domains", default="",
                        help="Datasets the app homepage loads by default (default: ADSL,ADAE)")
    p_demo.set_defaults(func=_cmd_demo)

    p_drift = sub.add_parser(
        "drift",
        help="Profile drift across successive data cuts: attrition, null rates, numeric/categorical shift, alerts.",
    )
    p_drift.add_argument("cuts", nargs="+", help="Data cuts, oldest first: folders of ADaM files, Lumen story .html files or dataset files")
    p_drift.add_argument("--labels", help="Comma-separated cut labels (default: folder names)")
    p_drift.add_argument("--datasets", help="Only these datasets, e.g. ADSL,ADLB")
    p_drift.add_argument("--thresholds", help="YAML thresholds file (default: built-in thresholds)")
    p_drift.add_argument("--by", help="Grouping for numeric drift, e.g. ADLB=PARAMCD,ADVS=PARAMCD+ATPT")
    p_drift.add_argument("--subject-column", help="Subject identifier (default: USUBJID)")
    p_drift.add_argument("--status-column", help="Subject status column for attrition (default: EOSSTT; '' = none)")
    p_drift.add_argument("--no-normalize", action="store_true", help="Skip spec-based type normalization")
    p_drift.add_argument("--title", help="Report title")
    p_drift.add_argument("--json", help="Output path for the JSON report ('-' = standard output)")
    p_drift.add_argument("--md", help="Output path for the Markdown report")
    p_drift.add_argument("--html", help="Output path for the self-contained HTML report")
    p_drift.set_defaults(func=_cmd_drift)

    p_quick = sub.add_parser(
        "quickstart",
        help="One command: generate a synthetic study and run validate, diff, parity and SDTM parity on it.",
    )
    p_quick.add_argument("--out-dir", default="quickstart_output", help="Output folder (default: quickstart_output)")
    p_quick.add_argument("--subjects", type=int, default=24, help="Number of synthetic subjects (default: 24)")
    p_quick.add_argument("--seed", type=int, default=20260501, help="Random seed")
    p_quick.add_argument("--domains", default="all",
                         help="Prepared domains to include besides ADSL/ADAE: 'all' (default), a list, or ''")
    p_quick.add_argument("--no-sdtm", action="store_true", help="Skip the SDTM double-programming step")
    p_quick.set_defaults(func=_cmd_quickstart)

    p_lumen = sub.add_parser("lumen", help="Lumen study-story exports: show what they contain, or export them as ADaM datasets.")
    lumen_sub = p_lumen.add_subparsers(dest="lumen_command", required=True)
    p_linfo = lumen_sub.add_parser("info", help="Summarise one or more story .html files and spot identical embedded data")
    p_linfo.add_argument("stories", nargs="+", help="Lumen story .html files")
    p_linfo.add_argument("--json", help="Write the summaries as JSON ('-' = standard output)")
    p_lexp = lumen_sub.add_parser("export", help="Write the story's data as ADaM datasets (ADSL, ADAE, ADTTE, ADRS, ADLB, ...)")
    p_lexp.add_argument("story", help="Lumen story .html file")
    p_lexp.add_argument("--out", required=True, help="Output folder")
    p_lexp.add_argument("--format", choices=("csv", "json", "xpt"), default="csv", help="File format (default: csv)")
    p_lexp.add_argument("--datasets", help="Only these datasets, e.g. ADSL,ADLB")
    p_lumen.set_defaults(func=_cmd_lumen)

    p_test = sub.add_parser("selftest", help="Run the test suite (uses pytest if installed, else a stdlib runner).")
    p_test.add_argument("paths", nargs="*", help="Test files or folders (default: all tests)")
    p_test.add_argument("-k", dest="keyword", help="Only tests whose id matches (and / or / not)")
    p_test.add_argument("-x", "--exitfirst", action="store_true", help="Stop at the first failure")
    p_test.add_argument("-v", "--verbose", action="store_true", help="One line per test")
    p_test.add_argument("--shim", action="store_true", help="Force the stdlib runner even if pytest is installed")
    p_test.set_defaults(func=_cmd_selftest)

    p_serve = sub.add_parser("serve", help="Serve the offline app and generated reports over local HTTP.")
    p_serve.add_argument("--dir", help="Directory to serve (default: the project root holding index.html)")
    p_serve.add_argument("--host", default="127.0.0.1", help="Bind address (default: 127.0.0.1, local only)")
    p_serve.add_argument("--port", type=int, default=8765, help="Port (default: 8765; 0 = any free port)")
    p_serve.add_argument("--open", action="store_true", help="Open the app in the default browser")
    p_serve.add_argument("--verbose", action="store_true", help="Log every request")
    p_serve.add_argument("--studies", action="append", metavar="DIR",
                         help="Folder of study folders (study.json or baseline/ + candidate/ + cuts/); repeatable")
    p_serve.add_argument("--no-api", action="store_true", help="Static files only (no comparison API)")
    p_serve.set_defaults(func=_cmd_serve)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if getattr(args, "json", None) == "-":
            # Machine-readable JSON on stdout; the human-readable summary goes to stderr.
            args._json_stream = sys.stdout
            with contextlib.redirect_stdout(sys.stderr):
                return int(args.func(args))
        return int(args.func(args))
    except BrokenPipeError:  # output piped into e.g. `head`: stop quietly
        try:
            sys.stdout = open(os.devnull, "w")  # noqa: SIM115 - silence the flush at interpreter exit
        except OSError:
            pass
        return 0
    except (IngestError, DiffEngineError, DriftError, LumenError, ValueError, FileNotFoundError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
