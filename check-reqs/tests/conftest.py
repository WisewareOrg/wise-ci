"""Builds check-reqs' starting Doorstop tree once per pytest session and copies it per case.

The tree is built once per xdist worker with the real `doorstop` CLI, and copied into each case's own
directory. Cases share nothing: a case that mutates its copy never affects another case's copy or the
session's own baseline.
"""

import shutil
from pathlib import Path

import minimal_tree
import pytest


@pytest.fixture(scope="session")
def baseline_tree(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build the session's baseline minimal tree.

    Args:
        tmp_path_factory: The pytest factory for temporary directories.

    Returns:
        The baseline tree's directory.
    """
    directory = minimal_tree.init_repo(tmp_path_factory.mktemp("baseline"))
    minimal_tree.build(directory)
    return directory


@pytest.fixture
def repo(baseline_tree: Path, tmp_path: Path) -> Path:
    """Copy the baseline tree to the case's own directory.

    Args:
        baseline_tree: The session's baseline minimal tree.
        tmp_path: A fresh temporary directory.

    Returns:
        The case's own copy of the tree.
    """
    destination = tmp_path / "repo"
    shutil.copytree(baseline_tree, destination, symlinks=True)
    return destination
