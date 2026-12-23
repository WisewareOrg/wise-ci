"""The valid repository of the `adrs` check, and the text builders its tests overlay it with.

No text here spells a live citation (`ADR` followed by digits) as a literal: every one is built at runtime from
separate parts, so this file never reads as a citation when the check judges wise-ci's own tree.
"""

from wise_checks._testing.repo import FixtureRepo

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


def build_valid(repo: FixtureRepo) -> None:
    """Write the valid repository: two contiguous, fully indexed ADRs at rev 1 and one citation of each, all current.

    Args:
        repo: The fixture repository to write into.
    """
    repo.write("docs/decisions/README.md", index(row("0001", 1, FILE_0001), row("0002", 1, FILE_0002)))
    repo.write("docs/decisions/TEMPLATE.md", "# NNNN — Title\n")
    repo.write(f"docs/decisions/{FILE_0001}", adr_text("0001"))
    repo.write(f"docs/decisions/{FILE_0002}", adr_text("0002"))
    repo.write(
        "CITATIONS.md",
        f"Prose citation: {cite('0001', 1)}.\n\n"
        f"Link citation: {link('0002', 1, f'docs/decisions/{FILE_0002}')}.\n\n"
        "A link to a non-ADR file: [see also](README.md).\n",
    )
