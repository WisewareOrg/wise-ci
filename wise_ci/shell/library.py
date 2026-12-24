"""SH-5's carve-out: the tracked `.sh` files a tracked command runs, which a library is not."""

import posixpath
from collections.abc import Collection, Sequence

from wise_ci._commands import Command

_RUNNERS = frozenset({"bash", "sh"})
_VALUE_OPTIONS = frozenset({"-o", "-O"})
LIBRARY_SUFFIX = ".sh"


def _word(command: Command) -> str | None:
    """Find the file a `bash` or `sh` command runs.

    Args:
        command: The command.

    Returns:
        The first later word that starts with no `-` and does not follow `-o` or `-O`, or None when the command holds
        `-c`, holds no such word, or its first such word is not a literal.
    """
    words = command.words[1:]
    if "-c" in words:
        return None
    follows_value = False
    for word in words:
        if follows_value:
            follows_value = False
            continue
        if word in _VALUE_OPTIONS:
            follows_value = True
            continue
        if word is None or not word.startswith("-"):
            return word
    return None


def run_files(commands: Sequence[Command], tracked: Collection[str]) -> frozenset[str]:
    """Find the tracked `.sh` files a tracked command runs.

    A command runs a file when its first word's basename is `bash` or `sh` and it holds no `-c`, or when its first
    word starts with `./`. The word, a leading `./` dropped, names a tracked path when it equals that path or, with
    `posixpath.normpath`, joined to the directory of the file holding the command, gives it.

    Args:
        commands: Every tracked command.
        tracked: The tracked paths.

    Returns:
        The tracked `.sh` paths the commands run.
    """
    found = set()
    for command in commands:
        if not command.words or command.words[0] is None:
            continue
        first = command.words[0]
        if first.startswith("./"):
            word = first
        elif posixpath.basename(first) in _RUNNERS:
            word = _word(command)
        else:
            continue
        if word is None:
            continue
        word = word.removeprefix("./")
        joined = posixpath.normpath(posixpath.join(posixpath.dirname(command.path), word))
        found.update(path for path in tracked if path.endswith(LIBRARY_SUFFIX) and path in (word, joined))
    return frozenset(found)
