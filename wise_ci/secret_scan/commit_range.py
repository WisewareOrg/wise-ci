"""Reads the range of commits `secret_scan` walks from an event's name and payload."""

from collections.abc import Mapping
from typing import NamedTuple

_NEW_REF = "0" * 40
_KEYS = {
    "pull_request": ("pull_request.base.sha", "pull_request.head.sha"),
    "merge_group": ("merge_group.base_sha", "merge_group.head_sha"),
    "push": ("before", "after"),
}


class CommitRange(NamedTuple):
    """The commits from a base, exclusive, to a head, inclusive.

    Attributes:
        base: The base commit.
        head: The head commit.
    """

    base: str
    head: str


class PayloadError(Exception):
    """An event of a kind that names a range whose payload lacks a key the range needs, or holds one not a string.

    Attributes:
        key: The dotted key.
    """

    key: str

    def __init__(self, key: str) -> None:
        """Keep the key.

        Args:
            key: The dotted key.
        """
        super().__init__(key)
        self.key = key


def _sha(event: Mapping[str, object] | None, key: str) -> str:
    """Read one commit of a payload by its dotted key.

    Args:
        event: The payload, or None when there is none.
        key: The dotted key.

    Returns:
        The string the key holds.

    Raises:
        PayloadError: The key is missing, or holds something other than a string.
    """
    value: object = event
    for part in key.split("."):
        if not isinstance(value, Mapping) or part not in value:
            raise PayloadError(key)
        value = value[part]
    if not isinstance(value, str):
        raise PayloadError(key)
    return value


def read(event_name: str | None, event: Mapping[str, object] | None) -> CommitRange | None:
    """Read the range an event names.

    Args:
        event_name: `GITHUB_EVENT_NAME`, or None.
        event: The payload, or None for a local run.

    Returns:
        The range of a pull request, a merge group or a push, or None for the whole history: any other event, a push
        whose `before` is all zeros, and a run with no event.

    Raises:
        PayloadError: The event is of one of the three kinds and its payload lacks a key the range needs.
    """
    if event_name not in _KEYS:
        return None
    base_key, head_key = _KEYS[event_name]
    base = _sha(event, base_key)
    if event_name == "push" and base == _NEW_REF:
        return None
    return CommitRange(base, _sha(event, head_key))
