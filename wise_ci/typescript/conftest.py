"""The session fixture the `typescript` coverage tests share."""

import fcntl
import os
import subprocess
from pathlib import Path

import pytest

from wise_ci import _npm, _steps

PACKAGE = _steps.PACKAGE / "_testing" / "typescript_package"


@pytest.fixture(scope="session")
def installed_package(cache_home: Path) -> Path:
    """Install the test package's lock and its Playwright's Chromium, once across the xdist workers.

    Args:
        cache_home: The session's cache home, which every worker shares and where Playwright keeps its browsers.

    Returns:
        The directory holding the package's `package.json`, `package-lock.json` and `node_modules`.
    """
    home = cache_home.parent / "typescript-package-home"
    with open(cache_home.parent / "typescript-package.lock", "w") as lock, pytest.MonkeyPatch.context() as monkeypatch:
        fcntl.flock(lock, fcntl.LOCK_EX)
        home.mkdir(exist_ok=True)
        monkeypatch.setenv("HOME", str(home))
        installed = _npm.install(PACKAGE)
        subprocess.run(
            [installed / "node_modules/.bin/playwright", "install", "chromium"],
            env={**os.environ, "PATH": _npm.child_env()["PATH"]},
            check=True,
        )
    return installed
