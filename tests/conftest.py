# SPDX-License-Identifier: MIT
import json
import os
import tempfile

import pytest

# the tests' own caches and uploads: never the user's (~/.cache/zeal)
_TMP = tempfile.mkdtemp(prefix="zeal-tests-")
os.environ.setdefault("ZEAL_CACHE_DIR", os.path.join(_TMP, "cache"))
os.environ.setdefault("ZEAL_UPLOAD_DIR", os.path.join(_TMP, "uploads"))
os.environ.setdefault("ZEAL_STATE_DIR", os.path.join(_TMP, "state"))  # the team's database: never the project's instance/
os.environ.setdefault("ZEAL_PBKDF2_ITER", "2000")  # password hashing, fast for the tests (the host's default: 240,000)

from zeal import adam, fixtures, graph, pipelines
from zeal.paths import FIXTURES


@pytest.fixture(scope="session")
def sdtm():
    return fixtures.read_sdtm(FIXTURES)


@pytest.fixture(scope="session")
def spec():
    return adam.adsl_spec()


@pytest.fixture(scope="session")
def run_adsl(sdtm):
    return graph.run(pipelines.adsl_graph(), sdtm)


@pytest.fixture(scope="session")
def adsl(run_adsl):
    assert run_adsl.result is not None, json.dumps(run_adsl.status["nodes"], indent=1)
    return run_adsl.result


@pytest.fixture(scope="session")
def by_subject(adsl):
    return adsl.set_index("SUBJID", drop=False)


@pytest.fixture(scope="session")
def run_study(sdtm):
    return graph.run(pipelines.study_graph(), sdtm)


@pytest.fixture(scope="session")
def adae(run_study):
    assert run_study.result is not None, json.dumps(run_study.status["nodes"], indent=1)
    return run_study.result


@pytest.fixture(scope="session")
def adae_spec():
    return adam.spec_of("ADAE")


@pytest.fixture(scope="session")
def run_lab(sdtm):
    return graph.run(pipelines.lab_study_graph(), sdtm)


@pytest.fixture(scope="session")
def adlb(run_lab):
    assert run_lab.result is not None, json.dumps(run_lab.status["nodes"], indent=1, default=str)
    return run_lab.result


@pytest.fixture(scope="session")
def adlb_spec():
    return adam.spec_of("ADLB")
