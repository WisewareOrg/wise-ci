"""Runs the org Python gate against the repository at the working directory.

The parts and their order are in the check's README; every part runs every time. A
`python: <name>` header precedes each tool's own output. Every tool receives the tracked Python files
by path, so a tracked file under a gitignored path is judged; interrogate receives the `.py` and `.pyi`
members alone. ty checks against `./.venv`; with none it prints `not judged — ...` instead of running.
The verdict is not judged if any tool was not judged, else failed if any tool failed. A repository tracking
no Python file has nothing to judge: it prints a "no Python" line and no tool runs.
"""

import subprocess
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

from wise_ci import _records, _text, _toolchain
from wise_ci._runner import Verdict
from wise_ci.python import floor, toolchain
from wise_ci.python.file_set import SUFFIXES, file_set

NAME = __name__.split(".")[1]
CODEQL = {"language": "python", "build-mode": "none"}
VENV = Path(".venv")
FLOOR_CONFIG = "pyproject.toml"

SETTINGS = Path(__file__).with_name("settings.toml")
TY_SETTINGS = Path(__file__).with_name("ty-settings.toml")


def _tool(name: str) -> str:
    """Locate a pinned tool.

    Args:
        name: The tool's executable name.

    Returns:
        The path of the tool installed beside the running interpreter.
    """
    return str(Path(sys.executable).with_name(name))


def _rule(name: str, judge: Callable[[Path], tuple[str, ...]]) -> Verdict:
    """Print one rule's section: its problems, or the not-judged line when it cannot read what it needs.

    Args:
        name: The rule's part name.
        judge: The rule, over the repository's root.

    Returns:
        FAILED when it printed a problem, NOT_JUDGED when it could not judge, else PASSED.
    """
    print(f"{NAME}: {name}", flush=True)
    try:
        found = judge(Path.cwd())
    except _toolchain.Unreadable as unreadable:
        print(unreadable, flush=True)
        return Verdict.NOT_JUDGED
    for line in found:
        print(line, flush=True)
    return Verdict.FAILED if found else Verdict.PASSED


def _records_problems(texts: Mapping[str, str]) -> tuple[str, ...]:
    """List every record of a form that carries no reason, over the tracked Python files' texts.

    Args:
        texts: Each file's text, by path.

    Returns:
        One line per record, ordered by path, line, then form.
    """
    found: list[tuple[str, int, int, str]] = []
    for path, text in texts.items():
        for place, form in enumerate(_records.Form):
            found.extend(
                (path, line, place, f"{path}:{line}: {form.value} has no reason")
                for line in _records.unexplained(text, form)
            )
    return tuple(line for *_, line in sorted(found))


def _long_line_problems(texts: Mapping[str, str]) -> tuple[str, ...]:
    """List every line LANG-7 forbids, over the tracked Python files' texts.

    Args:
        texts: Each file's text, by path.

    Returns:
        One line per long line, ordered by path then line.
    """
    return tuple(
        f"{path}:{number}: longer than {_text.LINE_LENGTH} characters (LANG-7)"
        for path, text in sorted(texts.items())
        for number in _text.long_lines(text)
    )


def main() -> Verdict:
    """Run the floor and toolchain rules, every tool and the records rule, each under its header.

    A tool's stderr is merged into stdout so its text stays under its own header.

    Returns:
        NOTHING_TO_JUDGE for a repository with no tracked Python, NOT_JUDGED if a part could not run or a tool
        exited with a status other than 0 and 1, FAILED if any part failed, else PASSED.
    """
    tracked = list(file_set(Path.cwd()))
    if not tracked:
        print(f"{NAME}: no Python — no tracked .py files.")
        return Verdict.NOTHING_TO_JUDGE
    decoded = {name: _text.decode(Path(name)) for name in tracked}
    texts = {name: text for name, text in decoded.items() if text is not None}
    undecodable = [name for name, text in decoded.items() if text is None]
    verdicts = [_rule("utf-8", lambda _root: tuple(f"{name}: not UTF-8 (LANG-10)" for name in undecodable))]
    tracked = list(texts)
    documented = [name for name in tracked if name.endswith(SUFFIXES)]
    verdicts += [_rule("floor", floor.problems), _rule("toolchain", toolchain.problems)]
    ruff = _tool("ruff")
    tools = (
        ("ruff check", [ruff, "check", "--config", FLOOR_CONFIG, *tracked]),
        ("ruff format", [ruff, "format", "--check", "--config", FLOOR_CONFIG, *tracked]),
        ("interrogate", [_tool("interrogate"), "-c", str(SETTINGS), "-vv", "--omit-covered-files", *documented]),
        ("pydoclint", [_tool("pydoclint"), "--config", str(SETTINGS), *tracked]),
        ("ty", [_tool("ty"), "check", "--config-file", str(TY_SETTINGS), "--python", str(VENV), *tracked]),
    )
    for name, command in tools:
        print(f"{NAME}: {name}", flush=True)
        if name == "interrogate" and not documented:
            print("no .py or .pyi file to read", flush=True)
        elif name == "ty" and not VENV.is_dir():
            print(f"not judged — no .venv at ./{VENV}; run uv sync first", flush=True)
            verdicts.append(Verdict.NOT_JUDGED)
        else:
            status = subprocess.run(command, stderr=subprocess.STDOUT).returncode
            if status == 1:
                verdicts.append(Verdict.FAILED)
            elif status != 0:
                print(f"not judged: {Path(command[0]).name} exited {status}", flush=True)
                verdicts.append(Verdict.NOT_JUDGED)
    verdicts.append(_rule("records", lambda _root: _records_problems(texts)))
    verdicts.append(_rule("line length", lambda _root: _long_line_problems(texts)))
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
