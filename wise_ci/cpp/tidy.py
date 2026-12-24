"""Reads clang-tidy's output and the compiler's include search list."""

import re
from pathlib import Path
from typing import NamedTuple

_WARNING = re.compile(r"^(?P<path>.+?):(?P<line>\d+):(?P<column>\d+): warning: (?P<text>.*) \[(?P<check>[^\[\]]+)\]$")
_ERROR = re.compile(r"^.+?:\d+:\d+: error: ")
_CONFIG = "[clang-tidy-config]"
_SEARCH_START = "#include <...> search starts here:"
_SEARCH_END = "End of search list."
_FRAMEWORK = " (framework directory)"


class TidyWarning(NamedTuple):
    """One warning of clang-tidy's output.

    Attributes:
        path: The file as clang-tidy printed it.
        line: The line.
        column: The column.
        text: The message.
        check: The check that raised it.
    """

    path: str
    line: int
    column: int
    text: str
    check: str


class Tidy(NamedTuple):
    """What clang-tidy's output holds.

    Attributes:
        warnings: Each warning line.
        errors: Each `error:` line, whole.
        config_errors: Each line ending `[clang-tidy-config]`, whole.
    """

    warnings: tuple[TidyWarning, ...]
    errors: tuple[str, ...]
    config_errors: tuple[str, ...]


def search_list(output: str) -> tuple[Path, ...]:
    """Read the directories a compiler searches for `<...>` includes.

    Args:
        output: The standard error of `<compiler> -E -x c++ -v /dev/null`.

    Returns:
        The directories between the two markers, in order, each stripped of its framework suffix.
    """
    directories: list[Path] = []
    listing = False
    for line in output.splitlines():
        if line == _SEARCH_END:
            break
        if listing:
            directories.append(Path(line.removesuffix(_FRAMEWORK).strip()))
        elif line == _SEARCH_START:
            listing = True
    return tuple(directories)


def read(output: str) -> Tidy:
    """Read clang-tidy's output.

    Args:
        output: clang-tidy's combined standard output and error.

    Returns:
        Its warnings, its `error:` lines and its configuration-error lines.
    """
    warnings: list[TidyWarning] = []
    errors: list[str] = []
    config_errors: list[str] = []
    for line in output.splitlines():
        found = _WARNING.match(line)
        if line.endswith(_CONFIG):
            config_errors.append(line)
        elif found:
            warnings.append(
                TidyWarning(found["path"], int(found["line"]), int(found["column"]), found["text"], found["check"])
            )
        elif _ERROR.match(line):
            errors.append(line)
    return Tidy(tuple(warnings), tuple(errors), tuple(config_errors))
