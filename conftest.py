"""Fixtures shared by every test in the repository."""

import os

import pytest

from wise_checks import _testing


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make `os.environ` equal the one test environment, so a case reads the same in CI and locally.

    Args:
        monkeypatch: The case's environment patcher.
    """
    isolated = _testing.env()
    for name in set(os.environ) - set(isolated):
        monkeypatch.delenv(name)
    for name, value in isolated.items():
        monkeypatch.setenv(name, value)
