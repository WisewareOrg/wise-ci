"""Reads and edits the SARIF a CodeQL leg writes."""

import json
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname


class SarifError(Exception):
    """A SARIF file that cannot be read.

    Attributes:
        path: The file's path.
        cause: Why it cannot be read.
    """

    path: str
    cause: str

    def __init__(self, path: str, cause: str) -> None:
        """Hold the path and the cause.

        Args:
            path: The file's path.
            cause: Why it cannot be read.
        """
        super().__init__(f"{path}: {cause}")
        self.path = path
        self.cause = cause


def load(path: Path) -> dict[str, Any]:
    """Read a SARIF file.

    Args:
        path: The file's path.

    Returns:
        The document.

    Raises:
        SarifError: When the file is not JSON, or its `runs` is not a list of objects each with a `results` list.
    """
    try:
        sarif = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise SarifError(str(path), f"cannot read it as JSON: {error}") from error
    runs = sarif.get("runs") if isinstance(sarif, dict) else None
    if not isinstance(runs, list) or not all(
        isinstance(run, dict) and isinstance(run.get("results"), list) for run in runs
    ):
        raise SarifError(str(path), "`runs` is not a list of objects each with a `results` list")
    return sarif


def dump(path: Path, sarif: dict[str, Any]) -> None:
    """Write a SARIF document.

    Args:
        path: The file's path.
        sarif: The document.
    """
    path.write_text(json.dumps(sarif), encoding="utf-8")


def _repository_path(uri: str, root: Path) -> str | None:
    """Read a location's URI as a repository path.

    Args:
        uri: The artifact location's URI.
        root: The repository's root, which a `file:` URI is made relative to.

    Returns:
        The repository-relative path, or None when the URI names no place under the root.
    """
    parts = urlsplit(uri)
    if not parts.scheme:
        return unquote(parts.path)
    if parts.scheme != "file" or parts.netloc not in ("", "localhost"):
        return None
    path = PurePosixPath(url2pathname(parts.path))
    base = PurePosixPath(root)
    return path.relative_to(base).as_posix() if path.is_relative_to(base) else None


def _is_untracked(result: dict[str, Any], tracked: frozenset[str], root: Path) -> bool:
    """Say whether a result's primary location is a file that is not tracked.

    Args:
        result: The result.
        tracked: The tracked repository paths.
        root: The repository's root.

    Returns:
        False for a result with no location, and for one in a tracked file.
    """
    locations = result.get("locations")
    if not locations:
        return False
    uri = locations[0].get("physicalLocation", {}).get("artifactLocation", {}).get("uri")
    if not isinstance(uri, str):
        return False
    return _repository_path(uri, root) not in tracked


def drop_untracked(sarif: dict[str, Any], *, tracked: frozenset[str], root: Path) -> int:
    """Remove every result whose primary location is not a tracked file.

    Args:
        sarif: The document, edited in place.
        tracked: The tracked repository paths.
        root: The repository's root, which a `file:` URI is made relative to.

    Returns:
        How many results were removed.
    """
    dropped = 0
    for run in sarif["runs"]:
        kept = [result for result in run["results"] if not _is_untracked(result, tracked, root)]
        dropped += len(run["results"]) - len(kept)
        run["results"] = kept
    return dropped
