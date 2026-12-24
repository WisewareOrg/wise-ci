"""Fails when the docs/decisions/ directory and its index table disagree.

Every ADR file has a row, every row resolves to a real file, and numbering is contiguous from 0001
with no duplicates.

See README.md.
"""

import os
import re
import sys
from pathlib import Path

NAME = __name__.split(".")[1]


def destination(value: str) -> str:
    """A destination may be angle-bracketed, carry a title, lead with ./ or end in an anchor.

    None of that is part of the filename the row is claiming.

    Args:
        value: The row's link destination.

    Returns:
        The destination without brackets, title, `./` prefix or anchor.
    """
    raw = value.strip()
    titled = re.match(r"(\S+)\s+[\"'(]", raw)
    if titled:
        raw = titled.group(1)
    if raw.startswith("<") and raw.endswith(">"):
        raw = raw[1:-1]
    raw = raw.split("#")[0]
    return raw[2:] if raw.startswith("./") else raw


def _files(decisions_dir: Path, problems: list[str]) -> dict[str, str]:
    """Map each ADR number to its file, reporting names that are not ADR files.

    Args:
        decisions_dir: The `docs/decisions` directory.
        problems: The problem lines collected so far; findings are appended to it.

    Returns:
        Each ADR number's file name.
    """
    files: dict[str, str] = {}
    for name in sorted(os.listdir(decisions_dir)):
        if name in ("README.md", "TEMPLATE.md") or not name.endswith(".md"):
            continue
        match = re.fullmatch(r"(\d{4})-.+\.md", name)
        if not match:
            problems.append(f"docs/decisions/{name} is not named NNNN-<slug>.md")
            continue
        # os.listdir reports names, not what they are: a directory or a dangling symlink named
        # NNNN-<slug>.md otherwise counts as an ADR on the strength of its name alone.
        if not (decisions_dir / name).is_file():
            problems.append(f"docs/decisions/{name} is not a readable file")
            continue
        if match.group(1) in files:
            problems.append(f"number {match.group(1)} is carried by two files: {files[match.group(1)]}, {name}")
        else:
            files[match.group(1)] = name
    return files


def _rows(index_text: str, problems: list[str]) -> dict[str, str]:
    """Map each index row's number to the file it links.

    Args:
        index_text: The index file's text.
        problems: The problem lines collected so far; findings are appended to it.

    Returns:
        Each row's link destination, keyed by number.
    """
    rows: dict[str, str] = {}
    for match in re.finditer(r"^\|\s*\[(\d{4})\]\(([^)]+)\)\s*\|", index_text, flags=re.M):
        number, raw_target = match.group(1), match.group(2)
        if number in rows:
            problems.append(f"docs/decisions/README.md has two rows for number {number}")
        else:
            rows[number] = destination(raw_target)
    return rows


def main(root: Path) -> int:
    """Check that the decisions directory and its index agree.

    Args:
        root: The repository root; unused, since the check reads the working directory.

    Returns:
        1 if the directory and its index disagree, else 0.
    """
    decisions_dir = Path.cwd() / "docs" / "decisions"

    problems: list[str] = []
    files = _files(decisions_dir, problems)
    rows = _rows((decisions_dir / "README.md").read_text(encoding="utf-8"), problems)

    for number, name in files.items():
        if number not in rows:
            problems.append(f"docs/decisions/{name} has no row in docs/decisions/README.md")
    for number, target in rows.items():
        if number not in files:
            problems.append(f"docs/decisions/README.md row {number} names no ADR file")
        elif target != files[number]:
            problems.append(
                f"docs/decisions/README.md row {number} links '{target}', but the file is '{files[number]}'"
            )

    for index, number in enumerate(sorted(files)):
        expected = str(index + 1).zfill(4)
        if number != expected:
            problems.append(f"ADR numbering is not contiguous from 0001: expected {expected}, found {number}")

    if problems:
        print(
            f"{NAME}: the decisions directory and its index disagree ({len(problems)}):",
            file=sys.stderr,
        )
        for problem in problems:
            print("  " + problem, file=sys.stderr)
        return 1
    print(f"decisions/ and its index agree: {len(files)} ADR(s), contiguous from 0001.")
    return 0
