"""Specifies cppcheck's unused functions: the lines read from its output and the ones every database's run reports."""

from pathlib import Path

import pytest

from wise_ci.cpp_coverage import cppcheck

CAPTURES = Path(__file__).resolve().parent.parent / "_testing" / "captures" / "cpp"
Unused = cppcheck.Unused


class TestUnused:
    """`unused(output)` over cppcheck 2.23.0's output under the shipped tab-separated template."""

    def test_an_unusedfunction_line_gives_its_unused_and_another_ids_line_is_dropped(self) -> None:
        """The capture holds an `unusedFunction` line and a `nullPointer` line; only the first is read."""
        output = (CAPTURES / "cppcheck.txt").read_text(encoding="utf-8")

        found = cppcheck.unused(output)

        assert found == (Unused("a.cpp", 1, "The function 'unusedHelper' is never used."),), (
            f"unused returned {found!r}"
        )

    def test_output_holding_no_unusedfunction_line_gives_none(self) -> None:
        """A run that reports another id only reads no unused function."""
        found = cppcheck.unused("Checking a.cpp ...\na.cpp\t3\tnullPointer\tNull pointer dereference: p\n")

        assert found == (), f"unused returned {found!r}"


class TestCommon:
    """`common(runs)`: the unused functions every database's run reports, in path then line order."""

    @pytest.mark.parametrize(
        ("runs", "expected"),
        [
            pytest.param(
                [(Unused("a.cpp", 1, "m"),), (Unused("a.cpp", 1, "m"),)],
                (Unused("a.cpp", 1, "m"),),
                id="a-function-every-run-reports-is-kept",
            ),
            pytest.param(
                [(Unused("a.cpp", 1, "m"), Unused("b.cpp", 2, "m")), (Unused("a.cpp", 1, "m"),)],
                (Unused("a.cpp", 1, "m"),),
                id="a-function-only-one-run-reports-is-dropped",
            ),
            pytest.param(
                [
                    (Unused("b.cpp", 1, "m"), Unused("a.cpp", 10, "m"), Unused("a.cpp", 2, "m")),
                    (Unused("a.cpp", 2, "m"), Unused("a.cpp", 10, "m"), Unused("b.cpp", 1, "m")),
                ],
                (Unused("a.cpp", 2, "m"), Unused("a.cpp", 10, "m"), Unused("b.cpp", 1, "m")),
                id="the-result-is-in-path-then-line-order",
            ),
        ],
    )
    def test_only_what_every_run_reports_is_kept_in_path_then_line_order(
        self, runs: list[tuple[cppcheck.Unused, ...]], expected: tuple[cppcheck.Unused, ...]
    ) -> None:
        """A function unused in every configuration is unused; one a configuration uses is not.

        Args:
            runs: One tuple of unused functions per database's run.
            expected: What `common` returns.
        """
        found = cppcheck.common(runs)

        assert found == expected, f"common returned {found!r}"
