"""Runs the org Python gate against the repository at the working directory.

The tools and their order are in the check's README; every tool runs every time. A
`python: <name>` header precedes each tool's own output. interrogate and pydoclint receive
every tracked `.py` file; ruff and ty honour `.gitignore`. ty checks against `./.venv`; with none it
prints `not judged — ...` instead of running. The verdict is not judged if any tool was not judged,
else failed if any tool failed. A repository tracking no `.py` file has nothing to judge: it prints a
"no Python" line and no tool runs.
"""

import subprocess
import sys
from pathlib import Path

from wise_ci._runner import Verdict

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


def file_set() -> list[str]:
    """List the repository's tracked Python files.

    Returns:
        The tracked `.py` paths of the repository at the working directory.
    """
    listing = subprocess.run(["git", "ls-files", "-z", "*.py"], capture_output=True, text=True, check=True).stdout
    return [name for name in listing.split("\0") if name]


def main() -> Verdict:
    """Run every tool under its header.

    A tool's stderr is merged into stdout so its text stays under its own header.

    Returns:
        NOTHING_TO_JUDGE for a repository with no tracked Python, NOT_JUDGED if a tool could not run, FAILED if
        any tool failed, else PASSED.
    """
    tracked = file_set()
    if not tracked:
        print(f"{NAME}: no Python — no tracked .py files.")
        return Verdict.NOTHING_TO_JUDGE
    tools = (
        ("ruff check", [_tool("ruff"), "check"]),
        ("ruff format", [_tool("ruff"), "format", "--check"]),
        ("interrogate", [_tool("interrogate"), "--fail-under", "100", "-vv", "--omit-covered-files", *tracked]),
        ("pydoclint", [_tool("pydoclint"), *_PYDOCLINT_OPTIONS, *tracked]),
        ("ty", [_tool("ty"), "check", "--python", str(VENV)]),
    )
    failed = False
    not_judged = False
    for name, command in tools:
        print(f"{NAME}: {name}", flush=True)
        if name == "ty" and not VENV.is_dir():
            print(f"not judged — no .venv at ./{VENV}; run uv sync first", flush=True)
            not_judged = True
        else:
            failed |= subprocess.run(command, stderr=subprocess.STDOUT).returncode != 0
    if not_judged:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if failed else Verdict.PASSED
