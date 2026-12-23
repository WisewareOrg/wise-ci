"""Runs the ADR gate: check_adr_index, check_adr_revs, then check_adr_release, every stage every run.

Nothing to judge when no file is tracked under docs/decisions/. A failed stage fails the check; an
`adrs: <stage>` header precedes each stage's own output.

The repository root is the working directory.
"""

import subprocess
from pathlib import Path

from wise_checks._runner import Verdict

from . import check_adr_index, check_adr_release, check_adr_revs

NAME = __name__.split(".")[1]
STAGES = (
    ("check_adr_index", check_adr_index.main),
    ("check_adr_revs", check_adr_revs.main),
    ("check_adr_release", check_adr_release.main),
)


def main() -> Verdict:
    """Run every stage under its `adrs: <stage>` header.

    Returns:
        NOTHING_TO_JUDGE when no file is tracked under docs/decisions/, FAILED if any stage failed, else PASSED.
    """
    root = Path.cwd()
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "--", "docs/decisions/"], cwd=root, capture_output=True, check=True
    ).stdout
    if not tracked:
        print(f"{NAME}: no file is tracked under docs/decisions/")
        return Verdict.NOTHING_TO_JUDGE

    failed = False
    for name, stage in STAGES:
        print(f"{NAME}: {name}", flush=True)
        if stage(root) != 0:
            failed = True
    return Verdict.FAILED if failed else Verdict.PASSED
