"""The repository's tracked shell files: by suffix or by shebang, and the dialect each is read as."""

import os
import re
import subprocess
from pathlib import Path
from typing import Literal

from wise_ci._shebang import Shebang, read

SUFFIXES = (".sh", ".bash", ".bats")
_DIALECTS: dict[str, Literal["bash", "sh"] | None] = {
    "bash": "bash",
    "ksh": "bash",
    "sh": "sh",
    "dash": "sh",
    "ash": "sh",
    "zsh": None,
    "fish": None,
    "csh": None,
    "tcsh": None,
    "mksh": None,
}
_SUFFIX_DIALECTS: dict[str, Literal["bash", "sh"]] = {".bash": "bash", ".bats": "bash", ".sh": "sh"}
_DIRECTIVE = re.compile(r"^\s*#\s*shellcheck\s+(?:[^\n]*\s)?shell=(\w+)", re.MULTILINE)


def file_set(root: Path) -> tuple[str, ...]:
    """List the repository's tracked shell files.

    Args:
        root: The repository's root.

    Returns:
        The tracked repository-relative paths ending `.sh`, `.bash` or `.bats`, and those with no suffix whose
        shebang names a shell.
    """
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, stdout=subprocess.PIPE).stdout
    names = [os.fsdecode(name) for name in listing.split(b"\0") if name]
    return tuple(
        name for name in names if name.endswith(SUFFIXES) or (not Path(name).suffix and _is_shell(root / name))
    )


def _is_shell(path: Path) -> bool:
    """Say whether a file with no suffix is a shell file by its shebang.

    Args:
        path: The file.

    Returns:
        True when its shebang names a shell.
    """
    try:
        found = read(path)
    except OSError:
        return False
    return found is not None and found.interpreter in _DIALECTS


def dialect(path: str, shebang: Shebang | None, text: str) -> Literal["bash", "sh"] | None:
    """Say which dialect a shell file is read as.

    Args:
        path: The file's path.
        shebang: The file's shebang, or None when its first line is not one.
        text: The file's text.

    Returns:
        The `# shellcheck shell=` directive's shell when the text holds one, else the shebang's interpreter, else the
        suffix: `bash` or `sh`, or None when the shell is one no pinned tool reads.
    """
    directive = _DIRECTIVE.search(text)
    if directive is not None:
        return _DIALECTS.get(directive.group(1))
    if shebang is not None:
        return _DIALECTS.get(shebang.interpreter)
    return _SUFFIX_DIALECTS.get(Path(path).suffix)
