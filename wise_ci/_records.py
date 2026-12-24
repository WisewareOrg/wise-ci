"""LANG-11's inline-record forms: which records of a form in a file's text carry no reason."""

import io
import re
import tokenize
from enum import Enum


class Form(Enum):
    """A form of inline record; each value is its marker as written.

    Attributes:
        NOQA: A ruff `# noqa` comment.
        TY_IGNORE: A ty `# ty: ignore` comment.
    """

    NOQA = "# noqa"
    TY_IGNORE = "# ty: ignore"


_PATTERNS = {
    Form.NOQA: re.compile(r"#\s*noqa\b(?::\s*[A-Za-z]+\d+(?:[\s,]+[A-Za-z]+\d+)*)?", re.IGNORECASE),
    Form.TY_IGNORE: re.compile(r"#\s*ty:\s*ignore\b(?:\[[^\]]*\])?", re.IGNORECASE),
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


def unexplained(text: str, form: Form) -> tuple[int, ...]:
    """Find the records of a form that carry no reason.

    A record's reason is the text after its codes, up to the next record's marker or the line's end; it passes when
    it starts ` -- ` and holds a non-blank character after. Only comment tokens are read, so a marker inside a
    string is no record.

    Args:
        text: A whole file's text.
        form: The record form.

    Returns:
        The line number of each record with no reason, in order; empty when the text does not tokenize.
    """
    lines: list[int] = []
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type == tokenize.COMMENT:
                lines.extend([token.start[0]] * _unexplained_in(token.string, form))
    except (tokenize.TokenError, SyntaxError):
        return ()
    return tuple(lines)
