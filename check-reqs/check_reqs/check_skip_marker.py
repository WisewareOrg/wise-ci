"""Fails unless `.claude/.doorstop.skip-all` is a file at the working directory.

Presence only: whether git tracks the file is not checked. See check-reqs/README.md §
check_skip_marker for why.
"""

import sys
from pathlib import Path

MARKER = Path(".claude") / ".doorstop.skip-all"


def main(root: Path) -> int:
    """Run the skip-marker check.

    Args:
        root: The requirements root; unused, since the marker sits at the working directory.

    Returns:
        1 if the marker is not a file, else 0.
    """
    if not (Path.cwd() / MARKER).is_file():
        print(
            f"mkdir -p .claude && touch {MARKER} && git add {MARKER}",
            file=sys.stderr,
        )
        return 1
    print(f"`{MARKER}` is present.")
    return 0
