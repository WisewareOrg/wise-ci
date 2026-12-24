"""Specifies what every static check reads in a text: whether a file is UTF-8 and which lines are too long.

LANG-7: a line is at most 120 characters, counted as code points without its line terminator; a longer line passes
only when the run of non-whitespace characters that holds its 121st character continues to the end of the line.
Whitespace is a space or a tab. LANG-10: a file that is not UTF-8 is a finding.
"""

from pathlib import Path

import pytest

from wise_ci import _text

SHORT = "short"
SPACED = "ab " * 40
RUN = "u" * 40


class TestLongLines:
    """`long_lines` over a text of a short line, one case's line and a short line, so the number is the case's own."""

    @pytest.mark.parametrize(
        ("line", "long"),
        [
            pytest.param(SPACED, False, id="a-line-of-120-passes"),
            pytest.param(f"{SPACED} ", True, id="a-line-of-121-ending-in-a-space-fails"),
            pytest.param(f"{SPACED}{RUN}", False, id="a-120-character-prefix-before-a-long-run-passes"),
            pytest.param(f"{SPACED}ab {RUN}", True, id="a-121st-character-inside-a-word-that-is-followed-on-fails"),
            pytest.param(f'    "{"h" * 130}",', False, id="a-long-run-then-a-quote-and-comma-passes"),
            pytest.param(f'f("{"h" * 130}", x)', True, id="a-long-run-then-an-argument-fails"),
            pytest.param(f"{'h' * 130} ", True, id="trailing-whitespace-after-a-long-run-fails"),
            pytest.param(f"{'x' * 120} yyyyy", True, id="the-121st-character-a-space-fails"),
            pytest.param(f"{'x' * 119} {RUN}", False, id="a-run-starting-at-column-121-after-a-space-passes"),
            pytest.param(f"{'\t' * 60}{'ab ' * 20}", False, id="a-tab-is-one-character"),
            pytest.param(f"{'x' * 125} {'x' * 10}", False, id="a-no-break-space-is-part-of-the-item"),
            pytest.param("x" * 200, False, id="a-line-that-is-one-run-passes"),
        ],
    )
    def test_a_line_passes_when_it_is_short_or_ends_in_one_run_holding_the_121st_character(
        self, line: str, long: bool
    ) -> None:
        """A line over 120 characters fails unless one whitespace-free run holds its 121st character to the line's end.

        Args:
            line: The line under test, between two short lines.
            long: Whether the line is reported.
        """
        found = _text.long_lines(f"{SHORT}\n{line}\n{SHORT}\n")

        assert found == ([2] if long else []), f"long_lines was {found} for a line of {len(line)} characters"

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param(f"{SHORT}\r\n{'x' * 130} z\r\n{SHORT}\r\n", id="crlf-line-ends"),
            pytest.param(f"{SHORT}\n{'x' * 100}\r{'y' * 30} z\n{SHORT}\n", id="a-lone-cr-is-not-a-line-end"),
        ],
    )
    def test_lines_are_split_on_lf_alone(self, text: str) -> None:
        """Only LF ends a line, so the long line is the second whether the text uses CRLF or holds a lone CR.

        Args:
            text: The text under test, its second line over 120 characters ending in an argument.
        """
        found = _text.long_lines(text)

        assert found == [2], f"long_lines was {found}, expected [2]"


class TestLineCount:
    """`line_count` over a text: SH-3's count of every physical line, split on LF alone."""

    @pytest.mark.parametrize(
        ("text", "count"),
        [
            pytest.param("a\nb\n", 2, id="two-lines-each-ending-in-a-newline"),
            pytest.param("a\nb", 2, id="a-last-line-with-no-newline-counts"),
            pytest.param("", 0, id="an-empty-text-has-no-line"),
            pytest.param("\n", 1, id="a-lone-newline-is-one-blank-line"),
            pytest.param("a\r\nb\r\n", 2, id="crlf-line-ends"),
            pytest.param("a\rb\n", 1, id="a-lone-cr-is-not-a-line-end"),
        ],
    )
    def test_every_physical_line_counts(self, text: str, count: int) -> None:
        """Lines are counted as the line-length rule splits them: at LF, the last line counted without one.

        Args:
            text: The text under test.
            count: The number of lines SH-3 counts in it.
        """
        found = _text.line_count(text)

        assert found == count, f"line_count was {found} for {text!r}, expected {count}"


class TestDecode:
    """`decode` over files on disk."""

    def test_a_file_holding_non_ascii_text_is_read_as_utf_8(self, tmp_path: Path) -> None:
        """A UTF-8 file with non-ASCII characters returns its text.

        Args:
            tmp_path: The case's temporary directory.
        """
        path = tmp_path / "x.py"
        path.write_text("x = 'é—日本'\n", encoding="utf-8")

        text = _text.decode(path)

        assert text == "x = 'é—日本'\n", f"decode returned {text!r}"

    def test_a_file_that_is_not_utf_8_is_none(self, tmp_path: Path) -> None:
        """Bytes that are not UTF-8 give None, not an error.

        Args:
            tmp_path: The case's temporary directory.
        """
        path = tmp_path / "x.py"
        path.write_bytes(b"x = '\xff\xfe'\n")

        text = _text.decode(path)

        assert text is None, f"decode returned {text!r}"


class TestLines:
    """The two lines every static check prints for a file, each defined once."""

    def test_a_long_line_is_named_by_its_path_its_number_and_the_limit(self) -> None:
        """`long_line` gives `<path>:<line>: longer than 120 characters (LANG-7)`."""
        found = _text.long_line("services/api/main.go", 42)

        assert found == "services/api/main.go:42: longer than 120 characters (LANG-7)", f"long_line was {found!r}"

    def test_a_file_that_is_not_utf_8_is_named_by_its_path_and_the_rule(self) -> None:
        """`not_utf8` gives `<path>: not UTF-8 (LANG-10)`."""
        found = _text.not_utf8("services/api/main.go")

        assert found == "services/api/main.go: not UTF-8 (LANG-10)", f"not_utf8 was {found!r}"
