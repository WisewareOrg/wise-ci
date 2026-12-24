"""The one valid Python project every Python check's valid repository starts from; never shipped.

It is dependency-free, so a lock over it needs no package. `build` writes the project; `pyproject` is the one
renderer of its `pyproject.toml`. Its ruff tables are the shipped `ruff-floor.toml`, never a retyped copy.

Its own tests reach every line and branch of its product code: a unit test beside `clean.py`, an integration test
with no unit of its own that runs a module with `-m`, an extensionless script and a joined worker as children, a
shared fixture in `conftest.py`, a mock that records calls and a helper whose failure path is one assert. A test
passes the environment and interpreter through to a child, so each child is measured.
"""

from pathlib import Path

from wise_ci._testing.repo import FixtureRepo

FLOOR_FILE = Path(__file__).resolve().parents[1] / "python" / "ruff-floor.toml"

PYPROJECT = "pyproject.toml"
GITIGNORE = ".gitignore"
GITIGNORE_TEXT = ".venv/\n"
PYTHON_VERSION = ".python-version"
PYTHON_VERSION_TEXT = (Path(__file__).resolve().parents[2] / ".python-version").read_text(encoding="utf-8")
MODULE = "clean.py"
MODULE_TEXT = '''"""A module every tool passes."""

import subprocess


def status() -> None:
    """Run git status by its bare name, the call the shared project holds valid.

    Raises:
        subprocess.CalledProcessError: The command exited non-zero.
    """
    subprocess.run(["git", "status"], check=True)


def add(a: int, b: int) -> int:
    """Add two numbers.

    Args:
        a: The first number.
        b: The second number.

    Returns:
        The sum.
    """
    return a + b
'''

CONFTEST = "conftest.py"
CONFTEST_TEXT = '''"""Fixtures shared by the project's tests."""

import pytest


@pytest.fixture
def pair() -> tuple[int, int]:
    """Two numbers to add.

    Returns:
        The pair.
    """
    return (2, 3)
'''
UNIT_TEST = "clean_test.py"
UNIT_TEST_TEXT = '''"""Tests of `clean`, beside it."""

import subprocess

import pytest

import clean


def test_add_returns_the_sum(pair: tuple[int, int]) -> None:
    """Two numbers add.

    Args:
        pair: The shared pair of numbers.
    """
    assert clean.add(*pair) == 5


def test_status_runs_git_status_by_its_bare_name(monkeypatch: pytest.MonkeyPatch) -> None:
    """`status` starts `git status`, recorded by a mock so the test judges the call.

    Args:
        monkeypatch: The case's patcher.
    """
    calls: list[list[str]] = []

    def record(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        """Record one call and report success.

        Args:
            command: The command.
            **_kwargs: The call's keyword arguments.

        Returns:
            A successful completed process.
        """
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", record)

    clean.status()

    assert calls == [["git", "status"]]
'''
INTEGRATION_TEST = "integration_test.py"
INTEGRATION_TEST_TEXT = '''"""Tests that run the project's code as children, with no unit of their own."""

import multiprocessing
import os
import subprocess
import sys
from pathlib import Path

import pool

ROOT = Path(__file__).resolve().parent


def run_child(*argv: str) -> str:
    """Run a Python child under this interpreter and environment, and return what it printed.

    Args:
        *argv: The interpreter's arguments.

    Returns:
        The child's standard output.
    """
    done = subprocess.run(
        [sys.executable, *argv], capture_output=True, text=True, cwd=ROOT, env=os.environ, check=False
    )
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_a_module_run_with_dash_m_prints_its_line() -> None:
    """A child started with `-m` runs the module."""
    assert run_child("-m", "by_module") == "by module\\n"


def test_an_extensionless_script_prints_its_line() -> None:
    """A child started on the script runs it."""
    assert run_child("bin/greet") == "greet\\n"


def test_a_joined_worker_exits_cleanly() -> None:
    """A worker process runs its function and is joined."""
    worker = multiprocessing.get_context("spawn").Process(target=pool.work)
    worker.start()
    worker.join()
    assert worker.exitcode == 0


def test_the_token_is_not_in_the_environment() -> None:
    """The measured run is given no `GITHUB_TOKEN`."""
    assert "GITHUB_TOKEN" not in os.environ
'''
BY_MODULE = "by_module.py"
BY_MODULE_TEXT = '''"""A module only `python -m by_module` reaches."""

print("by module")
'''
POOL = "pool.py"
POOL_TEXT = '''"""A function only a joined worker process runs."""


def work() -> None:
    """Sum some squares, as a worker would."""
    assert sum(n * n for n in range(4)) == 14
'''
SCRIPT = "bin/greet"
SCRIPT_TEXT = '''#!/usr/bin/env python3
"""An extensionless script a test runs."""

print("greet")
'''
STUB = "stub.pyi"
STUB_TEXT = '''"""A stub no code can run."""

def stubbed() -> int:
    """Return an int.

    Returns:
        An int.
    """
'''

# Every Python file the project holds, by path: the module, its tests, a script and a stub.
PYTHON_FILES = {
    MODULE: MODULE_TEXT,
    CONFTEST: CONFTEST_TEXT,
    UNIT_TEST: UNIT_TEST_TEXT,
    INTEGRATION_TEST: INTEGRATION_TEST_TEXT,
    BY_MODULE: BY_MODULE_TEXT,
    POOL: POOL_TEXT,
    SCRIPT: SCRIPT_TEXT,
    STUB: STUB_TEXT,
}


def floor_text() -> str:
    """Read the floor's `[tool.ruff]` tables as the shipped file holds them.

    Returns:
        The text of `wise_ci/python/ruff-floor.toml`.
    """
    return FLOOR_FILE.read_text(encoding="utf-8")


def pyproject(*, requires: str | None = ">=3.12", tail: str = "") -> str:
    """Render `pyproject.toml`, floor-conformant by default.

    Args:
        requires: The `requires-python` value, or None to omit the key.
        tail: Text appended after the ruff tables.

    Returns:
        The `pyproject.toml` text.
    """
    project = '[project]\nname = "fixture"\nversion = "0"\n'
    if requires is not None:
        project += f'requires-python = "{requires}"\n'
    return f"{project}\n{floor_text()}\n{tail}"


def build(repo: FixtureRepo) -> None:
    """Write the floor-conformant `pyproject.toml`, the `.gitignore`, the interpreter pin and the clean project.

    Args:
        repo: The repository to write into.
    """
    repo.write(PYPROJECT, pyproject())
    repo.write(GITIGNORE, GITIGNORE_TEXT)
    repo.write(PYTHON_VERSION, PYTHON_VERSION_TEXT)
    for path, text in PYTHON_FILES.items():
        repo.write(path, text)
