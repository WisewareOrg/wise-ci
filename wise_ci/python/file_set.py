"""The repository's tracked Python files: by suffix, by first line or by a PEP 723 block."""

import os
import re
import subprocess
from pathlib import Path

from wise_ci import _shebang

SUFFIXES = (".py", ".pyi")
TEST_NAMES = ("*_test.py", "conftest.py")
_INTERPRETER = re.compile(r"python(3(\.\d+t?)?)?")
_INLINE_METADATA = re.compile(rb"^# /// script\r?$", re.MULTILINE)


def _is_python_script(path: Path) -> bool:
    """Say whether a file with no suffix is Python by its first line or its content.

    Args:
        path: The file.

    Returns:
        True when its shebang names a Python interpreter or `uv` with `--script`, or it holds a PEP 723 block.
    """
    try:
        found = _shebang.read(path)
        if found is not None and (
            _INTERPRETER.fullmatch(found.interpreter) or (found.interpreter == "uv" and "--script" in found.words)
        ):
            return True
        return _INLINE_METADATA.search(path.read_bytes()) is not None
    except OSError:
        return False


def file_set(root: Path) -> tuple[str, ...]:
    """List the repository's tracked Python files.

    Args:
        root: The repository's root.

    Returns:
        The tracked repository-relative paths that are `.py` or `.pyi`, or have no suffix and are Python scripts.
    """
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, stdout=subprocess.PIPE).stdout
    names = [os.fsdecode(name) for name in listing.split(b"\0") if name]
    return tuple(
        name for name in names if name.endswith(SUFFIXES) or (not Path(name).suffix and _is_python_script(root / name))
    )
