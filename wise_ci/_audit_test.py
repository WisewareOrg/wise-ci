"""Specifies the record matcher every audit check calls.

It decides which findings a repository's records excuse and which records are themselves at fault.

Findings and records are constructed, so a row states only the facts it is about. The ecosystem is PyPI throughout.
"""

import pytest

from wise_ci import _audit, _config

ECOSYSTEM = _config.Ecosystem.PYPI
LOCK = "uv.lock"
PACKAGE = "requests"
ADVISORY = "PYSEC-2018-28"
ALIASES = frozenset({"CVE-2018-18074", "GHSA-x84v-xcm2-53pg"})
REASON = "The vulnerable redirect is not reached: every request goes to one trusted host."
EMPTY_REASON = "the reason is empty"
MALFORMED_ID = "the id is not a GHSA, PYSEC, GO, CVE or OSV advisory ID"
STALE = "matches no finding; remove the entry"


def finding(
    where: str = LOCK, package: str = PACKAGE, id_: str = ADVISORY, aliases: frozenset[str] = ALIASES
) -> _audit.Finding:
    """Construct a finding.

    Args:
        where: The lock the finding came from.
        package: The affected package.
        id_: The advisory's ID.
        aliases: The advisory's other IDs.

    Returns:
        The finding.
    """
    return _audit.Finding(where, package, id_, aliases)


def record(id_: str = ADVISORY, package: str = PACKAGE, reason: str = REASON) -> _config.Record:
    """Construct a record of the PyPI ecosystem.

    Args:
        id_: The advisory ID the record names.
        package: The package the record names.
        reason: Why the advisory cannot be exploited.

    Returns:
        The record.
    """
    return _config.Record(ECOSYSTEM, id_, package, reason)


class TestMatch:
    """`match`: findings against records, for one ecosystem; each row asserts the whole answer."""

    def test_a_record_naming_the_package_and_the_id_records_the_finding(self) -> None:
        """The finding is recorded with its record, and nothing is unrecorded or at fault."""
        found, entry = finding(), record()

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=True)

        assert matched == _audit.Matched(unrecorded=(), recorded=((found, entry),), bad=()), f"matched was {matched!r}"

    def test_a_record_naming_an_alias_records_the_finding(self) -> None:
        """An alias of the advisory is as good as its ID."""
        found, entry = finding(), record(id_="CVE-2018-18074")

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=True)

        assert matched == _audit.Matched(unrecorded=(), recorded=((found, entry),), bad=()), f"matched was {matched!r}"

    @pytest.mark.parametrize(
        "package", [pytest.param("urllib3", id="another-package"), pytest.param("Requests", id="another-case")]
    )
    def test_a_record_naming_another_package_leaves_the_finding_unrecorded_and_is_at_fault(self, package: str) -> None:
        """The advisory's ID alone does not excuse it in another package, and a package name is matched exactly.

        Args:
            package: The package the record names.
        """
        found, entry = finding(), record(package=package)

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=True)

        assert matched == _audit.Matched(unrecorded=(found,), recorded=(), bad=((entry, STALE),)), (
            f"matched was {matched!r}"
        )

    def test_an_empty_reason_is_at_fault_and_records_nothing(self) -> None:
        """A record that gives no reason is in `bad` with that cause, and its finding stays unrecorded."""
        found, entry = finding(), record(reason="")

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=True)

        assert matched == _audit.Matched(unrecorded=(found,), recorded=(), bad=((entry, EMPTY_REASON),)), (
            f"matched was {matched!r}"
        )

    @pytest.mark.parametrize(
        "advisory",
        [
            pytest.param("GHSA-x84v-xcm2-53pg", id="ghsa"),
            pytest.param("PYSEC-2018-28", id="pysec"),
            pytest.param("GO-2022-1059", id="go"),
            pytest.param("CVE-2018-18074", id="cve"),
            pytest.param("OSV-2020-584", id="osv"),
        ],
    )
    def test_each_well_formed_advisory_id_matches(self, advisory: str) -> None:
        """A record naming a well-formed ID of each family is recorded, not at fault.

        Args:
            advisory: The ID, both the finding's and the record's.
        """
        found, entry = finding(id_=advisory, aliases=frozenset()), record(id_=advisory)

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=True)

        assert matched == _audit.Matched(unrecorded=(), recorded=((found, entry),), bad=()), f"matched was {matched!r}"

    @pytest.mark.parametrize(
        "malformed",
        [
            pytest.param("GHSA-x84v-xcm2", id="a-ghsa-of-two-groups"),
            pytest.param("CVE-2020-1234x", id="a-cve-with-a-trailing-letter"),
            pytest.param("ghsa-x84v-xcm2-53pg", id="a-lower-case-ghsa-prefix"),
        ],
    )
    def test_a_malformed_advisory_id_is_at_fault_and_records_nothing(self, malformed: str) -> None:
        """An ID that is none of the five forms in full is in `bad` with that cause, beside a finding carrying it.

        Args:
            malformed: The ID, both the finding's and the record's.
        """
        found, entry = finding(id_=malformed, aliases=frozenset()), record(id_=malformed)

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=True)

        assert matched == _audit.Matched(unrecorded=(found,), recorded=(), bad=((entry, MALFORMED_ID),)), (
            f"matched was {matched!r}"
        )

    def test_a_record_of_another_ecosystem_neither_records_a_finding_nor_is_at_fault(self) -> None:
        """A `Go` record beside a `PyPI` finding of the same package and ID, matched for `PyPI`, is ignored."""
        found = finding()
        entry = _config.Record(_config.Ecosystem.GO, ADVISORY, PACKAGE, REASON)

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=True)

        assert matched == _audit.Matched(unrecorded=(found,), recorded=(), bad=()), f"matched was {matched!r}"

    def test_a_record_matching_no_finding_is_at_fault(self) -> None:
        """A record whose advisory no finding carries is stale, so it is in `bad` with that cause."""
        found, entry = finding(), record(id_="GHSA-xvch-5gv4-984h")

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=True)

        assert matched == _audit.Matched(unrecorded=(found,), recorded=(), bad=((entry, STALE),)), (
            f"matched was {matched!r}"
        )

    def test_an_unrecorded_finding_and_an_unrelated_record_are_both_reported(self) -> None:
        """A record naming something else neither excuses the finding nor escapes being stale."""
        found, entry = finding(), record(id_="GHSA-xvch-5gv4-984h", package="minimist")

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=True)

        assert matched == _audit.Matched(unrecorded=(found,), recorded=(), bad=((entry, STALE),)), (
            f"matched was {matched!r}"
        )

    def test_with_no_findings_every_record_of_the_ecosystem_is_at_fault(self) -> None:
        """No finding anywhere leaves every record stale."""
        entries = [record(), record(id_="GHSA-xvch-5gv4-984h", package="minimist")]

        matched = _audit.match(entries, [], ECOSYSTEM, complete=True)

        assert (matched.unrecorded, matched.recorded) == ((), ()), f"matched was {matched!r}"
        assert set(matched.bad) == {(entry, STALE) for entry in entries}, f"bad was {matched.bad!r}"
        assert len(matched.bad) == len(entries), f"bad was {matched.bad!r}"

    def test_one_record_excuses_the_same_finding_in_two_locks_and_is_not_stale(self) -> None:
        """A record names no location, so it matches the advisory wherever it occurs."""
        first, second = finding(where="a/uv.lock"), finding(where="b/uv.lock")
        entry = record()

        matched = _audit.match([entry], [first, second], ECOSYSTEM, complete=True)

        assert set(matched.recorded) == {(first, entry), (second, entry)}, f"recorded was {matched.recorded!r}"
        assert len(matched.recorded) == 2, f"recorded was {matched.recorded!r}"
        assert (matched.unrecorded, matched.bad) == ((), ()), f"matched was {matched!r}"

    @pytest.mark.parametrize("recorded", [pytest.param(False, id="unrecorded"), pytest.param(True, id="recorded")])
    def test_one_finding_repeated_in_one_lock_is_one_entry(self, recorded: bool) -> None:
        """A tool that reports one advisory twice for one lock gives one entry, recorded or not.

        Args:
            recorded: Whether a record excuses the finding.
        """
        found, entry = finding(), record()

        matched = _audit.match([entry] if recorded else [], [found, found], ECOSYSTEM, complete=True)

        expected = _audit.Matched(
            unrecorded=() if recorded else (found,), recorded=((found, entry),) if recorded else (), bad=()
        )
        assert matched == expected, f"matched was {matched!r}"

    def test_the_same_advisory_unrecorded_in_two_locks_is_two_entries(self) -> None:
        """The same advisory in two locks is reported once for each."""
        first, second = finding(where="a/uv.lock"), finding(where="b/uv.lock")

        matched = _audit.match([], [first, second], ECOSYSTEM, complete=True)

        assert set(matched.unrecorded) == {first, second}, f"unrecorded was {matched.unrecorded!r}"
        assert len(matched.unrecorded) == 2, f"unrecorded was {matched.unrecorded!r}"
        assert (matched.recorded, matched.bad) == ((), ()), f"matched was {matched!r}"

    def test_an_incomplete_audit_judges_no_record_stale_and_still_partitions_the_findings_it_read(self) -> None:
        """With a lock not audited, a record matching no finding read is in neither list: its finding may be unread."""
        found, entry = finding(), record(id_="GHSA-xvch-5gv4-984h", package="minimist")

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=False)

        assert matched == _audit.Matched(unrecorded=(found,), recorded=(), bad=()), f"matched was {matched!r}"

    def test_an_incomplete_audit_still_judges_a_records_form(self) -> None:
        """With a lock not audited, a record with an empty reason is still in `bad` with its cause."""
        found, entry = finding(), record(reason="")

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=False)

        assert matched == _audit.Matched(unrecorded=(found,), recorded=(), bad=((entry, EMPTY_REASON),)), (
            f"matched was {matched!r}"
        )

    def test_a_record_with_an_empty_reason_and_a_malformed_id_gives_two_entries_the_reasons_first(self) -> None:
        """Each fault of one record is its own `bad` entry, the empty reason's before the malformed id's."""
        found, entry = finding(id_="GHSA-x84v-xcm2", aliases=frozenset()), record(id_="GHSA-x84v-xcm2", reason="")

        matched = _audit.match([entry], [found], ECOSYSTEM, complete=True)

        assert matched == _audit.Matched(
            unrecorded=(found,), recorded=(), bad=((entry, EMPTY_REASON), (entry, MALFORMED_ID))
        ), f"matched was {matched!r}"


class TestLines:
    """`lines`: the one printing form."""

    def test_the_three_forms_print_whole_in_the_order_recorded_unrecorded_bad(self) -> None:
        """Each recorded finding, then each unrecorded one, then each record at fault, in the design's words."""
        recorded_finding = finding(where="a/uv.lock", package="requests", id_="PYSEC-2018-28")
        unrecorded_finding = finding(where="b/uv.lock", package="urllib3", id_="PYSEC-2019-132", aliases=frozenset())
        stale = record(id_="GHSA-xvch-5gv4-984h", package="minimist")

        printed = _audit.lines(
            _audit.match([record(), stale], [recorded_finding, unrecorded_finding], ECOSYSTEM, complete=True)
        )

        assert printed == [
            f"a/uv.lock: requests PYSEC-2018-28: recorded, skipped: {REASON}",
            "b/uv.lock: urllib3 PYSEC-2019-132: not recorded",
            f"wise-ci.toml: PyPI minimist GHSA-xvch-5gv4-984h: {STALE}",
        ], f"printed {printed!r}"
