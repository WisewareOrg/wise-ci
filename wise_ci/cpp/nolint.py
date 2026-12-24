"""clang-tidy's inline record: `// NOLINT(<check>) -- <reason>` and `// NOLINTNEXTLINE(<check>) -- <reason>`."""

import fnmatch
import re
from collections.abc import Collection

from wise_ci import _records

_COMMENT = re.compile(r"//|/\*")
_NOLINT = re.compile(r"\bNOLINT(?P<kind>NEXTLINE|BEGIN|END)?\b(?:\((?P<checks>[^)]*)\))?(?P<rest>.*)")
_REASON = re.compile(r" -- \s*\S")
_GLOB = re.compile(r"[*?\[]")


def _comments(text: str) -> list[tuple[int, re.Match[str]]]:
    """Find every NOLINT marker that sits in a comment.

    Args:
        text: A whole file's text.

    Returns:
        Each marker with the 1-based line it is on, in order.
    """
    found: list[tuple[int, re.Match[str]]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        opener = _COMMENT.search(line)
        if opener is not None:
            found.extend((number, match) for match in _NOLINT.finditer(line, opener.end()))
    return found


def _checks(match: re.Match[str]) -> tuple[str, ...]:
    """Read the checks a marker names, as written.

    Args:
        match: The marker.

    Returns:
        Each named check in order, none for a marker with no parentheses.
    """
    named = match.group("checks")
    return () if named is None else tuple(check for check in (part.strip() for part in named.split(",")) if check)


def failures(text: str) -> tuple[int, ...]:
    """Find the lines whose NOLINT is not the record form.

    Args:
        text: A whole file's text.

    Returns:
        The line of each `NOLINT` or `NOLINTNEXTLINE` that names no check or names `*`, or has no ` -- <reason>` after
        its checks, and of each `NOLINTBEGIN` or `NOLINTEND`, in order.
    """
    lines: list[int] = []
    for number, match in _comments(text):
        if match.group("kind") in ("BEGIN", "END"):
            lines.append(number)
            continue
        checks = _checks(match)
        if not checks or "*" in checks or not _REASON.match(match.group("rest")):
            lines.append(number)
    return tuple(lines)


def records(path: str, text: str) -> tuple[_records.Record, ...]:
    """Read the records of a file: each `NOLINT` or `NOLINTNEXTLINE` that names at least one check.

    Args:
        path: The file's repository-relative path.
        text: The file's text.

    Returns:
        One record for each, its checks as written and in order, covering its own line, or the next for `NOLINTNEXTLINE`.
    """
    found: list[_records.Record] = []
    for number, match in _comments(text):
        checks = _checks(match)
        if match.group("kind") in ("BEGIN", "END") or not checks:
            continue
        covered = number + 1 if match.group("kind") == "NEXTLINE" else number
        found.append(_records.Record(path, number, (covered,), checks))
    return tuple(found)


def stale(
    records: Collection[_records.Record], findings: Collection[tuple[str, int, str]]
) -> tuple[_records.Stale, ...]:
    """Find the checks of the records that suppress no finding, a glob suppressing every finding it matches.

    Args:
        records: The records of the files the rerun read.
        findings: The rerun's findings, as `(path, line, check)`.

    Returns:
        `_records.stale`'s entries over every finding unchanged, and over one copy of each finding for each glob of a
        record covering its line that matches its check, the copy carrying the glob as its check.
    """
    matched = list(findings)
    for path, line, check in findings:
        globs = {
            glob
            for record in records
            if record.path == path and line in record.covers
            for glob in record.codes
            if _GLOB.search(glob) and fnmatch.fnmatchcase(check, glob)
        }
        matched.extend((path, line, glob) for glob in sorted(globs))
    return _records.stale(records, matched)
