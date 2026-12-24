"""A mock compiler for the toolchain rows: it answers three queries as a row sets them and passes every other call on."""

import shutil
import stat
from pathlib import Path

SCRIPT = """#!/bin/sh
case "$1" in
    -print-prog-name=readelf) printf '%s\\n' '{readelf}' ;;
    -dumpmachine) printf '%s\\n' '{machine}' ;;
    -dumpfullversion) printf '%s\\n' '{version}' ;;
    *) exec '{real}' "$@" ;;
esac
"""


def install(directory: Path, *, readelf: str, machine: str, version: str, name: str = "g++") -> Path:
    """Write an executable that answers `-print-prog-name=readelf`, `-dumpmachine` and `-dumpfullversion`.

    Every other invocation is handed, with its arguments, to the pinned `g++` that `PATH` holds when this is called.

    Args:
        directory: The directory to write the executable into.
        readelf: What `-print-prog-name=readelf` prints, a bare name or a path.
        machine: What `-dumpmachine` prints.
        version: What `-dumpfullversion` prints.
        name: The executable's file name.

    Returns:
        The executable's path.
    """
    real = shutil.which("g++")
    assert real is not None, "no g++ on PATH for the mock compiler to hand other calls to"
    path = directory / name
    path.write_text(SCRIPT.format(readelf=readelf, machine=machine, version=version, real=real), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path
