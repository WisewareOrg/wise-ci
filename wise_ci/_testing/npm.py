"""Lets one test worker at a time install Node packages, for the fixtures that install them once per session."""

import fcntl
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

import pytest


@contextmanager
def installing(root: Path) -> Generator[None]:
    """Hold the session's install lock, with `HOME` at a directory of the session's own.

    `npm` reads its user configuration and keeps its download cache under `HOME`, so the machine's own would change
    what a test installs, and a test would write to it.

    Args:
        root: The directory every pytest-xdist worker of the session shares.

    Yields:
        None: Nothing; no other worker installs until the block ends.
    """
    home = root / "npm-home"
    with open(root / "npm-install.lock", "w") as lock, pytest.MonkeyPatch.context() as monkeypatch:
        fcntl.flock(lock, fcntl.LOCK_EX)
        home.mkdir(exist_ok=True)
        monkeypatch.setenv("HOME", str(home))
        yield
