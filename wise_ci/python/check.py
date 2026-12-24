"""Runs the org Python gate against the repository at the working directory.

The tools and their order are in the check's README; every tool runs every time. A
`python: <name>` header precedes each tool's own output. Every tool receives the tracked Python files
by path, so a tracked file under a gitignored path is judged; interrogate receives the `.py` and `.pyi`
members alone. ty checks against `./.venv`; with none it prints `not judged — ...` instead of running.
The verdict is not judged if any tool was not judged, else failed if any tool failed. A repository tracking
no Python file has nothing to judge: it prints a "no Python" line and no tool runs.
"""

import subprocess
import sys
from pathlib import Path

from wise_ci._runner import Verdict
from wise_ci.python.file_set import SUFFIXES, file_set

NAME = __name__.split(".")[1]
CODEQL = {"language": "python", "build-mode": "none"}
VENV = Path(".venv")

_PYDOCLINT_OPTIONS = [
    "--style=google",
    "--arg-type-hints-in-signature=True",
    "--arg-type-hints-in-docstring=False",
    "--check-return-types=False",
    "--skip-checking-short-docstrings=False",
    "--allow-init-docstring=True",
    "--skip-checking-raises=True",
]


def _tool(name: str) -> str:
    """Locate a pinned tool.

    Args:
        name: The tool's executable name.

    Returns:
        The path of the tool installed beside the running interpreter.
    """
    return str(Path(sys.executable).with_name(name))


def main() -> Verdict:
    """Run every tool under its header.

    A tool's stderr is merged into stdout so its text stays under its own header.

    Returns:
        NOTHING_TO_JUDGE for a repository with no tracked Python, NOT_JUDGED if a tool could not run, FAILED if
        any tool failed, else PASSED.
    """
    tracked = list(file_set(Path.cwd()))
    if not tracked:
        print(f"{NAME}: no Python — no tracked .py files.")
        return Verdict.NOTHING_TO_JUDGE
    documented = [name for name in tracked if name.endswith(SUFFIXES)]
    tools = (
        ("ruff check", [_tool("ruff"), "check", *tracked]),
        ("ruff format", [_tool("ruff"), "format", "--check", *tracked]),
        ("interrogate", [_tool("interrogate"), "--fail-under", "100", "-vv", "--omit-covered-files", *documented]),
        ("pydoclint", [_tool("pydoclint"), *_PYDOCLINT_OPTIONS, *tracked]),
        ("ty", [_tool("ty"), "check", "--python", str(VENV), *tracked]),
    )
    failed = False
    not_judged = False
    for name, command in tools:
        print(f"{NAME}: {name}", flush=True)
        if name == "interrogate" and not documented:
            print("no .py or .pyi file to read", flush=True)
        elif name == "ty" and not VENV.is_dir():
            print(f"not judged — no .venv at ./{VENV}; run uv sync first", flush=True)
            not_judged = True
        else:
            failed |= subprocess.run(command, stderr=subprocess.STDOUT).returncode != 0
    if not_judged:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if failed else Verdict.PASSED
