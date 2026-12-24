"""The repository's tracked Go files: each module with the files whose nearest module it is, and the orphans."""

import os
import subprocess
from pathlib import Path, PurePosixPath
from typing import NamedTuple

TEST_NAMES = ("*_test.go",)
_MODULE_FILE = "go.mod"


class Module(NamedTuple):
    """One module.

    Attributes:
        directory: The directory holding its `go.mod`, repository-relative.
        files: The tracked Go files whose nearest module it is.
    """

    directory: str
    files: tuple[str, ...]


class Layout(NamedTuple):
    """The Go files of a repository and how its modules hold them.

    Attributes:
        files: Every tracked Go file.
        modules: One module per tracked `go.mod`.
        orphans: The Go files under no module.
    """

    files: tuple[str, ...]
    modules: tuple[Module, ...]
    orphans: tuple[str, ...]


def layout(root: Path) -> Layout:
    """Read the repository's Go files and modules.

    Args:
        root: The repository's root.

    Returns:
        The tracked `*.go` files, each tracked `go.mod`'s module with the files whose nearest module it is, and the
        files under no module, each in path order.
    """
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, stdout=subprocess.PIPE).stdout
    names = sorted(os.fsdecode(name) for name in listing.split(b"\0") if name)
    files = tuple(name for name in names if name.endswith(".go"))
    directories = [str(PurePosixPath(name).parent) for name in names if PurePosixPath(name).name == _MODULE_FILE]
    held: dict[str, list[str]] = {directory: [] for directory in directories}
    orphans: list[str] = []
    for file in files:
        owner = next((p for p in map(str, PurePosixPath(file).parents) if p in held), None)
        if owner is None:
            orphans.append(file)
        else:
            held[owner].append(file)
    return Layout(files, tuple(Module(directory, tuple(held[directory])) for directory in directories), tuple(orphans))
