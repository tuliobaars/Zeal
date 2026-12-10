# SPDX-License-Identifier: MIT
"""End-to-end tests for the diff_workbench CLI."""
from __future__ import annotations

import json
from pathlib import Path

from diff_workbench.cli import main
from diff_workbench.fixtures import bundled_sdtm_dir, generate_diff_scenario, generate_synthetic_adsl
from diff_workbench.ingest import read_dataset, write_dataset_csv
from diff_workbench.parity import derive_qc_adsl


def test_cli_diff_pass_and_fail_with_exports(tmp_path: Path):
    base, cand = generate_diff_scenario(n_subjects=10, seed=55)
    b_csv = write_dataset_csv(base["ADSL"], tmp_path / "base_adsl.csv")
    c_csv = write_dataset_csv(cand["ADSL"], tmp_path / "cand_adsl.csv")

    # Identical -> exit 0
    rc_pass = main(["diff", str(b_csv), str(b_csv), "--key", "USUBJID", "--dataset", "ADSL"])
    assert rc_pass == 0

    # Different -> exit 1 + writes json/html/md
    j_out = tmp_path / "diff.json"
    h_out = tmp_path / "diff.html"
    m_out = tmp_path / "diff.md"
    rc_fail = main([
        "diff", str(b_csv), str(c_csv),
        "--key", "USUBJID", "--dataset", "ADSL",
        "--json", str(j_out), "--html", str(h_out), "--md", str(m_out),
    ])
    assert rc_fail == 1
    assert json.loads(j_out.read_text(encoding="utf-8"))["verdict"] == "FAIL"
    assert h_out.is_file() and m_out.is_file()


def test_cli_validate_and_preprocess(tmp_path: Path):
    adsl = generate_synthetic_adsl(n_subjects=8, seed=61)
    adsl_csv = write_dataset_csv(adsl, tmp_path / "adsl.csv")
    val_json = tmp_path / "contract.json"

    rc = main(["validate", str(adsl_csv), "--dataset", "ADSL", "--json", str(val_json)])
    assert rc == 0
    assert json.loads(val_json.read_text(encoding="utf-8"))["verdict"] == "PASS"

    out_json = tmp_path / "adsl_prepped.json"
    rc_prep = main(["preprocess", str(adsl_csv), "--dataset", "ADSL", "--age-cutoff", "50", "-o", str(out_json)])
    assert rc_prep == 0
    prepped = read_dataset(out_json)
    assert len(prepped) == 8
    assert all(r["AGEGR1"] in ("<50", ">=50") for r in prepped.rows)


def test_cli_parity_folder_and_sdtm_parity(tmp_path: Path):
    base, cand = generate_diff_scenario(n_subjects=12, seed=71)
    b_dir = tmp_path / "base"
    c_dir = tmp_path / "cand"
    for name, tbl in base.items():
        write_dataset_csv(tbl, b_dir / f"{name.lower()}.csv")
    for name, tbl in cand.items():
        write_dataset_csv(tbl, c_dir / f"{name.lower()}.csv")

    html_out = tmp_path / "bundle.html"
    rc = main([
        "parity", str(b_dir), str(c_dir),
        "--key-map", "ADSL=USUBJID,ADAE=RECORD_ID",
        "--html", str(html_out),
    ])
    assert rc == 1
    assert html_out.is_file()

    # SDTM double-programming parity against exported QC ADSL -> exit 0
    sdtm = bundled_sdtm_dir()
    qc_adsl = derive_qc_adsl(sdtm)
    qc_csv = write_dataset_csv(qc_adsl, tmp_path / "qc_adsl.csv")
    rc_sdtm = main(["sdtm-parity", str(sdtm), str(qc_csv)])
    assert rc_sdtm == 0


def test_cli_demo_and_error_handling(tmp_path: Path):
    demo_dir = tmp_path / "demo_run"
    rc = main(["demo", "--out-dir", str(demo_dir), "--subjects", "12", "--seed", "99"])
    assert rc == 0
    assert (demo_dir / "report.json").is_file()
    assert (demo_dir / "report.html").is_file()
    assert (demo_dir / "report.md").is_file()

    # Missing file -> exit 2
    rc_err = main(["diff", str(tmp_path / "nope1.csv"), str(tmp_path / "nope2.csv")])
    assert rc_err == 2
