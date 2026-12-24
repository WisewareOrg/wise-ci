"""Specifies `unexplained`: the ShellCheck directives COD-3 fails for a missing code or a missing reason."""

import pytest

from wise_ci.shell import directives


class TestUnexplained:
    """`unexplained` over a script's text: the line numbers of directives that name no code or carry no reason."""

    @pytest.mark.parametrize(
        ("text", "lines"),
        [
            pytest.param("# shellcheck disable=SC2086 # the word is split on purpose\necho $x\n", (), id="a-reason"),
            pytest.param(
                "# shellcheck disable=SC2086,SC2046 # both are split on purpose\necho $x\n",
                (),
                id="two-codes-and-a-reason",
            ),
            pytest.param("echo ok\n\n# shellcheck disable=SC2086\necho $x\n", (3,), id="no-reason"),
            pytest.param("# shellcheck disable=all # everything\necho $x\n", (1,), id="disable-all-even-with-a-reason"),
            pytest.param("# shellcheck disable= # nothing named\necho $x\n", (1,), id="no-code"),
            pytest.param("# shellcheck source=x\n. x\n", (), id="another-directive-is-not-read"),
        ],
    )
    def test_a_directive_without_a_code_or_a_reason_is_reported_by_its_line(
        self, text: str, lines: tuple[int, ...]
    ) -> None:
        """A `disable` directive passes with codes and a reason after a second `#`; `disable=all` and no code fail.

        Args:
            text: The script's text.
            lines: The 1-based lines of the directives that fail.
        """
        found = directives.unexplained(text)

        assert found == lines, f"unexplained was {found}, expected {lines}"
