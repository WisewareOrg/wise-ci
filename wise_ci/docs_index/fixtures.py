"""The valid repository `docs_index` judges `passed`, and the index text its cases seed over; never shipped."""

import posixpath

from wise_ci._testing.repo import FixtureRepo

INDEX = "docs/README.md"
HEADER = "| Document | Guarantees | Excludes |\n|---|---|---|\n"
OVERVIEW = "docs/OVERVIEW.md"
ALPHA = "docs/alpha/README.md"
BETA = "docs/beta/README.md"
DOCUMENTS = [OVERVIEW, ALPHA, BETA]


def row(rendered: str, link: str, guarantees: str = "g", excludes: str = "e") -> str:
    """Render one index table row.

    Args:
        rendered: The backticked path the Document cell shows.
        link: The link target the Document cell points at.
        guarantees: The Guarantees cell.
        excludes: The Excludes cell.

    Returns:
        The row, with its newline.
    """
    return f"| [`{rendered}`]({link}) | {guarantees} | {excludes} |\n"


def index(*rows: str, preamble: str = "# Index\n\n") -> str:
    """Render the index file's text.

    Args:
        *rows: The index table rows.
        preamble: Text placed before the table.

    Returns:
        The text.
    """
    return preamble + HEADER + "".join(rows)


def _rows(tracked: list[str]) -> list[str]:
    """Derive one row for every tracked Markdown file the check reads.

    A file under `docs/<directory>/` is claimed by one subtree row for that directory, linking its `README.md` when
    tracked and its first file otherwise; any other file has a file row.
    The index itself and top-level dot-directories hold no row.

    Args:
        tracked: Every tracked Markdown path, in order.

    Returns:
        The rows, one per claim.
    """
    rows: dict[str, str] = {}
    for path in tracked:
        if path == INDEX or (path.startswith(".") and "/" in path):
            continue
        parts = path.split("/")
        if parts[0] == "docs" and len(parts) > 2:
            target = path if f"docs/{parts[1]}/README.md" not in tracked else f"docs/{parts[1]}/README.md"
            rows.setdefault(parts[1] + "/", row(parts[1] + "/", posixpath.relpath(target, "docs")))
        else:
            relative = posixpath.relpath(path, "docs")
            rows[relative] = row(relative, relative)
    return list(rows.values())


ROW_OVERVIEW, ROW_ALPHA, ROW_BETA = _rows(DOCUMENTS)
BASE_INDEX = index(ROW_OVERVIEW, ROW_ALPHA, ROW_BETA)


def build_valid(repo: FixtureRepo) -> None:
    """Write three documents and an index claiming every tracked Markdown file in the repository.

    Called again once other builders' files exist, it writes an index that claims those too.

    Args:
        repo: The repository the files go into.
    """
    repo.write(OVERVIEW, "# Overview\n")
    repo.write(ALPHA, "# Alpha\n")
    repo.write(BETA, "# Beta\n")
    tracked = [name for name in repo.run("git", "ls-files", "-z", "*.md").split("\0") if name]
    repo.write(INDEX, index(*_rows(sorted(tracked))))
