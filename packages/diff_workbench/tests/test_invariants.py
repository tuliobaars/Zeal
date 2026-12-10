# SPDX-License-Identifier: MIT
"""Negative / metamorphic invariants of the diff engine, checked on every bundled dataset shape
(ADSL, ADAE, the 17 prepared domains, and Lumen story datasets):

* a dataset compared with a copy of itself PASSES with zero differences;
* row order and column order never matter;
* one mutation beyond tolerance is reported exactly once, at the mutated key and column;
  one within tolerance is reported zero times but counted as "equal within tolerance";
* a changed key shows as exactly one removed + one added record; a dropped row as one removed;
* swapping baseline and candidate mirrors the result.

Plus source hygiene: no eval/exec, no network clients, no external URLs in shipped assets.
"""
from __future__ import annotations

import ast
import random
import re
from pathlib import Path

import pytest

from diff_workbench.diff_engine import diff_tables
from diff_workbench.domains import PREPARED_DOMAINS, generate_study_scenario, get_domain
from diff_workbench.lumen import LUMEN_KEYS, read_lumen_story
from diff_workbench.models import DatasetTable
from diff_workbench.resources import LUMEN_STUDIES_DIR

REPO = Path(__file__).resolve().parent.parent
KEYS = {"ADSL": ("USUBJID",), "ADAE": ("RECORD_ID",)}


def _datasets() -> dict[str, tuple[DatasetTable, tuple[str, ...]]]:
    base, _, _ = generate_study_scenario(list(PREPARED_DOMAINS), n_subjects=10, seed=7)
    out = {name: (table, KEYS.get(name) or tuple(get_domain(name).key_columns)) for name, table in base.items()}
    story = read_lumen_story(LUMEN_STUDIES_DIR / "oncology.html").to_adam(datasets=["ADSL", "ADAE", "ADLB", "ADTTE"])
    for name, table in story.items():
        small = DatasetTable(name=table.name, columns=table.columns, rows=table.rows[:300], labels=table.labels)
        keys = LUMEN_KEYS[name]
        out[f"LUMEN-{name}"] = (small, (keys,) if isinstance(keys, str) else tuple(keys))
    return out


DATASETS = _datasets()
NAMES = sorted(DATASETS)


def _copy(table: DatasetTable) -> DatasetTable:
    return DatasetTable(name=table.name, columns=list(table.columns), rows=[dict(r) for r in table.rows])


def _shuffled(table: DatasetTable, seed: int) -> DatasetTable:
    rng = random.Random(seed)
    rows = [dict(r) for r in table.rows]
    rng.shuffle(rows)
    cols = list(table.columns)
    rng.shuffle(cols)
    return DatasetTable(name=table.name, columns=cols, rows=[{c: r[c] for c in cols} for r in rows])


def _signature(result) -> tuple:
    cells = sorted((c.key, c.column, c.kind) for c in result.cell_diffs)
    return (result.verdict, tuple(cells), tuple(sorted(result.added_keys)), tuple(sorted(result.removed_keys)),
            result.matched_rows, result.changed_rows)


def _pick(table: DatasetTable, keys: tuple[str, ...], seed: int, numeric: bool | None = None):
    """A (row index, column) with a value that can be mutated (optionally: a non-zero number)."""
    rng = random.Random(seed)
    cells = [(i, c) for i, r in enumerate(table.rows) for c in table.columns if c not in keys]
    rng.shuffle(cells)
    for i, c in cells:
        v = table.rows[i][c]
        is_num = isinstance(v, (int, float)) and not isinstance(v, bool)
        if numeric is None or (numeric and is_num and v != 0) or (numeric is False and isinstance(v, str) and v):
            return i, c
    return None


@pytest.mark.parametrize("name", NAMES)
def test_self_diff_passes_and_order_is_irrelevant(name):
    table, keys = DATASETS[name]
    same = diff_tables(table, _copy(table), key_column=keys)
    assert same.verdict == "PASS" and not same.cell_diffs and not same.row_diffs, name
    assert same.matched_rows == same.unchanged_rows == len({tuple(r[k] for k in keys) for r in table.rows})
    for seed in (1, 2):
        shuffled = diff_tables(table, _shuffled(table, seed), key_column=keys)
        assert _signature(shuffled) == _signature(same), (name, seed)


@pytest.mark.parametrize("name", NAMES)
def test_a_single_mutation_is_reported_exactly_once_wherever_it_is(name):
    table, keys = DATASETS[name]
    for seed in range(3):
        i, col = _pick(table, keys, seed)
        cand = _copy(table)
        v = cand.rows[i][col]
        if isinstance(v, bool) or v is None:
            cand.rows[i][col] = "MUTATED"
        elif isinstance(v, (int, float)):
            cand.rows[i][col] = v + abs(v) * 0.5 + 1
        else:
            cand.rows[i][col] = f"{v}_X"
        res = diff_tables(table, cand, key_column=keys)
        want_key = "|".join("" if table.rows[i][k] is None else str(table.rows[i][k]) for k in keys)
        assert [(c.key, c.column) for c in res.cell_diffs] == [(want_key, col)], (name, seed, col)
        assert res.changed_rows == 1 and not res.added_keys and not res.removed_keys, (name, seed)
        # the same mutation in a shuffled candidate, and mirrored baseline/candidate
        assert _signature(diff_tables(table, _shuffled(cand, seed + 10), key_column=keys)) == _signature(res)
        mirrored = diff_tables(cand, table, key_column=keys)
        assert [(c.key, c.column) for c in mirrored.cell_diffs] == [(want_key, col)]


@pytest.mark.parametrize("name", NAMES)
def test_within_tolerance_noise_is_counted_not_reported(name):
    table, keys = DATASETS[name]
    picked = _pick(table, keys, 5, numeric=True)
    if picked is None:
        pytest.skip(f"{name} has no non-zero numeric non-key value")
    i, col = picked
    cand = _copy(table)
    cand.rows[i][col] = float(cand.rows[i][col]) * (1 + 1e-9)
    strict = diff_tables(table, cand, key_column=keys, abs_tol=0.0)
    assert [(c.column) for c in strict.cell_diffs] == [col]
    tolerant = diff_tables(table, cand, key_column=keys, tolerances={col: {"rel_tol": 1e-6}})
    assert tolerant.verdict == "PASS" and not tolerant.cell_diffs
    assert tolerant.by_variable[col].within_tolerance == 1


@pytest.mark.parametrize("name", NAMES)
def test_key_changes_and_dropped_rows_are_added_removed_records(name):
    table, keys = DATASETS[name]
    rng = random.Random(3)
    i = rng.randrange(len(table.rows))
    dropped = _copy(table)
    gone = dropped.rows.pop(i)
    res = diff_tables(table, dropped, key_column=keys)
    want = "|".join("" if gone[k] is None else str(gone[k]) for k in keys)
    if sum(1 for r in table.rows if all(r[k] == gone[k] for k in keys)) == 1:
        assert res.removed_keys == [want] and not res.added_keys and not res.cell_diffs, name
    rekeyed = _copy(table)
    last = keys[-1]
    rekeyed.rows[i][last] = f"{rekeyed.rows[i][last]}-NEW"
    res = diff_tables(table, rekeyed, key_column=keys)
    assert len(res.added_keys) == 1 and len(res.removed_keys) == 1 and not res.cell_diffs, name
    mirrored = diff_tables(rekeyed, table, key_column=keys)
    assert mirrored.added_keys == res.removed_keys and mirrored.removed_keys == res.added_keys


# ---------------------------------------------------------------------------
# Hygiene
# ---------------------------------------------------------------------------

SHIPPED_TEXT = [p for p in [*REPO.joinpath("diff_workbench").rglob("*.py"), *REPO.joinpath("web").rglob("*"),
                            *REPO.joinpath("fixtures").rglob("*"), REPO / "index.html"]
                if p.is_file() and "__pycache__" not in p.parts]


def test_no_eval_exec_or_network_clients_in_the_package():
    banned_calls = {"eval", "exec", "compile", "__import__"}
    banned_modules = {"urllib.request", "http.client", "ftplib", "smtplib", "requests", "socket", "ssl"}
    for path in REPO.joinpath("diff_workbench").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id not in banned_calls, f"{path.name}:{node.lineno} calls {node.func.id}()"
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name not in banned_modules, f"{path.name} imports {alias.name}"
            if isinstance(node, ast.ImportFrom) and node.module:
                assert node.module not in banned_modules, f"{path.name} imports from {node.module}"


def test_no_external_urls_in_shipped_code_web_assets_or_fixtures():
    allowed = ("http://www.w3.org/", "http://127.0.0.1", "http://localhost", "http://{")  # {: f-string of the local address
    for path in SHIPPED_TEXT:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        urls = [u for u in re.findall(r"https?://[^\s\"'<>)\\]+", text) if not u.startswith(allowed)]
        assert urls == [], f"{path.relative_to(REPO)}: {urls[:5]}"


def test_web_code_never_calls_eval_or_loads_remote_scripts():
    js = (REPO / "web" / "diff_viewer.js").read_text(encoding="utf-8")
    assert not re.search(r"\beval\s*\(|new Function\s*\(|document\.write\s*\(", js)
    assert "http" not in re.sub(r"http://www\.w3\.org/2000/svg", "", js).replace("https?", "")
