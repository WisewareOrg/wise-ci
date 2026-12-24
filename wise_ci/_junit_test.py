"""Specifies the one JUnit reader: the cases of a report, each outcome and name, and what makes a report unreadable."""

from pathlib import Path
from typing import Literal

import pytest

from wise_ci import _junit

CAPTURES = Path(__file__).parent / "_testing" / "captures" / "_junit"
Case = _junit.Case


class TestRead:
    """`read` over a report written to a temporary file."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Keep the case's temporary directory, where each report is written.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.directory = tmp_path

    def read(self, text: str) -> tuple[Case, ...] | None:
        """Write a report and read it.

        Args:
            text: The report's text.

        Returns:
            What `read` returned.
        """
        path = self.directory / "report.xml"
        path.write_text(text, encoding="utf-8")
        return _junit.read(path)

    def test_a_testsuite_holding_one_passing_case_gives_one_passed_case(self) -> None:
        """A `<testsuite>` with one `<testcase>` gives one passed case."""
        found = self.read('<testsuite><testcase name="t"/></testsuite>')

        assert found == (Case("t", "passed", None),), f"read returned {found!r}"

    def test_a_testsuite_inside_testsuites_is_read_the_same(self) -> None:
        """The same case under a `<testsuites>` root is read the same."""
        found = self.read('<testsuites><testsuite><testcase name="t"/></testsuite></testsuites>')

        assert found == (Case("t", "passed", None),), f"read returned {found!r}"

    def test_a_testsuite_nested_in_a_testsuite_has_its_cases_read(self) -> None:
        """A case of an inner `<testsuite>` is read."""
        found = self.read('<testsuite><testsuite><testcase name="inner"/></testsuite></testsuite>')

        assert found == (Case("inner", "passed", None),), f"read returned {found!r}"

    @pytest.mark.parametrize(
        ("child", "outcome"),
        [
            pytest.param("<failure/>", "failed", id="failure"),
            pytest.param("<error/>", "error", id="error"),
            pytest.param("<skipped/>", "skipped", id="skipped"),
            pytest.param("<failure/><skipped/>", "failed", id="the-first-child-wins"),
        ],
    )
    def test_a_cases_outcome_is_its_first_failure_error_or_skipped_child(
        self, child: str, outcome: Literal["failed", "error", "skipped"]
    ) -> None:
        """A case's outcome is told by its first `<failure>`, `<error>` or `<skipped>` child.

        Args:
            child: The case's children.
            outcome: The outcome read.
        """
        found = self.read(f'<testsuite><testcase name="t">{child}</testcase></testsuite>')

        assert found == (Case("t", outcome, None),), f"read returned {found!r}"

    @pytest.mark.parametrize(
        ("attributes", "name"),
        [
            pytest.param('classname="a" name="b"', "a::b", id="classname-and-name-are-joined"),
            pytest.param('name="b"', "b", id="name-alone"),
        ],
    )
    def test_a_cases_name_joins_its_classname_and_name(self, attributes: str, name: str) -> None:
        """A case's name is `classname::name` when both are written, else the name.

        Args:
            attributes: The case's attributes.
            name: The name read.
        """
        found = self.read(f"<testsuite><testcase {attributes}/></testsuite>")

        assert found == (Case(name, "passed", None),), f"read returned {found!r}"

    @pytest.mark.parametrize(
        ("attributes", "file"),
        [
            pytest.param('name="t" file="src/a_test.cpp"', "src/a_test.cpp", id="a-file-attribute"),
            pytest.param('name="t"', None, id="no-file-attribute"),
        ],
    )
    def test_a_cases_file_is_its_file_attribute_or_none(self, attributes: str, file: str | None) -> None:
        """A case's `file` is the attribute's text, and None when the case writes none.

        Args:
            attributes: The case's attributes.
            file: The `file` read.
        """
        found = self.read(f"<testsuite><testcase {attributes}/></testsuite>")

        assert found == (Case("t", "passed", file),), f"read returned {found!r}"

    def test_a_missing_file_is_none(self) -> None:
        """A path that does not exist gives None."""
        found = _junit.read(self.directory / "absent.xml")

        assert found is None, f"read returned {found!r}"

    def test_text_that_does_not_parse_is_none(self) -> None:
        """A file that is not XML gives None."""
        found = self.read("not xml")

        assert found is None, f"read returned {found!r}"

    def test_a_report_holding_no_case_is_none(self) -> None:
        """A `<testsuites/>` holding no `<testcase>` gives None."""
        found = self.read("<testsuites/>")

        assert found is None, f"read returned {found!r}"


class TestCaptured:
    """`read` over a report each real producer wrote, stored under `wise_ci/_testing/captures/_junit`."""

    @pytest.mark.parametrize(
        ("producer", "expected"),
        [
            pytest.param(
                "pytest.xml",
                (
                    Case("t_test::test_pass", "passed", None),
                    Case("t_test::test_fail", "failed", None),
                    Case("t_test::test_skip", "skipped", None),
                ),
                id="pytest",
            ),
            pytest.param(
                "bats.xml",
                (Case("s.bats::skipme", "skipped", None), Case("s.bats::ok", "passed", None)),
                id="bats",
            ),
            pytest.param(
                "ctest.xml",
                (
                    Case("disc_S.Pass::disc_S.Pass", "passed", None),
                    Case("disc_S.Skip::disc_S.Skip", "skipped", None),
                    Case("whole_bad::whole_bad", "failed", None),
                ),
                id="ctest",
            ),
            pytest.param(
                "googletest.xml",
                (
                    Case("S::Pass", "passed", "/work/proj/ok.cpp"),
                    Case("S::Skip", "skipped", "/work/proj/ok.cpp"),
                    Case("B::Fail", "failed", "/work/proj/bad.cpp"),
                ),
                id="googletest",
            ),
        ],
    )
    def test_each_producers_report_gives_its_cases_as_captured(self, producer: str, expected: tuple[Case, ...]) -> None:
        """A report as the real tool wrote it gives each case's name, outcome and file.

        Args:
            producer: The captured report's file name.
            expected: The cases the report holds.
        """
        found = _junit.read(CAPTURES / producer)

        assert found == expected, f"read returned {found!r}, expected {expected!r}"


class TestProperty:
    """`property` over a report written to a temporary file: the value of one named testsuite property."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Keep the case's temporary directory, where each report is written.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.directory = tmp_path

    def write(self, text: str) -> Path:
        """Write a report.

        Args:
            text: The report's text.

        Returns:
            The report's path.
        """
        path = self.directory / "report.xml"
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_testsuite_property_of_the_name_gives_its_value(self) -> None:
        """A `<property name="wise-ci-ledger" value="ran">` of the testsuite is read as `ran`."""
        path = self.write(
            '<testsuites><testsuite><properties><property name="wise-ci-ledger" value="ran"/></properties>'
            '<testcase name="t"/></testsuite></testsuites>'
        )

        found = _junit.property(path, "wise-ci-ledger")

        assert found == "ran", f"property returned {found!r}"

    def test_a_testsuite_with_other_properties_and_not_the_name_gives_none(self) -> None:
        """Properties of other names leave the one asked for absent."""
        path = self.write(
            '<testsuites><testsuite><properties><property name="other" value="ran"/></properties>'
            '<testcase name="t"/></testsuite></testsuites>'
        )

        found = _junit.property(path, "wise-ci-ledger")

        assert found is None, f"property returned {found!r}"

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param(None, id="a-missing-file"),
            pytest.param("this is not xml", id="text-that-does-not-parse"),
        ],
    )
    def test_a_missing_file_and_text_that_does_not_parse_give_none(self, text: str | None) -> None:
        """A report that is not there, or not XML, holds no property.

        Args:
            text: The report's text, or None for no file.
        """
        path = self.directory / "report.xml" if text is None else self.write(text)

        found = _junit.property(path, "wise-ci-ledger")

        assert found is None, f"property returned {found!r}"
