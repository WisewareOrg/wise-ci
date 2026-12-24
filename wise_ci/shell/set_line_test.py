"""Specifies `meets`: whether a file's first top-level command is its dialect's `set` line, read from shfmt's tree.

SH-5: a bash file runs `set -euo pipefail`, and a POSIX `sh` file `set -eu`, as its first command at the top level,
outside any function, condition or subshell. Long forms, other orders, splits and shebang options fail; a trailing
comment, and later `set` lines, do not. The tree is the pinned shfmt's, so the tests are a contract with the tool.
"""

from collections.abc import Callable, Mapping

import pytest

from wise_ci.shell import set_line

BASH = "#!/usr/bin/env bash\n"
SH = "#!/bin/sh\n"
SET = "set -euo pipefail\n"
Tree = Callable[[str, str], Mapping[str, object]]


class TestMeets:
    """`meets` over the tree the pinned shfmt gives a text."""

    @pytest.mark.parametrize(
        ("text", "dialect", "meets"),
        [
            pytest.param(f"{BASH}{SET}echo x\n", "bash", True, id="bash-set-euo-pipefail-first"),
            pytest.param(f"{BASH}set -euo pipefail # strict\necho x\n", "bash", True, id="a-trailing-comment"),
            pytest.param(f"{BASH}# header\n\n# more\n{SET}echo x\n", "bash", True, id="comment-lines-before-it"),
            pytest.param(f"{BASH}{SET}set -x\nset +x\n", "bash", True, id="later-set-lines-after-it"),
            pytest.param(f"{SH}set -eu\necho x\n", "sh", True, id="sh-set-eu-first"),
            pytest.param(f"{BASH}set -eu\necho x\n", "bash", False, id="bash-set-eu"),
            pytest.param(f"{BASH}set -o errexit -o nounset -o pipefail\necho x\n", "bash", False, id="the-long-forms"),
            pytest.param(f"{BASH}set -e -u -o pipefail\necho x\n", "bash", False, id="split-flags"),
            pytest.param(f"{BASH}set -ueo pipefail\necho x\n", "bash", False, id="another-order"),
            pytest.param(f"{BASH}echo x\n{SET}", "bash", False, id="an-echo-first"),
            pytest.param(f"{BASH}f() {{\n  {SET}}}\nf\n", "bash", False, id="the-line-inside-a-function"),
            pytest.param(f"{BASH}if true; then\n  {SET}fi\n", "bash", False, id="the-line-inside-an-if"),
            pytest.param(f"{BASH}(\n  {SET})\n", "bash", False, id="the-line-inside-a-subshell"),
            pytest.param(f"{BASH}X='\n{SET}'\necho x\n", "bash", False, id="the-line-inside-a-string"),
            pytest.param(f"{SH}set -euo pipefail\necho x\n", "sh", False, id="sh-set-euo-pipefail"),
        ],
    )
    def test_the_first_command_is_the_dialects_set_line_or_it_is_not(
        self, tree: Tree, text: str, dialect: str, meets: bool
    ) -> None:
        """A file meets SH-5 exactly when its first top-level command is the dialect's `set` line.

        Args:
            tree: The pinned shfmt's reading of a text.
            text: The file's text.
            dialect: The dialect the file is read as.
            meets: Whether the file meets the rule.
        """
        found = set_line.meets(tree(text, dialect), dialect)

        assert found is meets, f"meets was {found} for {text!r} read as {dialect}"

    @pytest.mark.parametrize(
        "line",
        [
            pytest.param('"set" -euo pipefail', id="the-command-word-quoted"),
            pytest.param('set -euo "pipefail"', id="an-argument-quoted"),
            pytest.param("${S}et -euo pipefail", id="the-command-word-expanded"),
        ],
    )
    def test_a_word_that_is_not_one_literal_part_is_not_the_line(self, tree: Tree, line: str) -> None:
        """A word of more than one part, or of another type, is not matched, so a quoted or expanded `set` is no line.

        Args:
            tree: The pinned shfmt's reading of a text.
            line: The first command.
        """
        text = f"{BASH}{line}\necho x\n"

        found = set_line.meets(tree(text, "bash"), "bash")

        assert found is False, f"meets was {found} for {text!r}"
