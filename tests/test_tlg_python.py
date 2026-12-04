# SPDX-License-Identifier: MIT
"""The Python export of the canvas (zeal.tlg.pyexport, "Show Python"):
for every TLG and cardinal template, the script written from its graph,
run with plain Python (zeal.tlg.api), gives exactly the table, listing or
graph the interpreter gives from the R code."""
import pytest

from zeal.r.graph import graph_from_code
from zeal.tlg import data, library, pyexport
from zeal.tlg import run as tlgrun

from zeal.tlg import templates_py

CASES = templates_py.cases()


@pytest.fixture(scope="module")
def ds():
    return data.study()


@pytest.mark.parametrize("tid,g,code", CASES, ids=[c[0] for c in CASES])
def test_the_python_export_gives_the_same_result(tid, g, code, ds):
    # the script committed in zeal/library/templates_py/ is the one the blocks give
    src = (templates_py.FOLDER / templates_py.file_of(tid)).read_text(encoding="utf-8")
    assert src == "# SPDX-License-Identifier: MIT\n" + templates_py.script(tid, g, code), "python -m zeal templates-py"
    assert "# Zeal: " in src and "from zeal.tlg import api as z" in src
    compile(src, tid, "exec")
    ns = {}
    exec(compile(src.replace("print(z.text(", "_out = (z.text("), tid, "exec"), ns)
    _, ref = tlgrun.run_code(code, ds)
    want = tlgrun.to_text(ref)
    got = ns["_out"]
    assert got == want


def test_a_script_reads_like_python():
    src = pyexport.to_python(library.template("AET02")["graph"], "AET02")
    assert "adae = z.filter(ADAE, 'SAFFL == \"Y\"', 'ANL01FL == \"Y\"')" in src
    assert 'lyt = z.count_occurrences(lyt, vars="AEDECOD", indent_mods=-1)' in src
    assert 'scorefun=z.fn("cont_n_allcols")' in src


def test_every_template_is_in_the_library_as_python():
    import json
    idx = json.loads((templates_py.FOLDER / "index.json").read_text())
    assert list(idx) == [c[0] for c in CASES] and len(idx) == 172
    assert sorted(idx.values()) == sorted(p.name for p in templates_py.FOLDER.glob("*.py"))
