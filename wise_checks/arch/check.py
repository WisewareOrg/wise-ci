"""Runs the architecture gate: check_arch_model, then check_arch_trace, every stage every run.

Nothing to judge when no file is tracked under docs/architecture/model/. A failed stage fails the check; an
`arch: <stage>` header precedes each stage's own output.

The repository root is the working directory.
"""

import subprocess
from pathlib import Path

from wise_checks._runner import Verdict

from . import check_arch_model, check_arch_trace

NAME = __name__.split(".")[1]
STAGES = (
    ("check_arch_model", check_arch_model.main),
    ("check_arch_trace", check_arch_trace.main),
)


def main() -> Verdict:
    """Run both stages under their `arch: <stage>` headers.

    Returns:
        NOTHING_TO_JUDGE when no file is tracked under docs/architecture/model/, FAILED if any stage failed, else
        PASSED.
    """
    root = Path.cwd()
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "--", "docs/architecture/model/"], cwd=root, capture_output=True, check=True
    ).stdout
    if not tracked:
        print(f"{NAME}: no file is tracked under docs/architecture/model/")
        return Verdict.NOTHING_TO_JUDGE

    failed = False
    for name, stage in STAGES:
        print(f"{NAME}: {name}", flush=True)
        if stage(root) != 0:
            failed = True
    return Verdict.FAILED if failed else Verdict.PASSED
