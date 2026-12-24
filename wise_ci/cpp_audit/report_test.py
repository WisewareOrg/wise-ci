"""Specifies the adapter that reads osv-scanner's JSON report into findings.

The reports are captured from the real osv-scanner 2.8.1 over the advisory snapshot's advisories, at
`_testing/captures/cpp_audit/`, with the seed's directory written `/seed` and each vulnerability trimmed to the fields a
row names.
"""

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from wise_ci._audit import Finding
from wise_ci.cpp_audit import report

CAPTURES = Path(__file__).resolve().parents[1] / "_testing" / "captures" / "cpp_audit"
ROOT = Path("/seed")
DIRECTORY = "lib/zlib"
ALIASES = {
    "CVE-2018-25032": frozenset({"GHSA-jc36-42cf-vqwj", "PSF-2022-3"}),
    "CVE-2022-37434": frozenset(),
    "CVE-2023-45853": frozenset({"GHSA-mq29-j5xf-cjwr", "PYSEC-2026-501"}),
    "CVE-2026-22184": frozenset(),
    "CVE-2026-3381": frozenset(),
    "CVE-2026-85091": frozenset({"RUSTSEC-2026-0544"}),
}


def captured(name: str) -> dict[str, Any]:
    """Read one captured report.

    Args:
        name: The capture's file name.

    Returns:
        The report's document.
    """
    document: dict[str, Any] = json.loads((CAPTURES / name).read_text(encoding="utf-8"))
    return document


def with_second_result() -> bytes:
    """Make the one-finding report with a second result of the same vulnerabilities at a path with no `.git`.

    Returns:
        The report's bytes.
    """
    document = captured("git-finding.json")
    second = copy.deepcopy(document["results"][0])
    second["source"]["path"] = f"{ROOT}/third_party/zlib"
    document["results"].append(second)
    return json.dumps(document).encode()


def with_ecosystem(name: str) -> bytes:
    """Make the one-finding report with its package's ecosystem changed.

    Args:
        name: The ecosystem to name.

    Returns:
        The report's bytes.
    """
    document = captured("git-finding.json")
    document["results"][0]["packages"][0]["package"]["ecosystem"] = name
    return json.dumps(document).encode()


def without_source_path() -> bytes:
    """Make the one-finding report with the result's `source.path` removed.

    Returns:
        The report's bytes.
    """
    document = captured("git-finding.json")
    del document["results"][0]["source"]["path"]
    return json.dumps(document).encode()


def without_packages() -> bytes:
    """Make the one-finding report with the result's `packages` removed.

    Returns:
        The report's bytes.
    """
    document = captured("git-finding.json")
    del document["results"][0]["packages"]
    return json.dumps(document).encode()


def expected(directory: str) -> tuple[Finding, ...]:
    """Name the findings the captured vulnerabilities give at a directory.

    Args:
        directory: The directory, which is both `where` and `package`.

    Returns:
        One finding for each vulnerability of the capture, in its order.
    """
    return tuple(Finding(directory, directory, vulnerability, aliases) for vulnerability, aliases in ALIASES.items())


class TestFindings:
    """`findings`: the `GIT` results' vulnerabilities as findings, or None for a report that cannot be read."""

    def test_a_git_results_vulnerabilities_are_one_finding_each_at_its_directory_without_the_dot_git(self) -> None:
        """Six vulnerabilities give six findings whose `where` and `package` are `lib/zlib`, and a missing `aliases` is none."""
        found = report.findings((CAPTURES / "git-finding.json").read_bytes(), ROOT)

        assert found == expected(DIRECTORY), f"findings were {found!r}"

    def test_two_results_with_different_source_paths_give_each_its_own_where(self) -> None:
        """A second result whose path has no `.git` is named by its directory."""
        found = report.findings(with_second_result(), ROOT)

        assert found == (*expected(DIRECTORY), *expected("third_party/zlib")), f"findings were {found!r}"

    def test_a_result_of_another_ecosystem_gives_none(self) -> None:
        """The result names `PyPI`, so it is not this check's."""
        found = report.findings(with_ecosystem("PyPI"), ROOT)

        assert found == (), f"findings were {found!r}"

    def test_a_report_of_no_results_is_no_finding(self) -> None:
        """A clean scan is an empty tuple, not None."""
        found = report.findings((CAPTURES / "no-finding.json").read_bytes(), ROOT)

        assert found == (), f"findings were {found!r}"

    def test_text_that_does_not_parse_is_none(self) -> None:
        """Bytes that are not JSON are a report that cannot be read."""
        found = report.findings(b"osv-scanner: not json", ROOT)

        assert found is None, f"findings were {found!r}"

    @pytest.mark.parametrize(
        "document",
        [
            pytest.param(without_source_path(), id="a-result-with-no-source-path"),
            pytest.param(without_packages(), id="a-result-with-no-packages"),
        ],
    )
    def test_a_result_lacking_its_source_path_or_packages_is_none(self, document: bytes) -> None:
        """A report that parses but whose result has no `source.path` or no `packages` is unread.

        Args:
            document: The report.
        """
        found = report.findings(document, ROOT)

        assert found is None, f"findings were {found!r}"
