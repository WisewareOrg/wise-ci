#!/usr/bin/env python3
"""Enforces PROC-009: the pull request title must be a Conventional Commit.

PROC-009 is in WisewareOrg/.github PROCESS.md; see pr-title/README.md.

Dependencies: none (stdlib only). The real work is commitlint, installed under this script's own
folder and run as a subprocess.
"""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
COMMITLINT_BIN = SCRIPT_DIR / "node_modules" / ".bin" / "commitlint"
CONFIG_PATH = SCRIPT_DIR / ".commitlintrc-pr-title.json"

# commitlint's subprocess gets only these, confirmed empirically to be sufficient: the node
# shebang's own resolution needs PATH, and commitlint's config loader fails without HOME. No
# secret from the runner's own environment — GITHUB_TOKEN included — reaches it this way.
COMMITLINT_ENV_KEYS = frozenset({"PATH", "HOME"})


def fail(message: str):
    """Print `pr-title: <message>` to stderr and exit 1.

    Args:
        message: The text printed after the `pr-title:` prefix.
    """
    print(f"pr-title: {message}", file=sys.stderr)
    sys.exit(1)


def api_request(url: str, token: str, payload: bytes | None = None):
    """Make a GitHub REST call.

    The body parses only on 200, which is the only status any caller reads past.

    Args:
        url: The request URL.
        token: The bearer token; an empty token sends no `Authorization` header.
        payload: The request body, if any.

    Returns:
        The status and the parsed body (None unless the status is 200).
    """
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers, data=payload)
    try:
        with urllib.request.urlopen(request) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as e:
        return e.code, None
    except urllib.error.URLError as e:
        fail(f"cannot reach {url}: {e.reason}")


def main() -> None:
    """Enforce PROC-009 on the pull request title."""
    branch = os.environ.get("HEAD_REF") or ""
    if branch.startswith("dependabot/"):
        print(f"Branch '{branch}' is exempt: Dependabot's own pull requests are not held to PROC-009.")
        return

    title = os.environ.get("TITLE") or ""
    pr_number = os.environ.get("PR_NUMBER") or ""

    if not title:
        if not pr_number:
            fail("this event carries no pull request; run pr-title on pull_request")
        repo = os.environ.get("GITHUB_REPOSITORY", "")
        token = os.environ.get("GITHUB_TOKEN", "")
        api_base = f"https://api.github.com/repos/{repo}"
        status, pull = api_request(f"{api_base}/pulls/{pr_number}", token)
        if status != 200:
            fail(f"GitHub API returned {status} for {api_base}/pulls/{pr_number}")
        title = pull.get("title") or ""

    if not title.strip():
        fail("the pull request title is empty")

    commitlint_env = {key: os.environ[key] for key in COMMITLINT_ENV_KEYS if key in os.environ}
    result = subprocess.run(
        [str(COMMITLINT_BIN), "--config", str(CONFIG_PATH)],
        input=title,
        text=True,
        env=commitlint_env,
    )
    if result.returncode != 0:
        sys.exit(result.returncode)


if __name__ == "__main__":
    sys.exit(main())
