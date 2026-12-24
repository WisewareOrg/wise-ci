"""Reads pip-audit's JSON report into findings."""

import json

from wise_ci._audit import Finding


def findings(report: bytes, where: str) -> tuple[Finding, ...] | None:
    """Read the vulnerabilities of a pip-audit JSON report.

    Args:
        report: The report's bytes.
        where: The tracked lock the report was made for.

    Returns:
        One finding for each vulnerability of each dependency, in report order, or None when the report does not
        parse or lacks `dependencies`, a dependency's `vulns` or a vulnerability's `aliases`.
    """
    try:
        document = json.loads(report)
        return tuple(
            Finding(where, dependency["name"], vulnerability["id"], frozenset(vulnerability["aliases"]))
            for dependency in document["dependencies"]
            for vulnerability in dependency["vulns"]
        )
    except (ValueError, KeyError, TypeError):
        return None
