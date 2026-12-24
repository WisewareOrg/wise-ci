"""Reads which lines of a C or C++ file hold a pragma, which JPL Rule 1 prohibits."""

import re

_PRAGMA = re.compile(r"^\s*#\s*pragma\b|\b_Pragma\b\s*\(")


def lines(text: str) -> tuple[int, ...]:
    """Find the lines holding a `#pragma` directive or a `_Pragma` operator.

    Args:
        text: A whole file's text.

    Returns:
        The 1-based number of each such line, in order.
    """
    return tuple(number for number, line in enumerate(text.splitlines(), start=1) if _PRAGMA.search(line))
