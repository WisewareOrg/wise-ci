"""The mock of `_github.request` the API checks' tests share; never shipped."""

import json
from collections.abc import Mapping
from email.message import Message
from pathlib import Path
from typing import NamedTuple
from urllib.parse import parse_qsl, urlsplit

import pytest

from wise_ci import _github

Reply = tuple[int, Message, object]

JSON_API = "application/vnd.github+json"


class Call(NamedTuple):
    """One recorded call.

    Attributes:
        url: The requested URL.
        payload: The request body, or None.
        accept: The `Accept` header asked for.
    """

    url: str
    payload: bytes | None
    accept: str = JSON_API


class GithubMock:
    """Answers `request` from a table; a URL not in the table is a lookup miss.

    Every call is recorded, in order, as `calls`. A URL is told by its host, path and query, so how a value is
    escaped does not matter. By default the query must equal the answer's; with `query_subset` a request may carry
    more parameters than the answer's key names, and the answer naming the most of them wins.
    """

    def __init__(self, answers: Mapping[str, tuple[int, Message, object]], *, query_subset: bool = False) -> None:
        """Hold the answers.

        Args:
            answers: Each URL's status, headers and parsed body.
            query_subset: Whether a request's query may hold parameters its answer's key does not name.
        """
        self._answers = answers
        self._query_subset = query_subset
        self.calls: list[Call] = []

    def request(self, url: str, payload: bytes | None = None, accept: str = JSON_API) -> tuple[int, Message, object]:
        """Record the call and answer it.

        Args:
            url: The requested URL.
            payload: The request body, if any.
            accept: The `Accept` header asked for.

        Returns:
            The URL's status, headers and parsed body.

        Raises:
            KeyError: When no answer is held for the URL.
        """
        self.calls.append(Call(url, payload, accept))
        wanted = split(url)
        matches = []
        for key, answer in self._answers.items():
            held = split(key)
            same_query = held[1] <= wanted[1] if self._query_subset else held[1] == wanted[1]
            if held[0] == wanted[0] and same_query:
                matches.append((len(held[1]), answer))
        if matches:
            return max(matches, key=lambda match: match[0])[1]
        raise KeyError(url)


def split(url: str) -> tuple[str, frozenset[tuple[str, str]]]:
    """Split a URL into what tells it apart: host and path, and its decoded query parameters.

    Args:
        url: The URL.

    Returns:
        The scheme, host and path, and the query's name and value pairs.
    """
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path}", frozenset(parse_qsl(parts.query, keep_blank_values=True))


def reply(body: object, status: int = 200, headers: Mapping[str, str] | None = None) -> Reply:
    """Build one answer: a status, headers of the type `_github.request` hands back, and a parsed body.

    Args:
        body: The parsed body.
        status: The HTTP status.
        headers: The reply's headers, if any.

    Returns:
        The status, the headers and the body.

    Raises:
        ValueError: If a non-200 status carries a body, which `_github.request` never returns.
    """
    if status != 200 and body is not None:
        raise ValueError(f"_github.request returns no body for status {status}, but one was given")
    message = Message()
    for name, value in (headers or {}).items():
        message[name] = value
    return status, message, body


def pull_request_event(
    *,
    number: int = 7,
    head_ref: str = "task_7-a_branch",
    head_sha: str = "abc123",
    base_sha: str = "def456",
    default_branch: str = "main",
) -> dict[str, object]:
    """Build a `pull_request` event payload.

    Args:
        number: The pull request's number.
        head_ref: The pull request's head branch.
        head_sha: The pull request's head commit.
        base_sha: The pull request's base commit.
        default_branch: The repository's default branch.

    Returns:
        The payload.
    """
    return {
        "pull_request": {
            "number": number,
            "head": {"ref": head_ref, "sha": head_sha},
            "base": {"sha": base_sha},
        },
        "repository": {"default_branch": default_branch},
    }


def push_event(default_branch: str = "main", *, before: str = "def456", after: str = "abc123") -> dict[str, object]:
    """Build a `push` event payload, which carries no pull request.

    Args:
        default_branch: The repository's default branch.
        before: The commit the ref pointed at before the push; forty zeros for a new ref.
        after: The commit the ref points at after the push.

    Returns:
        The payload.
    """
    return {
        "ref": f"refs/heads/{default_branch}",
        "before": before,
        "after": after,
        "repository": {"default_branch": default_branch},
    }


def merge_group_event(
    head_ref: str = "gh-readonly-queue/main/pr-7", *, base_sha: str = "def456", head_sha: str = "abc123"
) -> dict[str, object]:
    """Build a `merge_group` event payload, which carries no pull request.

    Args:
        head_ref: The merge group's head ref.
        base_sha: The merge group's base commit.
        head_sha: The merge group's head commit.

    Returns:
        The payload.
    """
    return {"merge_group": {"head_ref": head_ref, "base_sha": base_sha, "head_sha": head_sha}}


def schedule_event(default_branch: str = "main") -> dict[str, object]:
    """Build a `schedule` event payload, which carries the cron expression that fired.

    Args:
        default_branch: The repository's default branch.

    Returns:
        The payload.
    """
    return {"schedule": "0 4 * * 1", "repository": {"default_branch": default_branch}}


def other_event(default_branch: str = "main") -> dict[str, object]:
    """Build the payload of an event no check reads a range from, such as `workflow_dispatch`.

    Args:
        default_branch: The repository's default branch.

    Returns:
        The payload.
    """
    return {"inputs": None, "ref": f"refs/heads/{default_branch}", "repository": {"default_branch": default_branch}}


def write_event(directory: Path, monkeypatch: pytest.MonkeyPatch, event: Mapping[str, object] | str) -> Path:
    """Write an event payload and point `GITHUB_EVENT_PATH` at it.

    Args:
        directory: Where `event.json` is written.
        monkeypatch: The patcher that undoes the variable.
        event: The payload, or the file's raw text.

    Returns:
        The file's path.
    """
    path = directory / "event.json"
    path.write_text(event if isinstance(event, str) else json.dumps(event))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(path))
    return path


def install(monkeypatch: pytest.MonkeyPatch, answers: Mapping[str, Reply], *, query_subset: bool = False) -> GithubMock:
    """Put a mock in place of `_github.request`.

    Args:
        monkeypatch: The patcher that undoes the change.
        answers: Each URL's answer; the mapping may gain entries after this call.
        query_subset: Whether a request's query may hold parameters its answer's key does not name.

    Returns:
        The mock, which records every call.
    """
    mock = GithubMock(answers, query_subset=query_subset)
    monkeypatch.setattr(_github, "request", mock.request)
    return mock
