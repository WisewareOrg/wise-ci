"""Specifies which lines of a C or C++ file hold a pragma: JPL Rule 1 prohibits the directive and its operator form."""

import pytest

from wise_ci.cpp import pragmas


class TestLines:
    """`lines(text)`: the numbers of the lines holding a `#pragma` directive or a `_Pragma` operator."""

    @pytest.mark.parametrize(
        "line",
        [
            pytest.param("#pragma once", id="pragma-once"),
            pytest.param("  #  pragma GCC diagnostic ignored", id="an-indented-directive-with-spaces"),
            pytest.param('_Pragma("GCC diagnostic ignored")', id="the-operator"),
            pytest.param('_Pragma ("x")', id="the-operator-with-a-space"),
            pytest.param('// _Pragma("x") is written here', id="the-operator-in-a-comment"),
        ],
    )
    def test_a_pragma_gives_its_line(self, line: str) -> None:
        """Each form is found on the second line, whatever surrounds it.

        Args:
            line: The line holding the pragma.
        """
        found = pragmas.lines(f"int a;\n{line}\nint b;\n")

        assert found == (2,), f"lines returned {found!r}"

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param("#ifndef A_H\n#define A_H\nint a;\n#endif\n", id="include-guards"),
            pytest.param("#pragmatic\n", id="a-directive-that-only-begins-with-the-word"),
            pytest.param("int x_Pragma(int a);\n", id="a-name-ending-in-the-operator"),
        ],
    )
    def test_what_is_no_pragma_gives_none(self, text: str) -> None:
        """Include guards, `#pragmatic` and `x_Pragma(` are no pragma.

        Args:
            text: The file's text.
        """
        found = pragmas.lines(text)

        assert found == (), f"lines returned {found!r}"
