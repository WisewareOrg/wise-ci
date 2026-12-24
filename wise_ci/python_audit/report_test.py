"""Specifies the adapter that reads pip-audit's JSON report into findings.

The reports are captured from the real pip-audit 2.10.1 over the advisory snapshot, at
`_testing/captures/python_audit/`, and trimmed to what a row needs.
"""

import json
from pathlib import Path

import pytest
from wise_ci._audit import Finding

from wise_ci.python_audit import report

CAPTURES = Path(__file__).resolve().parents[1] / "_testing" / "captures" / "python_audit"
LOCK = "services/api/uv.lock"


def captured(name: str) -> bytes:
    """Read one captured report.

    Args:
        name: The capture's file name.

    Returns:
        The report's bytes.
    """
    return (CAPTURES / name).read_bytes()


def without_aliases() -> bytes:
    """Make the one-vulnerability report with the vulnerability's `aliases` key removed.

    Returns:
        The report's bytes.
    """
    document = json.loads(captured("one-vulnerability.json"))
    for dependency in document["dependencies"]:
        for vulnerability in dependency["vulns"]:
            del vulnerability["aliases"]
    return json.dumps(document).encode()


class TestFindings:
    """`findings`: the report's vulnerabilities as findings, or None for a report that cannot be read."""

    def test_one_vulnerability_is_one_finding_of_its_lock_package_id_and_aliases(self) -> None:
        """A dependency with one vulnerability gives one finding, and a clean dependency beside it gives none."""
        found = report.findings(captured("one-vulnerability.json"), LOCK)

        expected = (Finding(LOCK, "requests", "PYSEC-2018-28", frozenset({"CVE-2018-18074", "GHSA-x84v-xcm2-53pg"})),)
        assert found == expected, f"findings were {found!r}"

    def test_a_report_of_no_dependency_is_no_finding(self) -> None:
        """The report of a lock holding no package is an empty tuple, not None."""
        found = report.findings(captured("no-dependency.json"), LOCK)

        assert found == (), f"findings were {found!r}"

    def test_text_that_does_not_parse_is_none(self) -> None:
        """Bytes that are not JSON are a report that cannot be read."""
        found = report.findings(b"pip-audit: not json", LOCK)

        assert found is None, f"findings were {found!r}"

    @pytest.mark.parametrize(
        "document",
        [
            pytest.param(b'{"fixes": []}', id="no-dependencies"),
            pytest.param(captured("skipped-dependency.json"), id="an-entry-with-no-vulns"),
            pytest.param(without_aliases(), id="a-vulnerability-with-no-aliases"),
        ],
    )
    def test_a_report_that_parses_but_lacks_its_structure_is_none(self, document: bytes) -> None:
        """A report without `dependencies`, an entry without `vulns` or a vulnerability without `aliases` is unread.

        Args:
            document: The report.
        """
        found = report.findings(document, LOCK)

        assert found is None, f"findings were {found!r}"
