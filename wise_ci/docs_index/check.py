"""Every tracked Markdown file outside a top-level dot-directory is claimed by a row of the index.

The index is docs/README.md's. One rendered path carries one row; a row names a tracked document, or a
directory holding one; every row's link resolves to a tracked file; and no Guarantees or Excludes cell
is empty. A row rendering with a trailing slash claims the subtree beneath it. See
README.md.

No dependencies: Python stdlib only, plain text scanning.

The repository root is the working directory.
"""

import posixpath
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

from wise_ci._runner import Verdict

NAME = __name__.split(".")[1]
INDEX = "docs/README.md"


def from_docs(path: str) -> str:
    """The index's links are written relative to docs/; this returns them repo-relative.

    A trailing slash is a subtree claim, and posixpath.normpath strips it, so it is put back.

    Args:
        path: The file being read.

    Returns:
        The repo-relative path.
    """
    joined = posixpath.join("docs", path)
    normalized = posixpath.normpath(joined)
    if joined.endswith("/") and not normalized.endswith("/"):
        normalized += "/"
    return normalized


def _untracked(root: Path) -> list[str]:
    """Report the untracked Markdown files, which this check cannot read.

    Args:
        root: The repository root.

    Returns:
        One problem per untracked Markdown file.
    """
    listing = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard", "-z", "*.md"],
        cwd=root,
        capture_output=True,
        check=True,
    ).stdout.decode()
    return [
        f"{name}: untracked, so this check cannot read it — git add or gitignore it"
        for name in listing.split("\0")
        if name
    ]


class _Claims(NamedTuple):
    """What the index's rows claim.

    Attributes:
        files: The documents the rows name.
        subtrees: The directories the rows name.
        rows: How many rows parsed.
    """

    files: set[str]
    subtrees: list[str]
    rows: int


def _row_problems(rendered: str, target: str, tracked: set[str], claimed: set[str]) -> list[str]:
    """Judge one parsed row's link and its claim against the tracked set.

    Args:
        rendered: The row's backticked path.
        target: The row's link destination.
        tracked: The tracked Markdown files.
        claimed: The paths earlier rows claimed; this row's claim is added.

    Returns:
        The row's problems.
    """
    problems = []
    linked = from_docs(target)
    if linked not in tracked:
        problems.append(f"{INDEX}: row '{rendered}' links '{target}', which is not a tracked file")
    claim = from_docs(rendered)
    if claim in claimed:
        problems.append(f"{INDEX}: '{rendered}' has two rows — one fact, one canonical home")
    claimed.add(claim)
    if claim.startswith(".") and "/" in claim:
        problems.append(f"{INDEX}: row '{rendered}' indexes a dot-directory, which is machinery")
    if rendered.endswith("/"):
        if not any(path.startswith(claim) for path in tracked):
            problems.append(f"{INDEX}: row '{rendered}' claims a directory holding no tracked document")
    elif claim not in tracked:
        problems.append(f"{INDEX}: row '{rendered}' names no tracked document")
    return problems


def _read_index(root: Path, tracked: set[str], problems: list[str]) -> _Claims:
    """Read the index file's rows and judge each.

    Args:
        root: The repository root.
        tracked: The tracked Markdown files.
        problems: The problem lines collected so far; findings are appended to it.

    Returns:
        What the rows claim.
    """
    claims = _Claims(set(), [], 0)
    claimed: set[str] = set()
    index = root / INDEX
    if not index.is_file():
        problems.append(f"{INDEX}: missing, but every repository keeps it")
        return claims
    for line in index.read_text(encoding="utf-8").split("\n"):
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.split("|")[1:-1]]
        if (cells and cells[0] == "Document") or all(re.fullmatch(r"-+", cell) for cell in cells):
            continue
        if len(cells) != 3:
            problems.append(f"{INDEX}: a row has {len(cells)} cells, expected Document, Guarantees, Excludes")
            continue

        document, guarantees, excludes = cells
        link = re.fullmatch(r"\[`([^`]+)`\]\(([^)]+)\)", document)
        if not link:
            problems.append(f"{INDEX}: Document cell '{document}' is not a backticked-path link")
            continue
        rendered, target = link.group(1), link.group(2)
        if not guarantees:
            problems.append(f"{INDEX}: row '{rendered}' has an empty Guarantees cell")
        if not excludes:
            problems.append(f"{INDEX}: row '{rendered}' has an empty Excludes cell")
        problems.extend(_row_problems(rendered, target, tracked, claimed))
        claim = from_docs(rendered)
        if rendered.endswith("/"):
            claims.subtrees.append(claim)
        else:
            claims.files.add(claim)
        claims = claims._replace(rows=claims.rows + 1)
    return claims


def main() -> Verdict:
    """Check that every tracked document has an index row.

    Returns:
        FAILED if any stage failed, else PASSED.
    """
    root = Path.cwd()
    problems = []

    tracked = {
        name
        for name in subprocess.run(["git", "ls-files", "-z", "*.md"], cwd=root, capture_output=True, check=True)
        .stdout.decode()
        .split("\0")
        if name
    }

    # Untracked Markdown is outside the population above, so it is reported rather than silently unread.
    problems.extend(_untracked(root))

    claims = _read_index(root, tracked, problems)
    file_claims, subtree_claims, rows = claims.files, claims.subtrees, claims.rows
    index_exists = (root / INDEX).is_file()

    # Independently sourced — the git index against the index file — so a parse that stops
    # matching cannot take both to zero at once. See README.md.
    if not rows and index_exists:
        problems.append(f"{INDEX}: no index row parsed — the table's shape has moved")
    if not tracked:
        problems.append("git ls-files reported no tracked Markdown file")

    machinery = set()
    for path in sorted(tracked):
        if path == INDEX:
            continue  # The index does not index itself.
        if path.startswith(".") and "/" in path:
            machinery.add(path[: path.index("/") + 1])  # A top-level dot-directory holds machinery. docs/README.md.
            continue
        if path in file_claims:
            continue
        if any(path.startswith(subtree) for subtree in subtree_claims):
            continue
        problems.append(f"{path} has no row in {INDEX}")

    if problems:
        print(
            f"{NAME}: the documentation set and its index disagree ({len(problems)}):",
            file=sys.stderr,
        )
        for problem in problems:
            print("  " + problem, file=sys.stderr)
        return Verdict.FAILED
    # Names every machinery directory skipped (README.md § What this does not catch).
    print(
        f"every tracked document is claimed: {rows} index row(s), {len(tracked)} document(s).\n"
        f"machinery, claimed by nothing: {' '.join(sorted(machinery)) or 'none'}"
    )
    return Verdict.PASSED
