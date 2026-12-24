"""Specifies the adapter that reads `gcovr --json` into per-file reach, over a report captured from gcovr 8.9.

The report is captured over `src/a.cpp` and `include/inline.hpp`, built with GCC 16.2.0 under `--coverage -O0
-fkeep-inline-functions` and run once, with `gcovr --root . --config /dev/null --no-markers --exclude-throw-branches
--exclude-unreachable-branches`. In `src/a.cpp`, line 7's `if` is taken once and its other branch never. The header's
`same` and `pick` templates are each instantiated for `int` and `double`; `int` is called and `double` never, so gcovr
lists two entries for each of their lines, and `twice` is called while `never` is not.
"""

from pathlib import Path

import pytest

from wise_ci._coverage import FileReach
from wise_ci.cpp_coverage import report

CAPTURE = Path(__file__).resolve().parents[1] / "_testing" / "captures" / "cpp_coverage" / "gcovr.json"
SOURCE = "src/a.cpp"
HEADER = "include/inline.hpp"


class TestRead:
    """`read(path)`: each file's lines and branches, a line holding the minimum over gcovr's entries for it."""

    def read(self) -> dict[str, FileReach]:
        """Read the captured report.

        Returns:
            What `read` returned, which the test has checked is not `None`.
        """
        found = report.read(CAPTURE)
        assert found is not None, "the captured report was not read"
        return found

    def test_each_file_is_keyed_by_its_path_relative_to_the_root(self) -> None:
        """The two files appear under gcovr's `file` as written."""
        found = self.read()

        assert set(found) == {SOURCE, HEADER}, f"files were {sorted(found)!r}"

    def test_a_sources_lines_hold_their_counts(self) -> None:
        """`branchy`'s untaken `return 0` (line 10) reads 0 and the lines the program runs read 1."""
        found = self.read()

        assert found[SOURCE].lines == {6: 1, 7: 1, 8: 1, 10: 0, 12: 1, 13: 1}, f"lines were {found[SOURCE].lines!r}"

    def test_a_branch_is_labelled_by_its_line_and_its_place_in_the_lines_branches(self) -> None:
        """Line 7's taken branch is `7:0` at 1 and its untaken one `7:1` at 0."""
        found = self.read()

        assert found[SOURCE].branches == {"7:0": 1, "7:1": 0}, f"branches were {found[SOURCE].branches!r}"

    def test_a_headers_inline_code_appears_with_the_lines_that_ran_and_those_that_did_not(self) -> None:
        """`twice` (lines 2 and 3) reads 1 and `never` (lines 5 and 6) reads 0."""
        found = self.read()

        lines = found[HEADER].lines
        assert (lines[2], lines[3], lines[5], lines[6]) == (1, 1, 0, 0), f"lines were {lines!r}"

    def test_two_entries_for_one_line_give_that_line_the_lowest_count(self) -> None:
        """`same<int>` ran and `same<double>` did not, so line 9 reads 0 and not the reached copy's 1."""
        found = self.read()

        assert found[HEADER].lines[9] == 0, f"lines were {found[HEADER].lines!r}"

    def test_two_entries_for_one_line_give_a_branch_label_the_lowest_count(self) -> None:
        """`pick<int>` took its first branch and `pick<double>` never ran, so `12:0` reads 0 under one label."""
        found = self.read()

        assert found[HEADER].branches == {"12:0": 0, "12:1": 0}, f"branches were {found[HEADER].branches!r}"

    @pytest.mark.parametrize(
        ("text", "case"),
        [pytest.param("{", "unparseable"), pytest.param(None, "missing")],
        ids=["text that does not parse", "a missing file"],
    )
    def test_a_missing_file_and_text_that_does_not_parse_each_give_none(
        self, tmp_path: Path, text: str | None, case: str
    ) -> None:
        """No readable report is `None`, never an empty mapping.

        Args:
            tmp_path: The temporary directory.
            text: The file's text, or `None` for no file.
            case: What the parameter stands for.
        """
        path = tmp_path / "report.json"
        if text is not None:
            path.write_text(text, encoding="utf-8")

        found = report.read(path)

        assert found is None, f"read returned {found!r} for the {case} case"
