"""Reads a JSON Compilation Database, rewrites an entry's arguments for the recompile and reads GCC's SARIF."""

import json
import os
import posixpath
import shlex
from collections.abc import Collection
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import unquote, urlsplit

WARNING_SET = (
    "-Wall",
    "-Wextra",
    "-Wpedantic",
    "-Wconversion",
    "-Wfloat-equal",
    "-Wduplicated-cond",
    "-Wduplicated-branches",
    "-Wlogical-op",
    "-Wvla",
)
FLIGHT_FLAGS = ("-Wold-style-cast", "-Wsuggest-override", "-Wnon-virtual-dtor", "-fno-exceptions", "-fno-rtti")
_INCLUDE_OPTIONS = ("-isystem", "-idirafter")


class Entry(NamedTuple):
    """One entry of a compilation database.

    Attributes:
        directory: The directory the compile runs in.
        file: The source, absolute.
        arguments: The argument vector, the compiler first.
    """

    directory: Path
    file: Path
    arguments: tuple[str, ...]


class Diagnostic(NamedTuple):
    """One result of GCC's SARIF report.

    Attributes:
        path: The primary location's absolute path, or None for a result with no location.
        line: Its line, or None for a result with no location.
        option: The result's `ruleId` as written, or `""` when it has none.
        level: The result's `level`.
        message: The result's message text.
    """

    path: str | None
    line: int | None
    option: str
    level: str
    message: str


class DatabaseError(Exception):
    """A compilation database that is missing, unreadable or not a JSON array of entries.

    Attributes:
        path: The database's path.
        cause: Why it could not be read.
    """

    path: Path
    cause: str

    def __init__(self, path: Path, cause: str) -> None:
        """Keep the path and the cause.

        Args:
            path: The database's path.
            cause: Why it could not be read.
        """
        super().__init__(f"{path}: {cause}")
        self.path = path
        self.cause = cause


def entries(database: Path) -> tuple[Entry, ...]:
    """Read a compilation database as the JSON Compilation Database format defines it.

    Args:
        database: The database's path.

    Returns:
        Its entries, each `file` resolved against the entry's `directory`.

    Raises:
        DatabaseError: The database is missing, unreadable, not JSON, not an array or holds a malformed entry.
    """
    try:
        loaded = json.loads(database.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise DatabaseError(database, str(error)) from error
    if not isinstance(loaded, list):
        raise DatabaseError(database, "not a JSON array")
    return tuple(_entry(database, item) for item in loaded)


def _entry(database: Path, item: Any) -> Entry:  # noqa: ANN401 -- one element of a parsed JSON array
    """Read one database entry.

    Args:
        database: The database's path, for the error.
        item: The parsed JSON element.

    Returns:
        The entry.

    Raises:
        DatabaseError: The element is not an object holding `directory`, `file` and `arguments` or `command`.
    """
    try:
        directory = Path(item["directory"])
        arguments = item["arguments"] if "arguments" in item else shlex.split(item["command"])
        return Entry(directory, directory / item["file"], tuple(arguments))
    except (KeyError, TypeError, ValueError) as error:
        raise DatabaseError(database, f"a malformed entry: {error!r}") from error


def names_std(entry: Entry) -> bool:
    """Tell whether an entry's arguments name a language version.

    Args:
        entry: The entry.

    Returns:
        Whether one argument is a `-std=` option.
    """
    return any(argument.startswith("-std=") for argument in entry.arguments)


def argv(entry: Entry, output: Path, sarif: Path, deps: Path, tracked: Collection[Path], flight: bool) -> list[str]:
    """Rewrite an entry's recorded arguments as the recompile runs them.

    Args:
        entry: The entry.
        output: The temporary object file.
        sarif: The temporary SARIF file.
        deps: The temporary dependency file.
        tracked: The directories that hold a tracked file.
        flight: Whether the entry is flight code.

    Returns:
        The kept arguments, the standard's set, the flight flags when asked, the SARIF option, the dependency
        options and the output option when the entry recorded none.
    """
    kept: list[str] = []
    has_output = False
    arguments = iter(entry.arguments)
    for argument in arguments:
        if argument == "-o":
            has_output = True
            kept += ["-o", str(output)]
            next(arguments, None)
        elif argument == "-MF":
            next(arguments, None)
        elif argument.startswith("-Werror="):
            kept.append(f"-W{argument.removeprefix('-Werror=')}")
        elif argument in {"-Werror", "-w"} or argument.startswith("-Wno-"):
            continue
        elif argument in _INCLUDE_OPTIONS:
            kept += _include(entry, argument, next(arguments, ""), tracked, joined=False)
        elif argument.startswith(_INCLUDE_OPTIONS):
            option = next(name for name in _INCLUDE_OPTIONS if argument.startswith(name))
            kept += _include(entry, option, argument.removeprefix(option), tracked, joined=True)
        else:
            kept.append(argument)
    kept += [*WARNING_SET, *(FLIGHT_FLAGS if flight else ())]
    kept += [f"-fdiagnostics-add-output=sarif:file={sarif}", "-MD", "-MF", str(deps)]
    return kept if has_output else [*kept, "-o", str(output)]


def _include(entry: Entry, option: str, directory: str, tracked: Collection[Path], *, joined: bool) -> list[str]:
    """Rewrite an `-isystem` or `-idirafter` option when its directory holds a tracked file.

    Args:
        entry: The entry whose directory a relative path is read against.
        option: The option as written.
        directory: Its directory as written.
        tracked: The directories that hold a tracked file.
        joined: Whether the directory was joined to the option.

    Returns:
        `-I` and the directory when it holds a tracked file, else the option as it was written.
    """
    if Path(os.path.normpath(entry.directory / directory)) in tracked:
        return ["-I", directory]
    return [f"{option}{directory}"] if joined else [option, directory]


def results(sarif: Path) -> tuple[Diagnostic, ...] | None:
    """Read GCC's SARIF report as one diagnostic per result.

    Args:
        sarif: The report's path.

    Returns:
        The diagnostics in report order, or None when the file is missing or does not parse.
    """
    try:
        report = json.loads(sarif.read_text(encoding="utf-8"))
        return tuple(
            diagnostic
            for run in report["runs"]
            for result in run.get("results", ())
            for diagnostic in _read(run, result)
        )
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _read(run: dict[str, Any], result: dict[str, Any]) -> tuple[Diagnostic, ...]:
    """Read one result and its primary location.

    Args:
        run: The run holding the result, for its base URIs.
        result: The result.

    Returns:
        The diagnostic, whose path and line are None when the result names no location.
    """
    locations = result.get("locations")
    if not locations:
        return (
            Diagnostic(None, None, result.get("ruleId", ""), result.get("level", "warning"), result["message"]["text"]),
        )
    physical = locations[0]["physicalLocation"]
    artifact = physical["artifactLocation"]
    base = run.get("originalUriBaseIds", {}).get(artifact.get("uriBaseId"), {}).get("uri", "")
    path = posixpath.join(unquote(urlsplit(base).path), unquote(urlsplit(artifact["uri"]).path))
    return (
        Diagnostic(
            path,
            physical["region"]["startLine"],
            result.get("ruleId", ""),
            result.get("level", "warning"),
            result["message"]["text"],
        ),
    )
