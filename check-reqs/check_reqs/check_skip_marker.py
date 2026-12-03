"""Fails unless `.claude/.doorstop.skip-all` is a file at the working directory. Doorstop walks
the whole working directory, so a git worktree nested under `.claude/` would hold a second copy of
the requirements tree and crash the stages that build it; the marker makes Doorstop skip `.claude/`.

Presence only: whether git tracks the file is not checked.
"""

import sys
from pathlib import Path

MARKER = Path(".claude") / ".doorstop.skip-all"


def main(root: Path) -> int:
    if not (Path.cwd() / MARKER).is_file():
        print(
            f"mkdir -p .claude && touch {MARKER} && git add {MARKER}",
            file=sys.stderr,
        )
        return 1
    print(f"`{MARKER}` is present.")
    return 0
