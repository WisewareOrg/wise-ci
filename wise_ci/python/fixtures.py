"""The valid repository `python` judges `passed`; never shipped."""

import subprocess
import sys
from pathlib import Path

import wise_ci
from wise_ci._testing.repo import FixtureRepo

MODULE_TEXT = '''"""A module every tool passes."""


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


TEST_TEXT = '''"""Tests every tool passes."""

import clean


def test_add() -> None:
    """Adding two numbers gives their sum."""
    assert clean.add(1, 2) == 3
'''


def build_valid(repo: FixtureRepo) -> None:
    """Write a Python project whose one test covers it, with its lock and a `.venv` for ty; a second call keeps both.

    The `.venv` can import `wise_ci`, as a repository running the `reqs` hook does.

    Args:
        repo: The repository to write into.
    """
    repo.write(
        "pyproject.toml",
        '[project]\nname = "fixture"\nversion = "0"\nrequires-python = ">=3.12"\n\n'
        '[dependency-groups]\ndev = ["pytest", "pytest-cov"]\n',
    )
    repo.write(".gitignore", ".venv/\n")
    repo.write("clean.py", MODULE_TEXT)
    repo.write("clean_test.py", TEST_TEXT)
    repo.run("uv", "lock", "-q")
    repo.track("uv.lock")
    repo.run("uv", "venv", "-q", "--allow-existing", "--python", sys.executable, ".venv")
    venv_python = repo.root / ".venv" / "bin" / "python"
    purelib = subprocess.run(
        [venv_python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    (Path(purelib) / "wise_ci.pth").write_text(f"{Path(wise_ci.__file__).resolve().parents[1]}\n")
