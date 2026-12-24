"""The one GitHub client: API calls, page links and the pull request the event describes."""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping
from email.message import Message
from typing import Any, NamedTuple, NoReturn

from wise_ci._runner import Verdict

_NEXT_LINK = re.compile(r'<([^>]+)>\s*;\s*rel="next"')


class PullRequest(NamedTuple):
    """The pull request an event payload describes.

    Attributes:
        number: The pull request's number.
        head_ref: The head branch's name.
        head_sha: The head commit.
        default_branch: The repository's default branch.
    """

    number: int
    head_ref: str
    head_sha: str
    default_branch: str


def _not_judged(reason: str) -> NoReturn:
    """Print why a call could not be made and exit not judged.

    Args:
        reason: The cause.
    """
    print(reason, file=sys.stderr)
    sys.exit(Verdict.NOT_JUDGED)


def request(
    url: str, payload: bytes | None = None, accept: str = "application/vnd.github+json"
) -> tuple[int, Message, object]:
    """Make a GitHub REST or GraphQL call.

    The body parses only on a 200, the one status any caller reads past.

    Args:
        url: The request URL.
        payload: The request body, if any.
        accept: The `Accept` header asked for.

    Returns:
        The status, the headers and the parsed body (None unless the status is 200).
    """
    headers = {"Accept": accept}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers, data=payload)  # noqa: S310 -- an https API URL
    try:
        with urllib.request.urlopen(request) as response:  # noqa: S310 -- the same https URL
            if response.status != 200:
                return response.status, response.headers, None
            try:
                return response.status, response.headers, json.load(response)
            except ValueError:
                _not_judged(f"cannot parse the reply from {url}")
    except urllib.error.HTTPError as error:
        return error.code, error.headers, None
    except urllib.error.URLError as error:
        _not_judged(f"cannot reach {url}: {error.reason}")


def next_page(headers: Message) -> str | None:
    """Read the `rel="next"` page URL from a `Link` header.

    Args:
        headers: The response headers.

    Returns:
        The next page's URL, or None when there is none.
    """
    match = _NEXT_LINK.search(headers.get("Link", ""))
    return match.group(1) if match else None


def event() -> Mapping[str, object] | None:
    """Read the event payload at `GITHUB_EVENT_PATH`.

    Returns:
        The payload, or None when `GITHUB_EVENT_PATH` is unset, as in a local run.
    """
    path = os.environ.get("GITHUB_EVENT_PATH")
    if not path:
        return None
    try:
        with open(path) as handle:
            payload: Mapping[str, object] = json.load(handle)
    except (OSError, ValueError) as error:
        _not_judged(f"cannot read the event at {path}: {error}")
    return payload


def pull_request() -> PullRequest | None:
    """Read the pull request from the event payload at `GITHUB_EVENT_PATH`.

    Returns:
        The pull request, or None when the payload holds none.
    """
    payload = event()
    if payload is None:
        _not_judged("GITHUB_EVENT_PATH is not set")
    pull: Any = payload.get("pull_request")
    if pull is None:
        return None
    repository: Any = payload["repository"]
    return PullRequest(pull["number"], pull["head"]["ref"], pull["head"]["sha"], repository["default_branch"])
