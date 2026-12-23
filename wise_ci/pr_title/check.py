"""Enforces PROC-009: the pull request title must be a Conventional Commit.

PROC-009 is in WisewareOrg/.github PROCESS.md; see README.md. The real work is commitlint, installed from this
check's own lock by `_npm` and run as a subprocess under `_npm.child_env()`.
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any, cast

from wise_ci import _github, _npm
from wise_ci._runner import Verdict

GITHUB_API = True
NAME = __name__.split(".")[1]
PACKAGE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = PACKAGE_DIR / ".commitlintrc-pr_title.json"


def fail(message: str) -> Verdict:
    """Print a `pr_title:` line to stderr and return the failed verdict.

    Args:
        message: The text printed after the `pr_title:` prefix.

    Returns:
        FAILED.
    """
    print(f"{NAME}: {message}", file=sys.stderr)
    return Verdict.FAILED


def main() -> Verdict:
    """Enforce PROC-009 on the pull request title.

    Returns:
        NOTHING_TO_JUDGE when the event holds no pull request, FAILED on a violation,
        NOT_JUDGED on a GitHub read it cannot complete, else PASSED.
    """
    pull = _github.pull_request()
    if pull is None:
        print(f"{NAME}: the event holds no pull request")
        return Verdict.NOTHING_TO_JUDGE
    if pull.head_ref.startswith("dependabot/"):
        print(f"Branch '{pull.head_ref}' is exempt: Dependabot's own pull requests are not held to PROC-009.")
        return Verdict.PASSED

    repo = os.environ.get("GITHUB_REPOSITORY", "")
    url = f"https://api.github.com/repos/{repo}/pulls/{pull.number}"
    status, _, body = _github.request(url)
    if status != 200:
        print(f"{NAME}: GitHub API returned {status} for {url}", file=sys.stderr)
        return Verdict.NOT_JUDGED
    title = cast("dict[str, Any]", body).get("title") or ""
    if not title.strip():
        return fail("the pull request title is empty")

    commitlint = _npm.install(PACKAGE_DIR) / "node_modules" / ".bin" / "commitlint"
    result = subprocess.run(
        [str(commitlint), "--config", str(CONFIG_PATH)],
        input=title,
        text=True,
        env=_npm.child_env(),
        check=False,
    )
    return Verdict.PASSED if result.returncode == 0 else Verdict.FAILED
