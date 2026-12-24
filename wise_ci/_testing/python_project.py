"""The one valid Python project every Python check's valid repository starts from; never shipped.

It is dependency-free, so a lock over it needs no package. `build` writes the project; `pyproject` is the one
renderer of its `pyproject.toml`. Its ruff tables are the shipped `ruff-floor.toml`, never a retyped copy.
"""

from pathlib import Path

from wise_ci._testing.repo import FixtureRepo

FLOOR_FILE = Path(__file__).resolve().parents[1] / "python" / "ruff-floor.toml"

PYPROJECT = "pyproject.toml"
GITIGNORE = ".gitignore"
GITIGNORE_TEXT = ".venv/\n"
PYTHON_VERSION = ".python-version"
PYTHON_VERSION_TEXT = "3.13.2\n"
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
    """Write the floor-conformant `pyproject.toml`, the `.gitignore`, the interpreter pin and one clean module.

    Args:
        repo: The repository to write into.
    """
    repo.write(PYPROJECT, pyproject())
    repo.write(GITIGNORE, GITIGNORE_TEXT)
    repo.write(PYTHON_VERSION, PYTHON_VERSION_TEXT)
    repo.write(MODULE, MODULE_TEXT)
