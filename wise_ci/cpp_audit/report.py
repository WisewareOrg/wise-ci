"""Reads osv-scanner's JSON report into findings."""

import json
from pathlib import Path, PurePosixPath
from typing import Any

from wise_ci._audit import Finding

_GIT = "GIT"
_DOT_GIT = ".git"


def _directory(source: str, root: Path) -> str:
    """Name the directory a result's source lies in, as the repository names it.

    Args:
        source: The result's `source.path`.
        root: The repository's root.

    Returns:
        The path relative to the root, less a trailing `/.git`.

    Raises:
        ValueError: The path does not lie under the root.
    """
    path = PurePosixPath(source).relative_to(root)
    return str(path.parent if path.name == _DOT_GIT else path)


def findings(report: bytes, root: Path) -> tuple[Finding, ...] | None:
    """Read the findings of an osv-scanner report.

    Args:
        report: The report's bytes.
        root: The repository's root, which the report's absolute source paths lie under.

    Returns:
        One finding for each vulnerability of each package whose ecosystem is `GIT`, in the report's order, its `where`
        and `package` the source's directory relative to the root less `/.git`, its ID and its aliases (none when
        the report writes none); None when the report does not parse or a result lacks its source path or its
        packages.
    """
    try:
        document: dict[str, Any] = json.loads(report)
        return tuple(
            Finding(
                directory,
                directory,
                vulnerability["id"],
                frozenset(vulnerability.get("aliases", ())),
            )
            for result in document["results"]
            for directory in [_directory(result["source"]["path"], root)]
            for package in result["packages"]
            if package["package"]["ecosystem"] == _GIT
            for vulnerability in package.get("vulnerabilities", ())
        )
    except (ValueError, KeyError, TypeError, AttributeError):
        return None
