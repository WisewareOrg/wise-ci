"""Runs the requirements-tree gate, every stage every run, in a fixed order.

The tree is the fixed `docs/requirements/`; with no file tracked under it there is nothing to judge.

The stages are check_skip_marker, check_unreviewed, check_suspect_links, doorstop, then
check_method_consistency, check_text_citations, check_headers, check_citations, and report_proposed. A
`reqs: <stage>` header precedes each stage's own output; a stage whose precondition failed prints `not judged —
<reason>` instead of running it. The check fails if any stage failed or was not judged.

Two preconditions: `doorstop` on `check_unreviewed` itself failing; `check_suspect_links`,
`check_text_citations`, `check_headers` and `check_citations` on the requirements tree failing to
load. A stage that raises a `DoorstopError` has that error printed and counts as failed. See
README.md § Stages, in order.
"""

import subprocess
import sys
from pathlib import Path

from doorstop.common import DoorstopError

from wise_ci._runner import Verdict

from . import (
    check_citations,
    check_headers,
    check_method_consistency,
    check_skip_marker,
    check_suspect_links,
    check_text_citations,
    check_unreviewed,
    report_proposed,
)


def _run_doorstop(root: Path) -> int:
    """Run `doorstop --error-all --no-reformat` beside the running interpreter.

    The working directory is unchanged and doorstop's output is passed through.

    Args:
        root: The requirements root; unused, since doorstop runs against the working directory.

    Returns:
        Doorstop's exit status.
    """
    doorstop = Path(sys.executable).with_name("doorstop")
    return subprocess.run([str(doorstop), "--error-all", "--no-reformat"]).returncode


NAME = __name__.split(".")[1]
REQUIREMENTS = "docs/requirements/"
STAGES = (
    ("check_skip_marker", check_skip_marker.main),
    ("check_unreviewed", check_unreviewed.main),
    ("check_suspect_links", check_suspect_links.main),
    ("doorstop", _run_doorstop),
    ("check_method_consistency", check_method_consistency.main),
    ("check_text_citations", check_text_citations.main),
    ("check_headers", check_headers.main),
    ("check_citations", check_citations.main),
    ("report_proposed", report_proposed.main),
)

# The stages that call doorstop.build() directly, and so share check_unreviewed's own "did the
# tree load" precondition rather than the narrower "did check_unreviewed itself pass".
_TREE_GATED = ("check_suspect_links", "check_text_citations", "check_headers", "check_citations")


def main() -> Verdict:
    """Run every stage under its header.

    Returns:
        NOTHING_TO_JUDGE when no file is tracked under docs/requirements/, FAILED if any stage failed or was not
        judged, else PASSED.
    """
    cwd = Path.cwd()
    tracked = subprocess.run(
        ["git", "ls-files", "-z", "--", REQUIREMENTS], cwd=cwd, capture_output=True, check=True
    ).stdout
    if not tracked:
        print(f"{NAME}: no file is tracked under {REQUIREMENTS}")
        return Verdict.NOTHING_TO_JUDGE
    root = cwd / REQUIREMENTS

    failed = False
    check_unreviewed_failed = False
    tree_loaded = True

    for name, stage in STAGES:
        print(f"{NAME}: {name}", flush=True)

        if name == "doorstop" and check_unreviewed_failed:
            reason = "check_unreviewed failed"
        elif name in _TREE_GATED and not tree_loaded:
            reason = "the requirements tree did not load"
        else:
            reason = None

        if reason is not None:
            print(f"not judged — {reason}", flush=True)
            failed = True
            continue

        try:
            status = stage(root)
        except DoorstopError as error:
            print(error, file=sys.stderr)
            status = 1
        if status != 0:
            failed = True
        if name == "check_unreviewed":
            check_unreviewed_failed = status != 0
            tree_loaded = check_unreviewed.tree_loads(root)

    return Verdict.FAILED if failed else Verdict.PASSED
