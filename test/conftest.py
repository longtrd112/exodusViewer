"""Shared fixtures for the Exodus viewer test suite."""
from __future__ import annotations
from pathlib import Path

import pytest

from ..src.reader import ExodusReader


@pytest.fixture(scope="session")
def exo_path() -> Path:
    """Path to the committed small Exodus fixture."""
    return Path(__file__).resolve().parent / "test_component_1.exo"


@pytest.fixture(scope="session")
def reader(exo_path) -> ExodusReader:
    """A live ExodusReader for the fixture (constructed once)."""
    return ExodusReader(exo_path)


@pytest.fixture(scope="session")
def data0(reader):
    """ExodusData for timestep 0 of the fixture."""
    return reader.load_timestep(0)
