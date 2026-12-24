"""Specifies clang-tidy's inline record: the forms that fail, the records read and the globs a record may name."""

import pytest

from wise_ci import _records
from wise_ci.cpp import nolint

PATH = "src/a.cpp"
Record = _records.Record
Stale = _records.Stale
NEEDS_A_CHECK_AND_A_REASON = "int a;\nint b; // {form}\n"


class TestFailures:
    """`failures(text)`: the lines whose NOLINT is not the record form `// NOLINT(<check>) -- <reason>`."""

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param(
                "int a;\nint b = 0; // NOLINT(modernize-use-nullptr) -- the macro is a C header's\n", id="nolint"
            ),
            pytest.param(
                "int a;\n// NOLINTNEXTLINE(modernize-use-nullptr) -- the macro is a C header's\nint b = NULL;\n",
                id="nolintnextline",
            ),
        ],
    )
    def test_a_record_naming_its_check_with_a_reason_gives_none(self, text: str) -> None:
        """Both forms, each naming a check and a reason, are records and fail nothing.

        Args:
            text: The source's text.
        """
        found = nolint.failures(text)

        assert found == (), f"failures returned {found!r}"

    @pytest.mark.parametrize(
        "form",
        [
            pytest.param("NOLINT", id="a-bare-nolint"),
            pytest.param("NOLINT(*)", id="a-nolint-naming-every-check"),
            pytest.param("NOLINT(modernize-use-nullptr)", id="a-nolint-with-no-reason"),
            pytest.param("NOLINTNEXTLINE", id="a-bare-nolintnextline"),
            pytest.param("NOLINTBEGIN(modernize-use-nullptr) -- why", id="a-nolintbegin"),
            pytest.param("NOLINTEND(modernize-use-nullptr)", id="a-nolintend"),
        ],
    )
    def test_a_form_that_is_no_record_gives_its_line(self, form: str) -> None:
        """A NOLINT naming no check or `*`, one with no reason, and a region each give the line holding them.

        Args:
            form: The comment's text after `//`.
        """
        found = nolint.failures(NEEDS_A_CHECK_AND_A_REASON.format(form=form))

        assert found == (2,), f"failures returned {found!r}"


class TestRecords:
    """`records(path, text)`: each NOLINT or NOLINTNEXTLINE naming at least one check, read whole."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                "int a;\nint b; // NOLINT(a-one, b-two) -- r\n",
                (Record(PATH, 2, (2,), ("a-one", "b-two")),),
                id="nolint-covers-its-own-line-and-keeps-the-order-of-its-checks",
            ),
            pytest.param(
                "// NOLINTNEXTLINE(a-one) -- r\nint b;\n",
                (Record(PATH, 1, (2,), ("a-one",)),),
                id="nolintnextline-covers-the-next-line",
            ),
            pytest.param("int b; // NOLINT -- r\n", (), id="a-bare-nolint-names-no-check"),
            pytest.param(
                "// NOLINTBEGIN(a-one) -- r\nint b;\n// NOLINTEND(a-one)\n", (), id="a-region-is-not-a-record"
            ),
            pytest.param(
                "int b; // NOLINT(a-one)\n",
                (Record(PATH, 1, (1,), ("a-one",)),),
                id="a-nolint-with-no-reason-is-still-a-record",
            ),
        ],
    )
    def test_each_record_is_read_whole(self, text: str, expected: tuple[_records.Record, ...]) -> None:
        """A record gives its own line, the lines it covers and the checks it names as written, in order.

        Args:
            text: The source's text.
            expected: The records.
        """
        found = nolint.records(PATH, text)

        assert found == expected, f"records returned {found!r}"


class TestStale:
    """`stale(records, findings)`: `_records.stale` over each record's globs as well as its exact checks."""

    @pytest.mark.parametrize(
        ("findings", "expected"),
        [
            pytest.param([(PATH, 4, "bugprone-narrowing-conversions")], (), id="a-glob-over-a-finding-it-matches"),
            pytest.param([], (Stale(Record(PATH, 4, (4,), ("bugprone-*",)), "bugprone-*"),), id="a-glob-over-none"),
        ],
    )
    def test_a_glob_that_suppresses_a_finding_of_its_family_is_live(
        self, findings: list[tuple[str, int, str]], expected: tuple[_records.Stale, ...]
    ) -> None:
        """`NOLINT(bugprone-*)` is stale with no finding on its line and live with one of the family.

        Args:
            findings: The rerun's findings.
            expected: The stale entries.
        """
        found = nolint.stale([Record(PATH, 4, (4,), ("bugprone-*",))], findings)

        assert found == expected, f"stale returned {found!r}"

    def test_a_glob_does_not_turn_an_exact_record_on_the_same_line_stale(self) -> None:
        """A glob and an exact check both cover line 4; the finding on it is the exact check's and the glob's."""
        records = [Record(PATH, 4, (4,), ("bugprone-*",)), Record(PATH, 3, (4,), ("bugprone-use-after-move",))]

        found = nolint.stale(records, [(PATH, 4, "bugprone-use-after-move")])

        assert found == (), f"stale returned {found!r}"

    def test_two_globs_of_one_record_that_match_one_finding_are_both_live(self) -> None:
        """`NOLINT(bugprone-*, bugprone-use-*)` over one matching finding leaves neither glob stale."""
        record = Record(PATH, 4, (4,), ("bugprone-*", "bugprone-use-*"))

        found = nolint.stale([record], [(PATH, 4, "bugprone-use-after-move")])

        assert found == (), f"stale returned {found!r}"
