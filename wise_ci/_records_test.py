"""Specifies LANG-11's inline-record forms: which records of a form in a file's text carry no reason.

A record carries a reason when ` -- ` follows its codes and a non-blank character follows that. `NOQA` and `TY_IGNORE`
read comment tokens only, so a record inside a string literal is none, and a text that does not tokenize holds none.
"""

import pytest

from wise_ci._records import Form, Record, Stale, stale, unexplained
from wise_ci._testing.gitleaks import MARKER

# form -> a file's text holding three records, and the lines of the two without a reason: a reason, bare, and with
# ` -- ` and nothing after. The YAML and TOML-like texts hold an apostrophe that Python's tokenizer rejects, since
# their forms are read from files that are not Python. The `.gitleaksignore` text holds three fingerprints: one under
# a `#` line holding a reason in plain words (no ` -- ` is needed), one with no `#` line directly above it, and one
# under a bare `#`.
THREE_RECORDS = {
    Form.NOQA: (
        "A = 1  # noqa: S101 -- a reason\nB = 1  # noqa: S101\nC = 1  # noqa: S101 -- \n",
        (2, 3),
    ),
    Form.TY_IGNORE: (
        "A = 1  # ty: ignore[invalid-assignment] -- a reason\n"
        "B = 1  # ty: ignore[invalid-assignment]\n"
        "C = 1  # ty: ignore[invalid-assignment] -- \n",
        (2, 3),
    ),
    Form.ZIZMOR: (
        "a: it's  # zizmor: ignore[unpinned-uses] -- a reason\n"
        "b: it's  # zizmor: ignore[unpinned-uses]\n"
        "c: it's  # zizmor: ignore[unpinned-uses] -- \n",
        (2, 3),
    ),
    Form.GITLEAKS_ALLOW: (
        f"a = it's  # {MARKER} -- a reason\nb = it's  # {MARKER}\nc = it's  # {MARKER} -- \n",
        (2, 3),
    ),
    Form.GITLEAKSIGNORE: (
        "# the documented example key\n"
        "src/a.txt:aws-access-token:1\n"
        "src/b.txt:aws-access-token:2\n"
        "#\n"
        "src/c.txt:aws-access-token:3\n",
        (3, 5),
    ),
}


class TestUnexplained:
    """`unexplained` over the text of one file."""

    @pytest.mark.parametrize("form", THREE_RECORDS, ids=lambda form: form.name)
    def test_a_record_with_no_reason_is_reported_by_its_line(self, form: Form) -> None:
        """Of three records, the one with a reason passes; the other two are reported by their lines.

        Args:
            form: The record form the file's text holds.
        """
        text, expected = THREE_RECORDS[form]

        found = unexplained(text, form)

        assert found == expected, f"unexplained({form.name}) was {found}, expected the lines {expected}"

    @pytest.mark.parametrize(
        ("form", "text"),
        [
            pytest.param(Form.NOQA, 'A = "# noqa: S101"\n', id="NOQA"),
            pytest.param(Form.TY_IGNORE, 'A = "# ty: ignore[invalid-assignment]"\n', id="TY_IGNORE"),
        ],
    )
    def test_a_marker_inside_a_string_literal_is_no_record(self, form: Form, text: str) -> None:
        """A string holding a record's marker is no record, so it is not reported.

        Args:
            form: The record form.
            text: The file's text.
        """
        found = unexplained(text, form)

        assert found == (), f"unexplained({form.name}) was {found} for a marker in a string"

    def test_a_text_that_does_not_tokenize_holds_no_record(self) -> None:
        """A bare record before an unterminated bracket is not reported: ruff's syntax finding fails that file."""
        found = unexplained("A = 1  # noqa: S101\nB = (\n", Form.NOQA)

        assert found == (), f"unexplained was {found} for a text that does not tokenize"


RECORD = Record("a.cpp", 3, (3,), ("A", "B"))


class TestStale:
    """`stale`: per record and code, the records that suppress no finding."""

    @pytest.mark.parametrize(
        ("record", "findings", "expected"),
        [
            pytest.param(RECORD, {("a.cpp", 3, "A")}, (Stale(RECORD, "B"),), id="one-code-of-two-has-a-finding"),
            pytest.param(RECORD, set(), (Stale(RECORD, "A"), Stale(RECORD, "B")), id="no-finding-gives-both-in-order"),
            pytest.param(
                RECORD,
                {("a.cpp", 4, "A"), ("b.cpp", 3, "B")},
                (Stale(RECORD, "A"), Stale(RECORD, "B")),
                id="another-line-and-another-path",
            ),
            pytest.param(Record("a.cpp", 3, (4,), ("A",)), {("a.cpp", 4, "A")}, (), id="covers-the-next-line"),
            pytest.param(Record("a.cpp", 3, (3, 4, 5), ("A",)), {("a.cpp", 5, "A")}, (), id="covers-three-lines"),
            pytest.param(
                Record("a.cpp", 3, (3,), ()), {("a.cpp", 3, "Z")}, (), id="no-code-matches-a-finding-of-any-code"
            ),
            pytest.param(
                Record("a.cpp", 3, (3,), ()),
                set(),
                (Stale(Record("a.cpp", 3, (3,), ()), ""),),
                id="no-code-and-no-finding",
            ),
            pytest.param(
                Record("a.cpp", 3, (3,), ("A", "A")),
                set(),
                (Stale(Record("a.cpp", 3, (3,), ("A", "A")), "A"),),
                id="a-code-named-twice-gives-one-entry",
            ),
        ],
    )
    def test_a_record_is_stale_per_code_that_no_finding_on_its_lines_matches(
        self, record: Record, findings: set[tuple[str, int, str]], expected: tuple[Stale, ...]
    ) -> None:
        """Each code with no finding of that exact code, at the record's path, on one of its covered lines is stale.

        Args:
            record: The one record.
            findings: The findings as `(path, line, code)`.
            expected: What `stale` returns.
        """
        found = stale([record], findings)

        assert found == expected, f"stale was {found}, expected {expected}"

    def test_records_given_out_of_order_come_back_by_path_line_then_code(self) -> None:
        """Two files' records, given late-first, are returned in path, line, then the code's place in `codes`."""
        late = Record("b.cpp", 1, (1,), ("A",))
        second = Record("a.cpp", 9, (9,), ("A",))
        first = Record("a.cpp", 2, (2,), ("B", "A"))

        found = stale([late, second, first], set())

        assert found == (Stale(first, "B"), Stale(first, "A"), Stale(second, "A"), Stale(late, "A")), (
            f"stale was {found}"
        )
