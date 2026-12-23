"""Fixtures shared by every test in the repository."""

import fcntl
import os
from collections.abc import Iterator
from pathlib import Path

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


def shared_root(tmp_path_factory: pytest.TempPathFactory, worker_id: str) -> Path:
    """Find the directory every pytest-xdist worker of one session shares.

    Args:
        tmp_path_factory: The session's temporary directory factory.
        worker_id: The xdist worker's id, `master` when not distributed.

    Returns:
        The shared root.
    """
    basetemp = tmp_path_factory.getbasetemp()
    return basetemp if worker_id == "master" else basetemp.parent


@pytest.fixture(autouse=True, scope="session")
def cache_home(tmp_path_factory: pytest.TempPathFactory, worker_id: str) -> Iterator[Path]:
    """Point `XDG_CACHE_HOME` at the session's own cache for the whole session.

    Args:
        tmp_path_factory: The session's temporary directory factory.
        worker_id: The xdist worker's id, `master` when not distributed.

    Yields:
        The session's cache home.
    """
    home = shared_root(tmp_path_factory, worker_id) / "xdg-cache"
    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setenv("XDG_CACHE_HOME", str(home))
        yield home


@pytest.fixture(scope="session")
def npm_cache(tmp_path_factory: pytest.TempPathFactory, worker_id: str, cache_home: Path) -> None:
    """Warm the session cache with every shipped Node lock, once across the xdist workers.

    Args:
        tmp_path_factory: The session's temporary directory factory.
        worker_id: The xdist worker's id, `master` when not distributed.
        cache_home: The session's cache home.
    """
    from wise_checks import _npm, _runner

    root = shared_root(tmp_path_factory, worker_id)
    with open(root / "npm-install.lock", "w") as lock, pytest.MonkeyPatch.context() as monkeypatch:
        fcntl.flock(lock, fcntl.LOCK_EX)
        (root / "npm-home").mkdir(exist_ok=True)
        monkeypatch.setenv("HOME", str(root / "npm-home"))
        for check in _runner.discover(_runner.PACKAGE).checks:
            if (check.path / "package-lock.json").exists():
                _npm.install(check.path)
