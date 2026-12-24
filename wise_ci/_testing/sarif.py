"""Constructed SARIF documents for the tests of the runner's SARIF edits; never shipped."""

from typing import Any


def result(uri: str | None, rule_id: str = "r", base: str | None = None) -> dict[str, Any]:
    """Build one result whose primary location is a file.

    Args:
        uri: The primary location's URI, or None for a result with no location.
        rule_id: The result's `ruleId`.
        base: The location's `uriBaseId`, none when None.

    Returns:
        The result.
    """
    built: dict[str, Any] = {"ruleId": rule_id, "message": {"text": f"{rule_id} found"}}
    if uri is not None:
        location: dict[str, Any] = {"uri": uri}
        if base is not None:
            location["uriBaseId"] = base
        built["locations"] = [{"physicalLocation": {"artifactLocation": location, "region": {"startLine": 1}}}]
    return built


def document(*runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Build a SARIF document, a run being its results.

    Args:
        *runs: The results of each run.

    Returns:
        The document, each run holding a tool with a rules list and an invocations list beside its results.
    """
    return {
        "version": "2.1.0",
        "runs": [
            {
                "tool": {"driver": {"name": "CodeQL", "rules": [{"id": "r"}]}},
                "invocations": [{"executionSuccessful": True}],
                "results": list(results),
            }
            for results in runs
        ],
    }
