"""The pinned shfmt's syntax tree of a shell text, shared by the predicates that read it."""

import json
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from wise_ci import _mise

TREE_CHECK = "shell"
ARGUMENTS = {"bash": ["-ln", "bash"], "sh": ["-ln", "posix"], "bats": ["--filename", "x.bats"]}


@pytest.fixture(scope="session")
def shfmt(cache_home: Path) -> Path:
    """Install the pinned shfmt once for the session, as the checks resolve it.

    Args:
        cache_home: The session's cache home, which holds mise's directories.

    Returns:
        The shfmt binary.
    """
    return _mise.executable(TREE_CHECK, tool="aqua:mvdan/sh", binary="shfmt")


@pytest.fixture(scope="session")
def tree(shfmt: Path) -> Callable[[str, str], Mapping[str, object]]:
    """Give the function that reads a shell text through the pinned shfmt.

    Args:
        shfmt: The pinned shfmt.

    Returns:
        A function from a text and its language, `bash`, `sh` or `bats`, to shfmt's `--to-json` document of it.
    """

    def read(text: str, dialect: str) -> Mapping[str, object]:
        """Parse one text.

        Args:
            text: The shell text.
            dialect: `bash` or `sh`, the language shfmt reads the text as; `bats`, a text read as a file `x.bats`.

        Returns:
            The `--to-json` document.
        """
        done = subprocess.run(
            [shfmt, "--to-json", *ARGUMENTS[dialect]],
            input=text,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, f"shfmt could not read the {dialect} text {text!r}: {done.stderr}"
        return json.loads(done.stdout)

    return read
