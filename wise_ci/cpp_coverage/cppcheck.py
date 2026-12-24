"""Reads cppcheck's unused functions."""

from collections.abc import Sequence
from typing import NamedTuple

_ID = "unusedFunction"


class Unused(NamedTuple):
    """One function cppcheck reports as never used.

    Attributes:
        file: The file as cppcheck printed it.
        line: The line.
        message: cppcheck's message.
    """

    file: str
    line: int
    message: str


def unused(output: str) -> tuple[Unused, ...]:
    """Read the `unusedFunction` lines of the shipped tab-separated template: file, line, id, message.

    Args:
        output: cppcheck's output.

    Returns:
        Each `unusedFunction` line in order; every other id is dropped.
    """
    found: list[Unused] = []
    for text in output.splitlines():
        fields = text.split("\t", 3)
        if len(fields) == 4 and fields[2] == _ID and fields[1].isdigit():
            found.append(Unused(fields[0], int(fields[1]), fields[3]))
    return tuple(found)


def common(runs: Sequence[tuple[Unused, ...]]) -> tuple[Unused, ...]:
    """Keep the functions every database's run reports.

    Args:
        runs: One run's unused functions per database.

    Returns:
        The functions every run reports, keyed by file and line, in path then line order.
    """
    if not runs:
        return ()
    keys = set.intersection(*({(entry.file, entry.line) for entry in run} for run in runs))
    return tuple(
        sorted({(entry.file, entry.line): entry for entry in runs[0] if (entry.file, entry.line) in keys}.values())
    )
