"""The repository's tracked C and C++ files, by the suffixes GCC reads them by."""

import os
import subprocess
from pathlib import Path, PurePosixPath

SOURCE_SUFFIXES = (".c", ".cc", ".cp", ".cxx", ".cpp", ".CPP", ".c++", ".C")
HEADER_SUFFIXES = (".h", ".hh", ".H", ".hp", ".hxx", ".hpp", ".HPP", ".h++", ".tcc")
TEST_NAMES = tuple(f"*_test{suffix}" for suffix in SOURCE_SUFFIXES)


def _tracked(root: Path, suffixes: tuple[str, ...]) -> tuple[str, ...]:
    """List the tracked files with one of the suffixes, matched case-sensitively.

    Args:
        root: The repository's root.
        suffixes: The suffixes, each with its dot.

    Returns:
        The repository-relative paths, in path order.
    """
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, stdout=subprocess.PIPE).stdout
    names = sorted(os.fsdecode(name) for name in listing.split(b"\0") if name)
    return tuple(name for name in names if PurePosixPath(name).suffix in suffixes)


def sources(root: Path) -> tuple[str, ...]:
    """List the tracked C and C++ source files.

    Args:
        root: The repository's root.

    Returns:
        The tracked files with a source suffix.
    """
    return _tracked(root, SOURCE_SUFFIXES)


def headers(root: Path) -> tuple[str, ...]:
    """List the tracked C and C++ header files.

    Args:
        root: The repository's root.

    Returns:
        The tracked files with a header suffix.
    """
    return _tracked(root, HEADER_SUFFIXES)


def file_set(root: Path) -> tuple[str, ...]:
    """List every tracked C and C++ file.

    Args:
        root: The repository's root.

    Returns:
        The tracked files with a source or a header suffix, in path order.
    """
    return _tracked(root, (*SOURCE_SUFFIXES, *HEADER_SUFFIXES))
