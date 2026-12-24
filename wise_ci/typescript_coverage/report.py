"""Reads Vitest's istanbul `coverage-final.json` into per-file reach."""

import json
from pathlib import Path

from wise_ci._coverage import FileReach


def read(path: Path, root: Path) -> dict[str, FileReach] | None:
    """Read an istanbul coverage report.

    Args:
        path: The report's path.
        root: The repository's root, which each file's absolute path is made relative to.

    Returns:
        Each file's lines to the lowest count of the statements starting on the line, and its branches by the label
        `<line>:<n>`, `n` counting every location of every branch starting on that line from 0 in the report's order, to
        their counts; a file outside the root is left out. None when the report is missing or does not parse.
    """
    resolved = root.resolve()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        reach: dict[str, FileReach] = {}
        for name, entry in document.items():
            file = Path(name)
            if not file.is_relative_to(resolved):
                continue
            lines: dict[int, int] = {}
            for key, statement in entry["statementMap"].items():
                line = int(statement["start"]["line"])
                count = int(entry["s"][key])
                lines[line] = min(count, lines.get(line, count))
            branches: dict[str, int] = {}
            placed: dict[int, int] = {}
            for key, branch in entry["branchMap"].items():
                line = int(branch["loc"]["start"]["line"])
                for count in entry["b"][key]:
                    branches[f"{line}:{placed.get(line, 0)}"] = int(count)
                    placed[line] = placed.get(line, 0) + 1
            reach[file.relative_to(resolved).as_posix()] = FileReach(lines, branches)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return reach
