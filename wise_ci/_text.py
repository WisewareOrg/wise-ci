"""What every static check reads in a text: whether a file is UTF-8 and which lines are too long."""

from pathlib import Path

LINE_LENGTH = 120
_WHITESPACE = " \t"


def decode(path: Path) -> str | None:
    """Read a file as UTF-8, keeping every line ending as written.

    Args:
        path: The file.

    Returns:
        The file's text, or None when its bytes are not UTF-8.
    """
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None


def long_lines(text: str) -> list[int]:
    """Find the lines LANG-7 forbids.

    Lines end at LF alone, and one CR before it is not part of the line. A line over 120 code points passes only when
    the run of non-whitespace characters holding its 121st character continues to the line's end; whitespace is a
    space or a tab.

    Args:
        text: A file's text.

    Returns:
        The 1-based number of each line that is too long, ascending.
    """
    found = []
    for number, line in enumerate(text.split("\n"), start=1):
        line = line.removesuffix("\r")
        if len(line) > LINE_LENGTH and any(character in _WHITESPACE for character in line[LINE_LENGTH:]):
            found.append(number)
    return found


def line_count(text: str) -> int:
    """Count the physical lines of a text.

    Lines end at LF alone, and the last line counts without one.

    Args:
        text: A file's text.

    Returns:
        The number of lines, zero for an empty text.
    """
    return text.count("\n") + (1 if text and not text.endswith("\n") else 0)


def long_line(path: str, line: int) -> str:
    """Write the line a check prints for a line LANG-7 forbids.

    Args:
        path: The file's path.
        line: The 1-based number of the line.

    Returns:
        `<path>:<line>: longer than 120 characters (LANG-7)`.
    """
    return f"{path}:{line}: longer than {LINE_LENGTH} characters (LANG-7)"


def not_utf8(path: str) -> str:
    """Write the line a check prints for a file that is not UTF-8.

    Args:
        path: The file's path.

    Returns:
        `<path>: not UTF-8 (LANG-10)`.
    """
    return f"{path}: not UTF-8 (LANG-10)"
