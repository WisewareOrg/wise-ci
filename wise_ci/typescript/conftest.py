"""The session fixture the `typescript` coverage tests share."""

import os
import subprocess
from pathlib import Path

import pytest

from wise_ci import _npm, _steps
from wise_ci._testing.npm import installing

PACKAGE = _steps.PACKAGE / "_testing" / "typescript_package"


@pytest.fixture(scope="session")
def installed_package(cache_home: Path) -> Path:
    """Install the test package's lock and its Playwright's Chromium, once across the xdist workers.

    Args:
        cache_home: The session's cache home, which every worker shares and where Playwright keeps its browsers.

    Returns:
        The directory holding the package's `package.json`, `package-lock.json` and `node_modules`.
    """
    with installing(cache_home.parent):
        installed = _npm.install(PACKAGE)
        subprocess.run(
            [installed / "node_modules/.bin/playwright", "install", "chromium"],
            env={**os.environ, "PATH": _npm.child_env()["PATH"]},
            check=True,
        )
    return installed
