"""A copy of the `wise_ci` package under a scratch parent, run in a child, for rows that tamper with shipped files."""

import shutil
import subprocess
import sys
from pathlib import Path

import wise_ci
from wise_ci import _testing


def package_copy(parent: Path) -> Path:
    """Copy the package `wise_ci` into a scratch parent directory.

    Args:
        parent: The scratch parent; created when absent. The copy is `parent / "wise_ci"`.

    Returns:
        The copy's directory.
    """
    parent.mkdir(parents=True, exist_ok=True)
    source = Path(wise_ci.__file__).resolve().parent
    return Path(shutil.copytree(source, parent / "wise_ci", ignore=shutil.ignore_patterns("__pycache__")))


def _working_directory(parent: Path) -> Path:
    """Make the child's own working directory, apart from the copy, so only `PYTHONPATH` finds the copy.

    Args:
        parent: The scratch parent.

    Returns:
        A directory under the parent that holds no package.
    """
    directory = parent / "child-cwd"
    directory.mkdir(exist_ok=True)
    return directory


def run_in_copy(parent: Path, code: str, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
    """Run Python code in a child that imports the copy under `parent`, never the source package.

    Args:
        parent: The scratch parent holding the copy; it is put on the child's `PYTHONPATH`.
        code: The program text, run as `python -c`.
        *args: The program's own arguments, `sys.argv[1:]`.
        **env: Variables set over the test environment.

    Returns:
        The finished child, its streams captured as text.
    """
    return subprocess.run(
        [sys.executable, "-c", code, *args],
        cwd=_working_directory(parent),
        env={**_testing.env(**env), "PYTHONPATH": str(parent)},
        capture_output=True,
        text=True,
        check=False,
    )
