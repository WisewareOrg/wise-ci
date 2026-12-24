"""Reads `npm audit --json` into findings."""

import json

from wise_ci._audit import Finding


def findings(report: bytes, where: str) -> tuple[Finding, ...] | None:
    """Read the findings of an `npm audit` report.

    Each advisory in a `via` array is a finding of the package its object names, so a package vulnerable only through
    a dependency, which `via` names by a string, gives none of its own.

    Args:
        report: The report's bytes.
        where: The lock's repository-relative path the report was made for.

    Returns:
        One finding for each advisory object of each vulnerable package, in report order, its ID the advisory's GHSA that
        ends its `url` and no aliases; None when the report does not parse or has no `vulnerabilities` key.
    """
    try:
        vulnerabilities = json.loads(report)["vulnerabilities"]
        return tuple(
            Finding(where, via["name"], via["url"].rstrip("/").rsplit("/", 1)[-1], frozenset())
            for vulnerable in vulnerabilities.values()
            for via in vulnerable["via"]
            if isinstance(via, dict)
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
