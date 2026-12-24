"""Reads and edits the SARIF a CodeQL leg writes."""

import json
from collections.abc import Collection
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple
from urllib.parse import unquote, urlsplit
from urllib.request import url2pathname


class SarifError(Exception):
    """A SARIF file that cannot be read, or a refusal to judge one.

    Attributes:
        path: The file's path, or None for a refusal that names no file.
        cause: Why it cannot be read.
    """

    path: str | None
    cause: str

    def __init__(self, path: str | None, cause: str) -> None:
        """Hold the path and the cause.

        Args:
            path: The file's path, or None for a refusal that names no file.
            cause: Why it cannot be read.
        """
        super().__init__(cause if path is None else f"{path}: {cause}")
        self.path = path
        self.cause = cause


class Scope(NamedTuple):
    """The results of the rules under a prefix that stay: those in a set of files.

    Attributes:
        prefix: The start of a `ruleId`.
        files: The repository-relative paths a result of those rules may be located in.
    """

    prefix: str
    files: frozenset[str]


class NotAnalysed(NamedTuple):
    """A file the analysis did not read, reported as one result.

    Attributes:
        path: The file's repository-relative path.
        rule: The `ruleId` of the result.
        message: The result's message.
    """

    path: str
    rule: str
    message: str


class Review(NamedTuple):
    """What a check's `sarif_review` hook finds in a SARIF document.

    Attributes:
        scope: The scope to drop results outside of, or None for none.
        not_analysed: The files to report as not analysed.
    """

    scope: Scope | None
    not_analysed: tuple[NotAnalysed, ...]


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


def _primary_uri(result: dict[str, Any]) -> str | None:
    """Read the URI of a result's primary location.

    Args:
        result: The result.

    Returns:
        The URI, or None when the result has no location or its location holds no URI.
    """
    locations = result.get("locations")
    if not locations:
        return None
    uri = locations[0].get("physicalLocation", {}).get("artifactLocation", {}).get("uri")
    return uri if isinstance(uri, str) else None


def drop_out_of_scope(sarif: dict[str, Any], *, scope: Scope) -> int:
    """Remove every result of the scope's rules whose primary location is not one of its files.

    Args:
        sarif: The document, edited in place.
        scope: The rule prefix and the files its results may be located in.

    Returns:
        How many results were removed.
    """
    dropped = 0
    for run in sarif["runs"]:
        kept = []
        for result in run["results"]:
            uri = _primary_uri(result)
            if str(result.get("ruleId", "")).startswith(scope.prefix) and uri is not None and uri not in scope.files:
                dropped += 1
            else:
                kept.append(result)
        run["results"] = kept
    return dropped


def add_not_analysed(sarif: dict[str, Any], *, files: Collection[NotAnalysed]) -> int:
    """Add one result at line 1 of each file, and each distinct rule once to the first run's driver rules.

    Args:
        sarif: The document, edited in place.
        files: The files to report.

    Returns:
        How many results were added.
    """
    if not files:
        return 0
    run = sarif["runs"][0]
    rules = run.setdefault("tool", {}).setdefault("driver", {}).setdefault("rules", [])
    for entry in files:
        index = next((position for position, rule in enumerate(rules) if rule.get("id") == entry.rule), None)
        if index is None:
            index = len(rules)
            rules.append({"id": entry.rule, "properties": {"problem.severity": "error"}})
        run["results"].append(
            {
                "ruleId": entry.rule,
                "rule": {"id": entry.rule, "index": index},
                "message": {"text": entry.message},
                "locations": [
                    {"physicalLocation": {"artifactLocation": {"uri": entry.path}, "region": {"startLine": 1}}}
                ],
            }
        )
    return len(files)
