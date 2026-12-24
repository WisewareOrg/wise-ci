"""Specifies `sanitizers`' two readers: AddressSanitizer's log files and the producer strings of the measured objects.

Both read what the real tools wrote, captured at `_testing/captures/cpp/`: the logs `asan-*.txt` from `g++` 15.2.0's
AddressSanitizer under `log_path`, with the checkout's directory written as `/repo`, and `producers.txt`, the
`DW_AT_producer` string `readelf --debug-dump=info` printed for an object compiled with each flag set.
"""

from pathlib import Path

import pytest

from wise_ci.cpp import sanitizers

CAPTURES = Path(__file__).resolve().parent.parent / "_testing" / "captures" / "cpp"
ROOT = Path("/repo")
OVERFLOW = "cppsrc/test/overflow_test.cpp"
HUGE = "cppsrc/test/huge_test.cpp"
OVERFLOW_LINE = "AddressSanitizer: heap-buffer-overflow"
HUGE_LINE = (
    "AddressSanitizer: requested allocation size 0x4000000000000000 (0x4000000000001000 after adjustments for "
    "alignment, red zones etc.) exceeds maximum supported size of 0x10000000000 (thread T0)"
)


SAME = ("/repo/", "/repo/")


class TestReports:
    """`reports(directory, root, tracked)`: one line for each `asan.*` file, from the report's first line and frame."""

    @pytest.mark.parametrize(
        ("logs", "rewrite", "tracked", "expected"),
        [
            pytest.param(
                {"asan.7": "asan-heap-buffer-overflow.txt"},
                SAME,
                frozenset({OVERFLOW}),
                (f"{OVERFLOW}:3: {OVERFLOW_LINE}",),
                id="the-first-frame-in-a-tracked-file",
            ),
            pytest.param(
                {"asan.7": "asan-heap-buffer-overflow.txt"},
                SAME,
                frozenset(),
                (f"/repo/{OVERFLOW}:3: {OVERFLOW_LINE}",),
                id="the-first-frame-as-written-when-none-is-tracked",
            ),
            pytest.param(
                {"asan.7": "asan-allocation-too-big.txt"},
                SAME,
                frozenset({HUGE}),
                (f"{HUGE}:2: {HUGE_LINE}",),
                id="a-report-line-with-no-on-runs-to-the-lines-end",
            ),
            pytest.param(
                {"asan.9": "asan-heap-buffer-overflow.txt", "asan.10": "asan-allocation-too-big.txt"},
                SAME,
                frozenset({OVERFLOW, HUGE}),
                (f"{HUGE}:2: {HUGE_LINE}", f"{OVERFLOW}:3: {OVERFLOW_LINE}"),
                id="two-logs-in-name-order",
            ),
            pytest.param(
                {"asan.7": "asan-heap-buffer-overflow.txt"},
                ("/repo/", "/elsewhere/"),
                frozenset({OVERFLOW}),
                (f"/elsewhere/{OVERFLOW}:3: {OVERFLOW_LINE}",),
                id="an-absolute-frame-outside-the-root-is-not-tracked-by-its-ending",
            ),
            pytest.param(
                {"asan.7": "asan-heap-buffer-overflow.txt"},
                ("/repo/cppsrc/test/", "/repo/cppsrc/build/../test/"),
                frozenset({OVERFLOW}),
                (f"{OVERFLOW}:3: {OVERFLOW_LINE}",),
                id="a-frame-reaching-a-tracked-file-through-dot-dot-is-tracked",
            ),
            pytest.param(
                {"asan.7": "asan-allocation-too-big.txt"},
                ("../../../../libsanitizer/asan/asan_new_delete.cpp:89", "cppsrc/test/overflow_test.cpp:7"),
                frozenset({OVERFLOW, HUGE}),
                (f"{HUGE}:2: {HUGE_LINE}",),
                id="a-relative-frame-equal-to-a-tracked-path-is-not-tracked",
            ),
        ],
    )
    def test_each_log_gives_one_line_and_the_lines_follow_the_file_names(
        self,
        tmp_path: Path,
        logs: dict[str, str],
        rewrite: tuple[str, str],
        tracked: frozenset[str],
        expected: tuple[str, ...],
    ) -> None:
        """Every line is asserted whole: location, `AddressSanitizer:` and the kind.

        Args:
            tmp_path: The case's temporary directory, the log directory.
            logs: Each log's file name and the capture it holds.
            rewrite: A text in the captures and what replaces it, to place a frame's path.
            tracked: The repository's tracked files.
            expected: The lines `reports` returns.
        """
        for name, capture in logs.items():
            text = (CAPTURES / capture).read_text(encoding="utf-8").replace(*rewrite)
            (tmp_path / name).write_text(text, encoding="utf-8")

        found = sanitizers.reports(tmp_path, ROOT, tracked)

        assert found == expected, f"reports returned {found!r}"


def producers() -> dict[str, str]:
    """Read the captured producer strings.

    Returns:
        Each flag set's name and the `DW_AT_producer` string of an object compiled with it.
    """
    rows = (line.split("\t", 1) for line in (CAPTURES / "producers.txt").read_text(encoding="utf-8").splitlines())
    return {name: producer for name, producer in rows}


class TestUnsanitized:
    """`unsanitized(producers)`: the sources whose producer lacks a flag the measured build must carry."""

    @pytest.mark.parametrize(
        ("flags", "expected"),
        [
            pytest.param("no-address", ("cppsrc/src/unit.cpp: built without the sanitizers",), id="no-address"),
            pytest.param("no-undefined", ("cppsrc/src/unit.cpp: built without the sanitizers",), id="no-undefined"),
            pytest.param(
                "no-recover-flag", ("cppsrc/src/unit.cpp: built without the sanitizers",), id="no-fno-sanitize-recover"
            ),
            pytest.param("all", (), id="all-three-flags"),
        ],
    )
    def test_a_producer_lacking_a_flag_names_its_source_and_one_carrying_all_names_nothing(
        self, flags: str, expected: tuple[str, ...]
    ) -> None:
        """The key is the repository-relative source; the line is whole.

        Args:
            flags: The captured flag set the object was compiled with.
            expected: The lines `unsanitized` returns.
        """
        found = sanitizers.unsanitized({"cppsrc/src/unit.cpp": producers()[flags]})

        assert found == expected, f"unsanitized returned {found!r}"
