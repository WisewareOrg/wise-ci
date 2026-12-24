"""The pinned LikeC4 CLI, installed from the frozen lock into a per-user cache on first use.

This module runs it, and exposes it as the `likec4` console script, which replaces itself with the cached CLI.
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

from wise_ci import _npm

NAME = __name__.split(".")[1]
PACKAGE_DIR = Path(__file__).resolve().parent


def ensure_installed() -> Path:
    """Install the pinned LikeC4 on a cache miss and return its cached binary.

    Exits not judged when `npm ci` fails.

    Returns:
        The path of the cached LikeC4 binary.
    """
    return _npm.install(PACKAGE_DIR) / "node_modules" / ".bin" / "likec4"


def validate(model: Path) -> bool:
    """Run `likec4 validate` on a model, streamed; report whether it passed.

    Args:
        model: The model directory.

    Returns:
        True when `likec4 validate` exited 0.
    """
    result = subprocess.run([str(ensure_installed()), "validate", str(model)], env=_npm.child_env(), check=False)
    if result.returncode != 0:
        print(f"{NAME}: the model does not validate (likec4 exit {result.returncode})", file=sys.stderr)
        return False
    return True


def run(*args: str) -> None:
    """Run `likec4` with the given arguments, streamed; a non-zero exit raises.

    Args:
        *args: The arguments after `likec4`.
    """
    subprocess.run([str(ensure_installed()), *args], check=True, env=_npm.child_env())


def main() -> NoReturn:
    """The `likec4` console script: replace this process with the cached CLI, passing arguments."""
    binary = str(ensure_installed())
    argv = [binary, *sys.argv[1:]]
    os.execvpe(binary, argv, _npm.child_env())  # noqa: S606 -- replaces this process, so the CLI's status and signals are the script's
