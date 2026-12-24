"""Specifies `fpp`'s reader of `fpp-locate-defs`: the definitions its lines give and the lines it refuses."""

from pathlib import PurePosixPath

import pytest

from wise_ci.cpp import fpp

LOCATE = 'locate component Gnc.Spinner at "Gnc/Spinner/Spinner.fpp"'


class TestDefinitions:
    """`definitions(text)`: one `Definition` per `locate <kind> <qualified name> at "<path>"` line."""

    def test_a_locate_line_gives_its_kind_qualified_name_and_path(self) -> None:
        """The qualified name is split at its dots and the quoted path is a POSIX path."""
        found = fpp.definitions(LOCATE)

        assert found == (fpp.Definition("component", ("Gnc", "Spinner"), PurePosixPath("Gnc/Spinner/Spinner.fpp")),), (
            f"definitions returned {found!r}"
        )

    def test_empty_text_gives_no_definition(self) -> None:
        """Text with no line gives an empty tuple."""
        found = fpp.definitions("")

        assert found == (), f"definitions returned {found!r}"

    @pytest.mark.parametrize(
        ("text", "line"),
        [
            pytest.param(f"{LOCATE}\ngarbage", "garbage", id="a-valid-line-then-garbage"),
            pytest.param(
                "locate component Gnc.Spinner at Gnc/Spinner/Spinner.fpp",
                "locate component Gnc.Spinner at Gnc/Spinner/Spinner.fpp",
                id="an-unquoted-path",
            ),
        ],
    )
    def test_a_line_of_another_shape_raises_with_that_line_and_returns_no_tuple(self, text: str, line: str) -> None:
        """The error holds the offending line verbatim, and the valid line before it is not returned.

        Args:
            text: The tool's output.
            line: The line the error holds.
        """
        with pytest.raises(fpp.FppOutput) as refused:
            fpp.definitions(text)

        assert refused.value.line == line, f"the error held {refused.value.line!r}, expected {line!r}"
