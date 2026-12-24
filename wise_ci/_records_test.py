"""Specifies LANG-11's inline-record forms: which records of a form in a file's text carry no reason.

A record carries a reason when ` -- ` follows its codes and a non-blank character follows that. `NOQA` and `TY_IGNORE`
read comment tokens only, so a record inside a string literal is none, and a text that does not tokenize holds none.
"""

import pytest

from wise_ci._records import Form, unexplained

# form -> a file's text holding three records on lines 1 to 3: with a reason, bare, and with ` -- ` and nothing after.
THREE_RECORDS = {
    Form.NOQA: "A = 1  # noqa: S101 -- a reason\nB = 1  # noqa: S101\nC = 1  # noqa: S101 -- \n",
    Form.TY_IGNORE: (
        "A = 1  # ty: ignore[invalid-assignment] -- a reason\n"
        "B = 1  # ty: ignore[invalid-assignment]\n"
        "C = 1  # ty: ignore[invalid-assignment] -- \n"
    ),
}


class TestUnexplained:
    """`unexplained` over the text of one file."""

    @pytest.mark.parametrize("form", THREE_RECORDS, ids=lambda form: form.name)
    def test_a_record_with_no_reason_is_reported_by_its_line(self, form: Form) -> None:
        """Of three records, the one with a reason passes; the bare one and the one with nothing after ` -- ` fail.

        Args:
            form: The record form the file's text holds.
        """
        found = unexplained(THREE_RECORDS[form], form)

        assert found == (2, 3), f"unexplained({form.name}) was {found}, expected the bare line 2 and the empty line 3"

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
