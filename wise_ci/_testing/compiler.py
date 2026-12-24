"""A mock compiler for the toolchain rows: it answers three queries as a row sets them and passes every other call on."""

import shutil
import stat
from collections.abc import Mapping
from pathlib import Path

BARE_CAUSE = "the compiler answered a bare name for readelf, and no absolute PATH entry holds it"
SCRIPT = """#!/bin/sh
case "$1" in
    -print-prog-name=readelf) printf '%s\\n' '{readelf}' ;;
    -dumpmachine) printf '%s\\n' '{machine}'; exit {machine_status} ;;
    -dumpfullversion) printf '%s\\n' '{version}' ;;
{file_names}\
    *) exec '{real}' "$@" ;;
esac
"""


def install(
    directory: Path,
    *,
    readelf: str,
    machine: str,
    version: str,
    name: str = "g++",
    machine_status: int = 0,
    file_names: Mapping[str, str] | None = None,
) -> Path:
    """Write an executable that answers `-print-prog-name=readelf`, `-dumpmachine` and `-dumpfullversion`.

    An answer may be empty, and `-dumpmachine` may exit with a status after it prints. Each `file_names` entry also
    answers `-print-file-name=<name>`; a name it does not hold is passed on.

    Every other invocation is handed, with its arguments, to the pinned `g++` that `PATH` holds when this is called.

    Args:
        directory: The directory to write the executable into.
        readelf: What `-print-prog-name=readelf` prints, a bare name or a path.
        machine: What `-dumpmachine` prints.
        version: What `-dumpfullversion` prints.
        name: The executable's file name.
        machine_status: The exit status of `-dumpmachine`, after it prints `machine`.
        file_names: What `-print-file-name=<name>` prints for each name, status 0.

    Returns:
        The executable's path.
    """
    real = shutil.which("g++")
    assert real is not None, "no g++ on PATH for the mock compiler to hand other calls to"
    path = directory / name
    answers = "".join(
        f"    -print-file-name={file}) printf '%s\\n' '{answer}' ;;\n" for file, answer in (file_names or {}).items()
    )
    text = SCRIPT.format(
        readelf=readelf, machine=machine, version=version, real=real, machine_status=machine_status, file_names=answers
    )
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path
