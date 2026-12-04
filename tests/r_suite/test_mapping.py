# SPDX-License-Identifier: MIT
"""Every test of the R app's suite has its Python counterpart here, exactly
one, and MAPPING.md says which (tools/r_suite_mapping.py)."""
import importlib.util
import json
from pathlib import Path

ZEAL = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("r_suite_mapping", ZEAL / "tools" / "r_suite_mapping.py")
M = importlib.util.module_from_spec(spec)
spec.loader.exec_module(M)


def test_every_r_test_has_exactly_one_python_counterpart():
    inv = json.loads(M.INVENTORY.read_text(encoding="utf-8"))
    assert len(inv) == 230 and len({(r["file"], r["test"]) for r in inv}) == 230
    cp = M.counterparts()
    missing = [f"{r['file']} › {r['test']}" for r in inv if (r["file"], r["test"]) not in cp]
    assert missing == [], "R tests without a Python counterpart:\n" + "\n".join(missing)
    twice = {k: v for k, v in cp.items() if len(v) > 1}
    assert twice == {}, twice
    unknown = [k for k in cp if k not in {(r["file"], r["test"]) for r in inv}]
    assert unknown == [], f"docstrings naming no R test: {unknown}"


def test_one_module_per_r_file():
    inv = json.loads(M.INVENTORY.read_text(encoding="utf-8"))
    for rf in {r["file"] for r in inv}:
        mod = M.SUITE / ("test_" + rf[len("test-"):-len(".R")].replace("-", "_") + ".py")
        assert mod.exists(), rf
        assert all(p.startswith(f"tests/r_suite/{mod.name}::") for (f, _), ps in M.counterparts().items() if f == rf for p in ps), rf


def test_the_mapping_is_up_to_date():
    assert (M.SUITE / "MAPPING.md").read_text(encoding="utf-8") == M.markdown(), "python tools/r_suite_mapping.py"
