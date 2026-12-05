# SPDX-License-Identifier: MIT
"""test-data-source.R: changing the data: the synthetic settings, the files
source (a folder of data files, also the uploads), the data dialog
(zeal.data_source) and the pages of each data (?data=...)."""
import hashlib
import warnings

import pandas as pd
import pytest

from zeal import app, contract, data_source, ingest, options, pipeline, studies
from zeal.data_source import DialogError
from zeal.ingest import IngestError
from zeal.paths import WWW
from zeal.tlg import io as zio

from .conftest import minimal_raw


def test_synthetic_settings_n_seed_and_the_generators_arguments():
    """R: test-data-source.R › synthetic settings: N, seed and the generators' arguments"""
    s = ingest.synthetic_settings({"seed": 3})
    assert s["N"] == 400 and s["seed"] == 3
    s2 = ingest.synthetic_settings({"N": 50, "args": {"ADAE": {"max_n_aes": 2}}})
    assert s2["N"] == 50 and s2["args"]["ADAE"]["max_n_aes"] == 2
    with pytest.raises(IngestError, match="whole number"):
        ingest.synthetic_settings({"N": 2.5})
    with pytest.raises(IngestError, match="Unknown: ADXX"):
        ingest.synthetic_settings({"args": {"ADXX": {}}})
    # the settings are part of the data's signature
    a = pipeline.data_signature(ingest.source_config("synthetic", {"seed": 1}))
    b = pipeline.data_signature(ingest.source_config("synthetic", {"seed": 2}))
    assert a != b


def write_contract_files(folder, fmt="csv"):
    raw = minimal_raw(3)
    raw["ADSL"]["TRTSDT"] = ["2024-01-02", "2024-02-03", None]
    raw["ADSL"].attrs["labels"] = {"AGE": "Age"}
    for ds, df in raw.items():
        path = folder / f"{ds.lower()}.{fmt}"
        if fmt == "csv":
            df.to_csv(path, index=False)
        elif fmt == "parquet":
            zio.write_parquet(df, path)
        elif fmt == "xpt":
            zio.write_xpt(df, path, ds)
    return raw


def test_the_files_source_reads_csv_parquet_and_xpt_files_named_after_their_dataset(tmp_path):
    """R: test-data-source.R › the files source reads csv, rds and xpt files named after their dataset"""
    d = tmp_path / "csv"
    d.mkdir()
    write_contract_files(d, "csv")
    (d / "notes.txt").touch()
    (d / "summary.csv").touch()
    files = ingest.adam_data_files(d)
    assert set(files) == set(contract.adam_contract())
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raw = ingest.ingest_adam("files", data_dir=d)
    assert set(contract.adam_contract()) <= set(raw)
    assert pd.api.types.is_datetime64_any_dtype(raw["ADSL"]["TRTSDT"])  # ISO dates of *DT columns
    assert list(raw["ADSL"]["USUBJID"]) == ["S01", "S02", "S03"]
    # parquet keeps the labels (as R's rds did)
    p = tmp_path / "pq"
    p.mkdir()
    write_contract_files(p, "parquet")
    assert ingest.read_adam_file(p / "adsl.parquet").attrs["labels"]["AGE"] == "Age"
    x = tmp_path / "xpt"
    x.mkdir()
    write_contract_files(x, "xpt")
    got = ingest.read_adam_file(x / "adsl.xpt")
    assert isinstance(got, pd.DataFrame) and got.attrs["labels"].get("AGE") == "Age"
    assert "format.sas" not in got.attrs
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ingest.ingest_adam("files", data_dir=x)


def test_the_files_source_says_what_is_wrong(tmp_path):
    """R: test-data-source.R › the files source says what is wrong: no folder, no files, two files of a dataset"""
    with options.local(data_dir=None):
        with pytest.raises(IngestError, match="needs a folder"):
            ingest.source_config("files")
    with pytest.raises(IngestError, match="Data folder not found"):
        ingest.adam_data_files(tmp_path / "no-such-folder")
    (tmp_path / "readme.txt").touch()
    with pytest.raises(IngestError, match="No ADaM data files"):
        ingest.adam_data_files(tmp_path)
    (tmp_path / "adsl.csv").touch()
    (tmp_path / "adsl_adam.parquet").touch()
    with pytest.raises(IngestError, match="More than one file for: ADSL"):
        ingest.adam_data_files(tmp_path)
    assert ingest.adam_name_from_data_file(["a/adae_adam.XPT", "adlb.sas7bdat"]) == ["ADAE", "ADLB"]


def test_the_files_sources_signature_follows_the_files(tmp_path, local_options):
    """R: test-data-source.R › the files source's signature follows the files"""
    write_contract_files(tmp_path, "csv")
    cfg = ingest.source_config("files", data_dir=tmp_path)
    s1 = pipeline.data_signature(cfg)
    pd.DataFrame({"STUDYID": ["S"], "USUBJID": ["S01"]}).to_csv(tmp_path / "adex.csv", index=False)
    assert pipeline.data_signature(cfg) != s1
    assert app.data_label(cfg, 3).startswith("Files: ")


def test_the_dialogs_ways_can_be_limited_or_turned_off():
    """R: test-data-source.R › the dialog's ways can be limited or turned off"""
    assert data_source.dialog_kinds(True) == ["study", "bundled", "synthetic", "folder", "upload"]
    assert data_source.dialog_kinds(False) == []
    assert data_source.dialog_kinds(["upload", "bundled"]) == ["bundled", "upload"]
    assert data_source.dialog_kinds(["study", "folder"]) == ["study", "folder"]
    with pytest.raises(ValueError, match="data_dialog"):
        data_source.dialog_kinds("excel")


def test_the_dialogs_inputs_become_a_data_configuration(tmp_path):
    """R: test-data-source.R › the dialog's inputs become a data configuration"""
    assert data_source.config_from_input("bundled", {})["source"] == "bundled"
    s = data_source.config_from_input("synthetic", {"n": 25, "seed": 9})
    assert s["synthetic"]["N"] == 25 and s["synthetic"]["seed"] == 9
    # no seed: a seed of its own (the same data can be drawn again)
    r = data_source.config_from_input("synthetic", {"n": None, "seed": None})
    assert isinstance(r["synthetic"]["seed"], int) and r["synthetic"]["N"] == 400
    with pytest.raises(DialogError, match="whole number"):
        data_source.config_from_input("synthetic", {"n": 2.5})
    with pytest.raises(DialogError, match="Enter the folder"):
        data_source.config_from_input("folder", {"dir": ""})
    with pytest.raises(DialogError, match="no such folder"):
        data_source.config_from_input("folder", {"dir": "/no/such/folder"})
    assert data_source.config_from_input("folder", {"dir": str(tmp_path)})["source"] == "files"


def test_the_dialogs_sample_study_becomes_a_study_on_the_bundled_or_fresh_patients():
    """R: test-data-source.R › the dialog's sample study becomes a study on the bundled or fresh patients"""
    s = data_source.config_from_input("study", {"study": "cardiology", "arms": "", "patients": None, "effect": "stronger", "study_seed": None})
    assert s["source"] == "bundled"
    assert s["study"]["id"] == "cardiology" and s["study"]["effect"] == "stronger"
    assert s["study"]["arms"] == 3  # as designed
    assert s["study"]["patients"] is None  # the study's own number
    s2 = data_source.config_from_input("study", {"study": "oncology", "arms": "2", "patients": 150, "study_seed": 4})
    assert s2["source"] == "bundled" and s2["study"]["arms"] == 2 and s2["study"]["patients"] == 150 and s2["study"]["seed"] == 4
    # more patients than the bundled 400: freshly drawn ones
    s3 = data_source.config_from_input("study", {"study": "metabolic", "patients": 600})
    assert s3["source"] == "synthetic" and s3["synthetic"]["N"] == 600 and s3["study"]["id"] == "metabolic"
    with pytest.raises(DialogError, match="at least 10"):
        data_source.config_from_input("study", {"patients": 5})
    with pytest.raises(DialogError, match="whole number"):
        data_source.config_from_input("study", {"patients": 50.5})


def test_uploaded_files_are_kept_in_a_folder_of_their_own_under_their_names(local_options):
    """R: test-data-source.R › uploaded files are kept in a folder of their own, under their names"""
    files = [("adsl.csv", b"USUBJID\nS01\n"), ("notes.txt", b"x\n")]
    cfg = data_source.config_from_input("upload", {"files": files})
    assert cfg["source"] == "files"
    from pathlib import Path
    assert [p.name for p in Path(cfg["data_dir"]).iterdir()] == ["adsl.csv"]
    assert data_source.is_upload_dir(cfg["data_dir"])
    assert app.data_label(cfg) == "Uploaded files"
    with pytest.raises(DialogError, match="None of these files"):
        data_source.save_uploads(files[1:])
    with pytest.raises(DialogError, match="Choose the files"):
        data_source.save_uploads(None)


def test_each_session_gets_the_app_of_its_data_else_the_default_one(local_options):
    """R: test-data-source.R › each session gets the app of its data (?data=...), else the default one"""
    default = {"ui": lambda request: "<div>default</div>"}
    other = {"ui": lambda request: "<div>other</div>"}
    pipeline.THE["data_keys"] = {"k1": {"config": {"source": "bundled"}, "warnings": []}}
    build = lambda config: other  # noqa: E731
    # the page of a request: the app of its ?data= key (the host's pages ask data_app() for it)
    page = lambda request: data_source.data_app(data_source.request_data_key(request), default, build).app["ui"](request)  # noqa: E731
    assert "default" in page({"QUERY_STRING": ""})
    assert "other" in page({"QUERY_STRING": "?data=k1"})
    # a key no longer known (the host restarted): the default data, said so
    lost = data_source.data_app("gone", default, build)
    assert lost.lost is True and lost.key is None
    assert data_source.data_app("k1", default, build).key == "k1"
    assert data_source.request_data_key({"QUERY_STRING": "?data=k1&x=2"}) == "k1"
    assert data_source.request_data_key({"QUERY_STRING": ""}) is None


def test_the_page_is_kept_per_data_data_pages_are_served_from_memory_too(local_options):
    """R: test-data-source.R › the page is kept per data: ?data=... pages are served from memory too"""
    pipeline.THE["data_keys"] = {"k1": {"config": {"source": "bundled"}}}
    n = {"k": 0}

    def ui(request):
        n["k"] += 1
        return f"<div>{request['QUERY_STRING']}</div>"
    fast = app.fast_ui(ui)
    fast({"QUERY_STRING": ""})
    fast({"QUERY_STRING": "?data=k1"})
    fast({"QUERY_STRING": "?data=k1"})
    fast({"QUERY_STRING": ""})
    assert n["k"] == 2
    fast({"QUERY_STRING": "?data=k1&_state_id_=b"})
    assert n["k"] == 3
    # data this session does not know: built every time (never kept)
    fast({"QUERY_STRING": "?data=unknown"})
    fast({"QUERY_STRING": "?data=unknown"})
    assert n["k"] == 5


def test_the_data_badge_opens_the_dialog_the_dialog_offers_the_ways_allowed():
    """R: test-data-source.R › the data badge opens the dialog; the dialog offers the ways allowed"""
    from zeal import host
    page = host._page("x", "", [], [], {"page": "board"})
    assert 'id="zl-data-btn"' in page
    d = data_source.dialog_state({"source": "bundled"}, ["bundled", "upload"])
    assert d["kinds"] == ["bundled", "upload"] and "folder" not in d["kinds"]
    assert d["default"] is False  # already the app's data: no way back to offer
    s = data_source.dialog_state({"source": "synthetic", "synthetic": {"seed": 1, "N": 400}}, key="k")
    assert s["default"] is True and s["selected"] == "synthetic"
    # the sample studies: the six of them, the one now checked
    st = data_source.dialog_state({"source": "bundled", "study": {"id": "neurology"}})
    assert [x["title"] for x in st["studies"]] == [p["title"] for p in studies.studies().values()]
    assert st["study"] == "neurology" and st["selected"] == "study"
    js = (WWW / "zeal_shell.js").read_text()
    assert '"/api/data/source"' in js and "switchData" in js and 'data-act="default"' in js
    assert "db.addEventListener(\"click\", dataDialog)" in js


def test_loading_data_in_the_dialog_builds_the_app_first_and_keeps_the_disk_cache(local_options):
    """R: test-data-source.R › loading data in the dialog builds the app first, and keeps the disk cache"""
    disk = local_options / "cache" / "zeal_adam.pkl"
    pipeline.load_data("bundled")
    before = hashlib.md5(disk.read_bytes()).hexdigest()
    res = data_source.data_prepare(ingest.source_config("bundled", study={"id": "immunology"}))
    assert len(res["key"]) == 16 and all(c in "0123456789abcdef" for c in res["key"])
    assert data_source.data_entry(res["key"])["config"]["study"]["id"] == "immunology"
    assert hashlib.md5(disk.read_bytes()).hexdigest() == before
    chosen = data_source.data_app(res["key"], {"ui": None})
    assert chosen.key == res["key"]
    assert isinstance(chosen.app, app.App) and chosen.app.data["ADSL"]["STUDYID"].iloc[0] == "LUM-IMM-304"
