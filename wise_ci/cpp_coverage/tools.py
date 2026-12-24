"""Finds the gcov and readelf of the toolchain that holds the compiler, which must match it."""

import os
import shutil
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

    compiler: str
    tried: str
    cause: str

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


def _ask(compiler: str, command: list[str]) -> str:
    """Run a command and read its standard output.

    Args:
        compiler: The compiler as the database wrote it, for the error.
        command: The command and its arguments.

    Returns:
        Its standard output, stripped.

    Raises:
        ToolsError: The command cannot start, exits non-zero or prints nothing.
    """
    tried = " ".join(command)
    try:
        done = subprocess.run(command, capture_output=True, text=True, check=False)
    except OSError as error:
        raise ToolsError(compiler, tried, str(error)) from error
    if done.returncode != 0:
        raise ToolsError(compiler, tried, f"exited {done.returncode}")
    answer = done.stdout.strip()
    if not answer:
        raise ToolsError(compiler, tried, "printed nothing")
    return answer


def find(compiler: str) -> Tools:
    """Find the gcov and readelf beside the compiler's own readelf, and check gcov against the compiler.

    Args:
        compiler: The compiler as the database wrote it.

    Returns:
        The toolchain directory's `<machine>-gcov` and `<machine>-readelf`.

    Raises:
        ToolsError: A query fails, the compiler answered a bare name for readelf that no absolute `PATH` entry
            holds, a tool is no file, or gcov's version differs.
    """
    answer = _ask(compiler, [compiler, "-print-prog-name=readelf"])
    if "/" not in answer:
        absolute = os.pathsep.join(
            entry for entry in os.environ.get("PATH", "").split(os.pathsep) if os.path.isabs(entry)
        )
        resolved = shutil.which(answer, path=absolute)
        if resolved is None:
            raise ToolsError(
                compiler, answer, "the compiler answered a bare name for readelf, and no absolute PATH entry holds it"
            )
        answer = resolved
    directory = Path(os.path.realpath(answer)).parent
    machine = _ask(compiler, [compiler, "-dumpmachine"])
    tools = Tools(directory / f"{machine}-gcov", directory / f"{machine}-readelf")
    for tool in tools:
        if not tool.is_file():
            raise ToolsError(compiler, str(tool), "no such file")
    version = _ask(compiler, [compiler, "-dumpfullversion"])
    banner = _ask(compiler, [str(tools.gcov), "--version"]).splitlines()[0].split()
    if banner[-1] != version:
        raise ToolsError(compiler, str(tools.gcov), f"gcov {banner[-1]} does not match the compiler's {version}")
    return tools
