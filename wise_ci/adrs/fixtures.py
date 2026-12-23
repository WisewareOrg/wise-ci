"""The valid repository of the `adrs` check, and the text builders its tests overlay it with.

No text here spells a live citation (`ADR` followed by digits) as a literal: every one is built at runtime from
separate parts, so this file never reads as a citation when the check judges wise-ci's own tree.
"""

from wise_ci._testing.repo import FixtureRepo

ADR = "ADR"
FILE_0001 = "0001-decision.md"
FILE_0002 = "0002-decision.md"


def cite(number: str, rev: int | None = None) -> str:
    """Build a prose citation from parts, so this source never spells one literally.

    Args:
        number: The ADR number.
        rev: The rev.

    Returns:
        The citation text.
    """
    return f"{ADR} {number}" if rev is None else f"{ADR} {number} rev {rev}"


def link(number: str, rev: int | None, target: str) -> str:
    """Build a Markdown link to an ADR file, titled with a citation.

    Args:
        number: The ADR number.
        rev: The rev.
        target: The link target.

    Returns:
        The link.
    """
    return f"[{cite(number, rev)}]({target})"


def adr_text(
    number: str,
    rev: int = 1,
    title_number: str | None = None,
    changelog: list[int] | None = None,
    no_rev_line: bool = False,
    broken_rev_keyword: bool = False,
    no_title: bool = False,
    blank_lead: bool = False,
    bom: bool = False,
    continuation: str | None = None,
) -> str:
    """Build the text of one ADR file.

    Args:
        number: The ADR number.
        rev: The rev.
        title_number: The number the title carries; the ADR's own when None.
        changelog: The revs the Revisions section declares; one per rev when None.
        no_rev_line: Omit the `**Rev:**` line.
        broken_rev_keyword: Misspell the rev keyword.
        no_title: Omit the title line.
        blank_lead: Lead the document with a blank line.
        bom: Lead the document with a byte-order mark.
        continuation: A line placed directly after the changelog bullet, still inside the Revisions section.

    Returns:
        The document text.
    """
    title_number = number if title_number is None else title_number
    changelog = list(range(1, rev + 1)) if changelog is None else changelog
    revisions = "\n".join(f"- **rev {r}** — 2026-01-0{r} — first written (#1 ticket)." for r in changelog)
    rev_line = "" if no_rev_line else (f"**Broken:** {rev}\n" if broken_rev_keyword else f"**Rev:** {rev}\n")
    title = "" if no_title else f"# {title_number} — Decision\n\n"
    text = (
        title
        + "**Status:** accepted\n"
        + "**Decided:** 2026-01-01\n"
        + rev_line
        + "\n## Revisions\n\n"
        + revisions
        + ("\n" + continuation if continuation is not None else "")
        + "\n\n## Context\n\nContext text.\n"
    )
    if blank_lead:
        text = "\n" + text
    if bom:
        text = "﻿" + text
    return text


def row(number: str, rev: int | str, target: str) -> str:
    """Build one index table row.

    Args:
        number: The ADR number.
        rev: The rev.
        target: The link target.

    Returns:
        The row, newline-terminated.
    """
    return f"| [{number}]({target}) | {rev} | 2026-01-01 | Decision {number} |\n"


def index(*rows: str) -> str:
    """Build the index file's text.

    Args:
        *rows: The index table rows.

    Returns:
        The text of the README holding the rows.
    """
    return "# Architecture decision records\n\n| # | Rev | Decided | Decision |\n|---|---|---|---|\n" + "".join(rows)


def valid_index(*extra: str, rev_0001: int | str = 1, rev_0002: int | str = 1) -> str:
    """Build the valid repository's index text, with further rows after the two it holds.

    Args:
        *extra: Rows to append.
        rev_0001: The rev the first ADR's row carries.
        rev_0002: The rev the second ADR's row carries.

    Returns:
        The text of the README.
    """
    return index(row("0001", rev_0001, FILE_0001), row("0002", rev_0002, FILE_0002), *extra)


def valid_citations(rev_0001: int = 1, rev_0002: int = 1) -> str:
    """Build the valid repository's citations file: one prose citation of the first ADR, one link to the second.

    Args:
        rev_0001: The rev the prose citation pins.
        rev_0002: The rev the link citation pins.

    Returns:
        The text of the citations file.
    """
    return (
        f"Prose citation: {cite('0001', rev_0001)}.\n\n"
        f"Link citation: {link('0002', rev_0002, f'docs/decisions/{FILE_0002}')}.\n\n"
        "A link to a non-ADR file: [see also](README.md).\n"
    )


def valid_files() -> dict[str, str]:
    """Build every file of the valid repository: two contiguous, fully indexed ADRs at rev 1 and one citation of each.

    Returns:
        Each path under the root and its text.
    """
    return {
        "docs/decisions/README.md": valid_index(),
        "docs/decisions/TEMPLATE.md": "# NNNN — Title\n",
        f"docs/decisions/{FILE_0001}": adr_text("0001"),
        f"docs/decisions/{FILE_0002}": adr_text("0002"),
        "CITATIONS.md": valid_citations(),
    }


DECISIONS_FILES = tuple(path for path in valid_files() if path.startswith("docs/decisions/"))


def build_valid(repo: FixtureRepo) -> None:
    """Write the valid repository: two contiguous, fully indexed ADRs at rev 1 and one citation of each, all current.

    Args:
        repo: The fixture repository to write into.
    """
    repo.seed(valid_files())
