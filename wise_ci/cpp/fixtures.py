"""The valid repository `cpp` judges `passed`: the shared C and C++ project, and the captured SARIF; never shipped."""

import json
from pathlib import Path
from typing import Any

from wise_ci._sarif import NotAnalysed
from wise_ci._testing import cpp_project
from wise_ci._testing.repo import FixtureRepo

CAPTURE = Path(__file__).resolve().parents[1] / "_testing" / "captures" / "cpp" / "seeds.sarif"
EXTRACTED = "cpp/diagnostics/successfully-extracted-files"
EXPECTED = "cpp/baseline/expected-extracted-files"
NOT_EXTRACTED = "wise-ci/cpp/not-extracted"
FPRIME = "wise-ci/fprime/"
NO_DIAGNOSTICS = "no extracted-files diagnostics"
NO_COMPILE_COMMANDS = "results of F´ rules need [cpp] compile-commands to tell flight code"


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared C and C++ project, its pin, its declarations and its system-test location.

    Args:
        repo: The repository to write into.
    """
    cpp_project.build(repo)


def seeds() -> dict[str, Any]:
    """Read the captured SARIF.

    Returns:
        The document.
    """
    document: dict[str, Any] = json.loads(CAPTURE.read_text(encoding="utf-8"))
    return document


def listed(document: dict[str, Any], descriptor: str) -> list[str]:
    """Read the files a notification descriptor lists.

    Args:
        document: The SARIF document.
        descriptor: The notification's descriptor ID.

    Returns:
        The files' repository-relative paths, in the order the run lists them.
    """
    notifications = document["runs"][0]["invocations"][0]["toolExecutionNotifications"]
    return [
        item["locations"][0]["physicalLocation"]["artifactLocation"]["uri"]
        for item in notifications
        if item["descriptor"]["id"] == descriptor
    ]


def without_notifications(document: dict[str, Any], descriptor: str) -> dict[str, Any]:
    """Remove every notification of one descriptor.

    Args:
        document: The SARIF document, changed in place.
        descriptor: The notification's descriptor ID.

    Returns:
        The same document.
    """
    invocation = document["runs"][0]["invocations"][0]
    invocation["toolExecutionNotifications"] = [
        item for item in invocation["toolExecutionNotifications"] if item["descriptor"]["id"] != descriptor
    ]
    return document


def without_fprime_results(document: dict[str, Any]) -> dict[str, Any]:
    """Remove every result of a `wise-ci/fprime/` rule.

    Args:
        document: The SARIF document, changed in place.

    Returns:
        The same document.
    """
    run = document["runs"][0]
    run["results"] = [result for result in run["results"] if not result["ruleId"].startswith(FPRIME)]
    return document


def not_extracted(path: str) -> NotAnalysed:
    """Name the entry the review makes for a file CodeQL did not extract.

    Args:
        path: The file's repository-relative path.

    Returns:
        The entry, its rule and message as the design words them.
    """
    return NotAnalysed(path, NOT_EXTRACTED, f"{path} was not analysed: CodeQL did not extract it")


LACKING = sorted(set(listed(seeds(), EXPECTED)) - set(listed(seeds(), EXTRACTED)))[0]
