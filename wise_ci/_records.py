"""LANG-11's inline-record forms: which records carry no reason, and which suppress no finding."""

import io
import re
import tokenize
from collections.abc import Collection
from enum import Enum
from typing import NamedTuple


class Form(Enum):
    """A form of inline record; each value is its marker as written.

    Attributes:
        NOQA: A ruff `# noqa` comment.
        TY_IGNORE: A ty `# ty: ignore` comment.
        ZIZMOR: A zizmor `# zizmor: ignore[<audit>]` comment.
        GITLEAKS_ALLOW: A gitleaks allow comment.
        GITLEAKSIGNORE: A fingerprint line of a `.gitleaksignore` file.
    """

    NOQA = "# noqa"
    TY_IGNORE = "# ty: ignore"
    ZIZMOR = "# zizmor: ignore"
    GITLEAKS_ALLOW = "gitleaks:" + "allow"
    GITLEAKSIGNORE = "fingerprint"


_PATTERNS = {
    Form.NOQA: re.compile(r"#\s*noqa\b(?::\s*[A-Za-z]+\d+(?:[\s,]+[A-Za-z]+\d+)*)?", re.IGNORECASE),
    Form.TY_IGNORE: re.compile(r"#\s*ty:\s*ignore\b(?:\[[^\]]*\])?", re.IGNORECASE),
    Form.ZIZMOR: re.compile(r"#\s*zizmor:\s*ignore\b(?:\[[^\]]*\])?"),
    Form.GITLEAKS_ALLOW: re.compile(r"gitleaks:" + r"allow\b"),
}
_REASON = re.compile(r" -- \s*\S")


def _unexplained_in(comment: str, form: Form) -> int:
    """Count the records of a form in one comment that carry no reason.

    Args:
        comment: One comment token.
        form: The record form.

    Returns:
        The number of records with no reason.
    """
    starts = sorted(match.start() for pattern in _PATTERNS.values() for match in pattern.finditer(comment))
    count = 0
    for match in _PATTERNS[form].finditer(comment):
        following = [start for start in starts if start > match.start()]
        reason = comment[match.end() : following[0] if following else len(comment)]
        if not _REASON.match(reason):
            count += 1
    return count


def _fingerprints(text: str) -> tuple[int, ...]:
    """Find the fingerprint lines of a `.gitleaksignore` file that carry no reason.

    Args:
        text: The file's text.

    Returns:
        The line number of each fingerprint whose directly preceding line is not a `#` line with text after the `#`.
    """
    rows = text.splitlines()
    return tuple(
        number
        for number, row in enumerate(rows, start=1)
        if row.strip()
        and not row.lstrip().startswith("#")
        and not (number > 1 and rows[number - 2].lstrip().startswith("#") and rows[number - 2].lstrip()[1:].strip())
    )


def unexplained(text: str, form: Form) -> tuple[int, ...]:
    """Find the records of a form that carry no reason.

    A record's reason is the text after its codes, up to the next record's marker or the line's end; it passes when
    it starts ` -- ` and holds a non-blank character after. A Python form reads comment tokens only, so a marker
    inside a string is no record; a zizmor or gitleaks comment is read on each line. A `.gitleaksignore` fingerprint
    has its reason in words on the `#` line directly above it.

    Args:
        text: A whole file's text.
        form: The record form.

    Returns:
        The line number of each record with no reason, in order; empty when a Python text does not tokenize.
    """
    if form is Form.GITLEAKSIGNORE:
        return _fingerprints(text)
    if form in (Form.ZIZMOR, Form.GITLEAKS_ALLOW):
        return tuple(
            number for number, row in enumerate(text.splitlines(), start=1) for _ in range(_unexplained_in(row, form))
        )
    lines: list[int] = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                lines.extend([token.start[0]] * _unexplained_in(token.string, form))
    except (tokenize.TokenError, SyntaxError):
        return ()
    return tuple(lines)


def no_reason(path: str, line: int, marker: str) -> str:
    """Write the line a check prints for an inline record that carries no reason.

    Args:
        path: The file's path.
        line: The 1-based line of the record.
        marker: The record's marker as written.

    Returns:
        `<path>:<line>: <marker> has no reason`.
    """
    return f"{path}:{line}: {marker} has no reason"


class Record(NamedTuple):
    """One record's place, the lines it suppresses on and the codes it names.

    Attributes:
        path: The file's repository-relative path.
        line: The record's own line.
        covers: The lines it suppresses findings on.
        codes: The codes it names in order, `()` where it names none.
    """

    path: str
    line: int
    covers: tuple[int, ...]
    codes: tuple[str, ...]


class Stale(NamedTuple):
    """A code of a record that suppresses no finding.

    Attributes:
        record: The record.
        code: The code, or `""` for a record that names none.
    """

    record: Record
    code: str


def stale(records: Collection[Record], findings: Collection[tuple[str, int, str]]) -> tuple[Stale, ...]:
    """Find, per record and per code, the records that suppress no finding of a rerun with every record blanked.

    Args:
        records: The records of the files the rerun read.
        findings: The rerun's findings, as `(path, line, code)`.

    Returns:
        One entry for each code of a record that no finding of exactly that code on one of the record's covered
        lines matches, and one with code `""` for a record naming no code that no finding on its lines matches,
        ordered by path, line, then the code's place in the record's codes, a repeated code giving one entry.
    """
    result = []
    for record in sorted(records, key=lambda found: (found.path, found.line)):
        on_lines = {code for path, line, code in findings if path == record.path and line in record.covers}
        if not record.codes:
            if not on_lines:
                result.append(Stale(record, ""))
            continue
        result.extend(Stale(record, code) for code in dict.fromkeys(record.codes) if code not in on_lines)
    return tuple(result)
