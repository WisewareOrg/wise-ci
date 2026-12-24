"""Specifies the adapter that reads `go test -coverprofile` into per-file reach.

The profile is captured from the real `go test -race -covermode=atomic -coverpkg=./...` over two packages, at
`_testing/captures/go_coverage/two-binaries.profile`, so every block appears once per test binary. In it `a.go`'s
`Used` (line 5) is reached by the test of each package, `Unused` (line 10) by neither, and `b.go`'s line 5 starts three
blocks, the middle one a function literal no test calls.
"""

from pathlib import Path

import pytest

from wise_ci._coverage import FileReach
from wise_ci.go_coverage import report

CAPTURE = Path(__file__).resolve().parents[1] / "_testing" / "captures" / "go_coverage" / "two-binaries.profile"
A_FILE = "example.com/cov/a/a.go"
B_FILE = "example.com/cov/b/b.go"


class TestRead:
    """`read(path)`: the profile's blocks summed per block key, each file's line holding its lowest count."""

    def test_a_block_repeated_once_per_test_binary_is_summed(self) -> None:
        """`Used` is reached once in each of the two binaries, so its line reads 2."""
        found = report.read(CAPTURE)

        assert found is not None, "the captured profile was not read"
        assert found[A_FILE].lines[5] == 2, f"a.go's lines were {found[A_FILE].lines!r}"

    def test_a_block_at_zero_in_every_binary_stays_zero(self) -> None:
        """`Unused` is reached by no binary, so its line reads 0."""
        found = report.read(CAPTURE)

        assert found is not None, "the captured profile was not read"
        assert found[A_FILE].lines[10] == 0, f"a.go's lines were {found[A_FILE].lines!r}"

    def test_the_mode_line_is_skipped(self) -> None:
        """The `mode: atomic` line names no file, so only the two files appear."""
        found = report.read(CAPTURE)

        assert found is not None, "the captured profile was not read"
        assert set(found) == {A_FILE, B_FILE}, f"files were {sorted(found)!r}"

    def test_two_blocks_starting_on_one_line_give_that_line_the_lowest_count(self) -> None:
        """`b.go`'s line 5 starts blocks counted 1, 0 and 1, so it reads 0: a reached block never hides one at 0."""
        found = report.read(CAPTURE)

        assert found is not None, "the captured profile was not read"
        assert found[B_FILE] == FileReach({5: 0}, {}), f"b.go was {found[B_FILE]!r}"

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param("this is not a coverage profile\n", id="text-that-is-not-a-profile"),
            pytest.param("mode: atomic\nexample.com/m/a.go:5.17,7.2 1 many\n", id="a-count-that-is-not-a-number"),
            pytest.param("mode: atomic\nexample.com/m/a.go:5.17,7.2 1\n", id="a-block-line-with-no-count"),
        ],
    )
    def test_text_that_does_not_parse_is_none(self, tmp_path: Path, text: str) -> None:
        """A profile that is not one is a report that cannot be read.

        Args:
            tmp_path: The case's temporary directory.
            text: The file's text.
        """
        path = tmp_path / "profile.out"
        path.write_text(text)

        found = report.read(path)

        assert found is None, f"read returned {found!r}"
