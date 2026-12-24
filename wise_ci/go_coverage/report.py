"""Reads `go test -coverprofile` into per-file reach."""

from pathlib import Path

from wise_ci._coverage import FileReach


def read(path: Path) -> dict[str, FileReach] | None:
    """Read a Go coverage profile.

    The profile repeats each block once per test binary, so the counts of a block are summed per block key.

    Args:
        path: The profile's path.

    Returns:
        Each file's lines to the lowest count of the blocks starting on the line, or None when the profile is missing
        or does not parse.
    """
    try:
        text = path.read_text()
        counts: dict[tuple[str, int, int], int] = {}
        lines = text.splitlines()
        if not lines or not lines[0].startswith("mode: "):
            return None
        for entry in lines[1:]:
            block, _statements, count = entry.rsplit(" ", 2)
            file, _, span = block.rpartition(":")
            start = span.split(",")[0]
            key = (file, int(start.split(".")[0]), int(start.split(".")[1]))
            counts[key] = counts.get(key, 0) + int(count)
    except (OSError, ValueError, IndexError):
        return None
    reach: dict[str, dict[int, int]] = {}
    for (file, line, _column), count in counts.items():
        lines_of_file = reach.setdefault(file, {})
        lines_of_file[line] = min(count, lines_of_file.get(line, count))
    return {file: FileReach(found, {}) for file, found in reach.items()}
