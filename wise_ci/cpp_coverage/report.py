"""Reads gcovr's JSON report into per-file reach."""

import json
from pathlib import Path

from wise_ci._coverage import FileReach


def read(path: Path) -> dict[str, FileReach] | None:
    """Read a gcovr JSON report.

    Args:
        path: The report's path.

    Returns:
        Each file, by gcovr's `file` as written, to its lines and its branches; a line holds the lowest count over
        gcovr's entries for it, and a branch is labelled `<line>:<index>`, `index` its 0-based place in its entry's
        branches, holding the lowest count over the entries. None when the report is missing or does not parse.
    """
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
        reach: dict[str, FileReach] = {}
        for entry in document["files"]:
            lines: dict[int, int] = {}
            branches: dict[str, int] = {}
            for line in entry["lines"]:
                number = int(line["line_number"])
                count = int(line["count"])
                lines[number] = min(count, lines.get(number, count))
                for index, branch in enumerate(line["branches"]):
                    label = f"{number}:{index}"
                    branches[label] = min(int(branch["count"]), branches.get(label, int(branch["count"])))
            reach[entry["file"]] = FileReach(lines, branches)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
    return reach
