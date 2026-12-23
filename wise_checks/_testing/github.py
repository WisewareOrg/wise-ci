"""The mock of `_github.request` the API checks' tests share; never shipped."""

from collections.abc import Mapping
from email.message import Message
from typing import NamedTuple


class Call(NamedTuple):
    """One recorded call.

    Attributes:
        url: The requested URL.
        payload: The request body, or None.
    """

    url: str
    payload: bytes | None


class GithubMock:
    """Answers `request` from a table and records every call; a URL not in the table is a lookup miss.

    Attributes:
        calls: Every call made, in order.
    """

    def __init__(self, answers: Mapping[str, tuple[int, Message, object]]) -> None:
        """Hold the answers.

        Args:
            answers: Each URL's status, headers and parsed body.
        """
        self._answers = answers
        self.calls: list[Call] = []

    def request(self, url: str, payload: bytes | None = None) -> tuple[int, Message, object]:
        """Record the call and answer it.

        Args:
            url: The requested URL.
            payload: The request body, if any.

        Returns:
            The URL's status, headers and parsed body.
        """
        self.calls.append(Call(url, payload))
        return self._answers[url]
