"""Specifies the adapter that reads `npm audit --json` into findings.

The reports are captured from the real npm 11.21.3 against the live registry, at `_testing/captures/typescript_audit/`.
"""

from pathlib import Path

from wise_ci._audit import Finding
from wise_ci.typescript_audit import report

CAPTURES = Path(__file__).resolve().parents[1] / "_testing" / "captures" / "typescript_audit"
LOCK = "services/web/package-lock.json"


def captured(name: str) -> bytes:
    """Read one captured report.

    Args:
        name: The capture's file name.

    Returns:
        The report's bytes.
    """
    return (CAPTURES / name).read_bytes()


class TestFindings:
    """`findings`: the report's advisories as findings, or None for a report that cannot be read."""

    def test_an_advisory_object_in_via_is_a_finding_of_its_package_with_the_ghsa_of_its_url(self) -> None:
        """One vulnerable package gives one finding: the lock, the `name` of the `via` object and the GHSA ending its `url`."""
        found = report.findings(captured("one-vulnerability.json"), LOCK)

        expected = (Finding(LOCK, "minimist", "GHSA-xvch-5gv4-984h", frozenset()),)
        assert found == expected, f"findings were {found!r}"

    def test_a_name_string_in_via_is_no_finding(self) -> None:
        """A package vulnerable only through a dependency names that dependency by a string, which gives none."""
        found = report.findings(captured("transitive.json"), LOCK)

        expected = (
            Finding(LOCK, "minimist", "GHSA-vh95-rmgr-6w4m", frozenset()),
            Finding(LOCK, "minimist", "GHSA-xvch-5gv4-984h", frozenset()),
        )
        assert found == expected, f"findings were {found!r}"

    def test_a_report_with_no_vulnerabilities_key_is_none(self) -> None:
        """The body npm prints when the registry cannot be reached holds a message and no `vulnerabilities`."""
        found = report.findings(captured("unreachable.json"), LOCK)

        assert found is None, f"findings were {found!r}"

    def test_text_that_does_not_parse_is_none(self) -> None:
        """Bytes that are not JSON are a report that cannot be read."""
        found = report.findings(b"npm: not json", LOCK)

        assert found is None, f"findings were {found!r}"

    def test_an_empty_vulnerabilities_object_is_no_finding(self) -> None:
        """The report of a lock with no advisory is an empty tuple, not None."""
        found = report.findings(captured("no-dependency.json"), LOCK)

        assert found == (), f"findings were {found!r}"
