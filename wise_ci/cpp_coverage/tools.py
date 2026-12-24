"""Finds the gcov and readelf of the toolchain that holds the compiler, which must match it."""

import os
import subprocess
from pathlib import Path
from typing import NamedTuple


class Tools(NamedTuple):
    """The toolchain's own coverage and binary tools.

    Attributes:
        gcov: `D/<machine>-gcov`.
        readelf: `D/<machine>-readelf`.
    """

    gcov: Path
    readelf: Path


class ToolsError(Exception):
    """A toolchain whose tools cannot be found or do not match its compiler.

    Attributes:
        compiler: The compiler as the database wrote it.
        tried: What was tried: the compiler's answer or the path that failed.
        cause: Why it was refused.
    """

    def __init__(self, compiler: str, tried: str, cause: str) -> None:
        """Keep the compiler, what was tried and why it was refused.

        Args:
            compiler: The compiler as the database wrote it.
            tried: The answer or path that was refused.
            cause: Why it was refused.
        """
        super().__init__(f"{compiler}: {tried}: {cause}")
        self.compiler = compiler
        self.tried = tried
        self.cause = cause


def _ask(command: list[str]) -> str:
    """Run a command and read its standard output.

    Args:
        command: The command and its arguments.

    Returns:
        Its standard output, stripped.
    """
    return subprocess.run(command, capture_output=True, text=True, check=False).stdout.strip()


def find(compiler: str) -> Tools:
    """Find the gcov and readelf beside the compiler's own readelf, and check gcov against the compiler.

    Args:
        compiler: The compiler as the database wrote it.

    Returns:
        The toolchain directory's `<machine>-gcov` and `<machine>-readelf`.

    Raises:
        ToolsError: The compiler answered a bare name for readelf, a tool is no file, or gcov's version differs.
    """
    answer = _ask([compiler, "-print-prog-name=readelf"])
    if "/" not in answer:
        raise ToolsError(compiler, answer, "the compiler answered a bare name for readelf, not a path")
    directory = Path(os.path.realpath(answer)).parent
    machine = _ask([compiler, "-dumpmachine"])
    tools = Tools(directory / f"{machine}-gcov", directory / f"{machine}-readelf")
    for tool in tools:
        if not tool.is_file():
            raise ToolsError(compiler, str(tool), "no such file")
    version = _ask([compiler, "-dumpfullversion"])
    banner = _ask([str(tools.gcov), "--version"]).splitlines()
    found = banner[0].split()[-1] if banner and banner[0].split() else ""
    if found != version:
        raise ToolsError(compiler, str(tools.gcov), f"gcov {found} does not match the compiler's {version}")
    return tools
