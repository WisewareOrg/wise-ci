"""Reads the extraction diagnostics of the C and C++ analysis's SARIF and lists the tracked files it did not read."""

from collections.abc import Collection, Mapping
from typing import Any

from wise_ci._sarif import NotAnalysed

EXTRACTED = "cpp/diagnostics/successfully-extracted-files"
NOT_EXTRACTED = "wise-ci/cpp/not-extracted"
FPRIME = "wise-ci/fprime/"


def extracted(sarif: Mapping[str, Any]) -> frozenset[str] | None:
    """Read the files the analysis reports it extracted.

    Args:
        sarif: The SARIF document.

    Returns:
        The repository-relative paths of the `successfully-extracted-files` notifications, or None when the document
        holds none.
    """
    found: set[str] = set()
    seen = False
    for run in sarif.get("runs", ()):
        for invocation in run.get("invocations", ()):
            for notification in invocation.get("toolExecutionNotifications", ()):
                if notification.get("descriptor", {}).get("id") != EXTRACTED:
                    continue
                seen = True
                for location in notification.get("locations", ()):
                    uri = location.get("physicalLocation", {}).get("artifactLocation", {}).get("uri")
                    if isinstance(uri, str):
                        found.add(uri)
    return frozenset(found) if seen else None


def not_analysed(files: Collection[str], read: Collection[str]) -> tuple[NotAnalysed, ...]:
    """List one entry for each tracked file the extracted list lacks.

    Args:
        files: The tracked C and C++ files, as the runner gave them to the analysis.
        read: The files the analysis extracted.

    Returns:
        The entries, in the order of `files`.
    """
    return tuple(
        NotAnalysed(path, NOT_EXTRACTED, f"{path} was not analysed: CodeQL did not extract it")
        for path in files
        if path not in read
    )


def has_fprime_result(sarif: Mapping[str, Any]) -> bool:
    """Say whether the document holds a result of one of wise-ci's F´ rules.

    Args:
        sarif: The SARIF document.

    Returns:
        Whether any result's `ruleId` starts with the F´ prefix.
    """
    return any(
        str(result.get("ruleId", "")).startswith(FPRIME) for run in sarif.get("runs", ()) for result in run["results"]
    )
