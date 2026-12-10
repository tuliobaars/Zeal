# SPDX-License-Identifier: MIT
"""Shared pytest fixtures for zeal_sdtm test suite."""
from __future__ import annotations

import pytest

from zeal_sdtm import fixtures, graph, runner


@pytest.fixture(scope="session")
def raw_edc():
    return fixtures.read_raw_edc_fixtures()


@pytest.fixture(scope="session")
def sdtm_data():
    return fixtures.read_sdtm_fixtures()


@pytest.fixture(scope="session")
def run_sdtm_study(raw_edc):
    return runner.run(graph.sdtm_study_graph(), raw_edc)


@pytest.fixture(scope="session")
def run_adsl(sdtm_data):
    return runner.run(graph.adsl_graph(), sdtm_data)


@pytest.fixture(scope="session")
def run_study(sdtm_data):
    return runner.run(graph.study_graph(), sdtm_data)
