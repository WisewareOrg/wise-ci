"""Reads a file's first line as a shebang."""

import posixpath
from pathlib import Path
from typing import NamedTuple

_LIMIT = 256


class Shebang(NamedTuple):
    """A file's shebang line.

    Attributes:
        interpreter: The interpreter's basename, `env` and its flags skipped.
        words: Every word after the interpreter.
        line: The first line as read, at most 256 bytes and without its line ending.
    """

    interpreter: str
    words: tuple[str, ...]
    line: str


def read(path: Path) -> Shebang | None:
    """Read a file's first line as a shebang.

    Args:
        path: The file.

    Returns:
        The shebang, or None when the first line does not start with `#!`.
    """
    with path.open("rb") as handle:
        head = handle.read(_LIMIT)
    first = head.split(b"\n", 1)[0].removesuffix(b"\r")
    line = first.decode("utf-8", errors="replace")
    if not line.startswith("#!"):
        return None
    words = line[2:].split()
    if not words:
        return Shebang("", (), line)
    interpreter = posixpath.basename(words[0])
    rest = words[1:]
    if interpreter == "env":
        flags = 0
        while flags < len(rest) and rest[flags].startswith("-"):
            flags += 1
        if flags == len(rest):
            return Shebang(interpreter, (), line)
        interpreter = posixpath.basename(rest[flags])
        rest = rest[flags + 1 :]
    return Shebang(interpreter, tuple(rest), line)
