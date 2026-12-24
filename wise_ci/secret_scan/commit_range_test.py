"""Specifies `commit_range.read`: the range of commits `secret_scan` walks, read from an event name and payload.

A `pull_request`, a `merge_group` and a `push` name a base and a head; every other event, a push to a new ref and a
local run walk the whole history, which is `None`. An event of one of the three kinds that lacks a key it needs, or
holds one that is not a string, is an unreadable input, so it raises `PayloadError` naming the dotted key.
"""

from collections.abc import Mapping

import pytest

from wise_ci._testing.github import merge_group_event, other_event, pull_request_event, push_event, schedule_event
from wise_ci.secret_scan.commit_range import CommitRange, PayloadError, read

BASE = "1111111111111111111111111111111111111111"
HEAD = "2222222222222222222222222222222222222222"
NEW_REF = "0" * 40


class TestRead:
    """`read` over the payloads the event builders write."""

    @pytest.mark.parametrize(
        ("name", "event"),
        [
            pytest.param("pull_request", pull_request_event(base_sha=BASE, head_sha=HEAD), id="pull_request"),
            pytest.param("merge_group", merge_group_event(base_sha=BASE, head_sha=HEAD), id="merge_group"),
            pytest.param("push", push_event(before=BASE, after=HEAD), id="push"),
        ],
    )
    def test_an_event_that_names_a_base_and_a_head_gives_that_range(
        self, name: str, event: Mapping[str, object]
    ) -> None:
        """A pull request's base and head, a merge group's and a push's `before` and `after` each give the range.

        Args:
            name: The event's name.
            event: Its payload.
        """
        found = read(name, event)

        assert found == CommitRange(BASE, HEAD), f"read({name!r}) was {found}, expected {CommitRange(BASE, HEAD)}"

    def test_a_push_to_a_new_ref_gives_the_whole_history(self) -> None:
        """A push whose `before` is forty zeros has no base, so the range is None."""
        found = read("push", push_event(before=NEW_REF, after=HEAD))

        assert found is None, f"read of a push with an all-zero before was {found}, expected None"

    @pytest.mark.parametrize(
        ("name", "event"),
        [
            pytest.param("schedule", schedule_event(), id="schedule"),
            pytest.param("workflow_dispatch", other_event(), id="workflow_dispatch"),
            pytest.param("an_event_no_one_reads", other_event(), id="an-unknown-name"),
            pytest.param(None, None, id="a-local-run"),
        ],
    )
    def test_any_other_event_and_a_local_run_give_the_whole_history(
        self, name: str | None, event: Mapping[str, object] | None
    ) -> None:
        """A schedule, a manual dispatch, an event of an unknown name and no event at all give None.

        Args:
            name: The event's name, None for a local run.
            event: Its payload, None for a local run.
        """
        found = read(name, event)

        assert found is None, f"read({name!r}) was {found}, expected None"

    @pytest.mark.parametrize(
        ("name", "event", "key"),
        [
            pytest.param(
                "pull_request",
                {"pull_request": {"head": {"sha": HEAD}, "base": {}}},
                "pull_request.base.sha",
                id="pull_request-base",
            ),
            pytest.param(
                "merge_group",
                {"merge_group": {"head_sha": HEAD}},
                "merge_group.base_sha",
                id="merge_group-base",
            ),
            pytest.param("push", {"after": HEAD}, "before", id="push-before"),
        ],
    )
    def test_an_event_missing_a_key_it_needs_raises_naming_the_dotted_key(
        self, name: str, event: Mapping[str, object], key: str
    ) -> None:
        """Each of the three kinds, lacking one of its two keys, raises `PayloadError` with that key's dotted path.

        Args:
            name: The event's name.
            event: Its payload.
            key: The dotted key the error names.
        """
        with pytest.raises(PayloadError) as raised:
            read(name, event)

        assert raised.value.key == key, f"PayloadError named {raised.value.key!r}, expected {key!r}"

    def test_a_sha_that_is_not_a_string_raises_naming_the_dotted_key(self) -> None:
        """A pull request whose head sha is a number is as unreadable as a missing one."""
        event = {"pull_request": {"head": {"sha": 7}, "base": {"sha": BASE}}}

        with pytest.raises(PayloadError) as raised:
            read("pull_request", event)

        assert raised.value.key == "pull_request.head.sha", f"PayloadError named {raised.value.key!r}"
