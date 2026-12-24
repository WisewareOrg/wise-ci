"""Specifies the two predicates of the `interpreter` part.

SH-2: a shell script's interpreter is `bash` or `sh`; `dash` and `ash` fail. SH-11: an executable bash script's first
line is exactly `#!/usr/bin/env bash`, so the pinned bash runs every script a test starts.
"""

import pytest

from wise_ci.shell import interpreter


class TestJudged:
    """`judged` over an interpreter's basename."""

    @pytest.mark.parametrize(
        ("name", "judged"),
        [
            pytest.param("bash", True, id="bash"),
            pytest.param("sh", True, id="sh"),
            pytest.param("dash", False, id="dash"),
            pytest.param("ash", False, id="ash"),
            pytest.param("zsh", False, id="zsh"),
            pytest.param("fish", False, id="fish"),
            pytest.param("ksh", False, id="ksh"),
        ],
    )
    def test_only_bash_and_sh_are_judged(self, name: str, judged: bool) -> None:
        """`bash` and `sh` are the interpreters a shell script may name; every other shell is not.

        Args:
            name: The interpreter's basename.
            judged: Whether the interpreter passes SH-2.
        """
        found = interpreter.judged(name)

        assert found is judged, f"judged({name!r}) was {found}"


class TestFirstLineOk:
    """`first_line_ok` over a first line as written."""

    @pytest.mark.parametrize(
        ("line", "ok"),
        [
            pytest.param("#!/usr/bin/env bash", True, id="env-bash-with-one-space"),
            pytest.param("#!/bin/bash", False, id="a-path-to-bash"),
            pytest.param("#!/usr/bin/env  bash", False, id="env-bash-with-two-spaces"),
            pytest.param("#!/usr/bin/bash", False, id="another-path-to-bash"),
        ],
    )
    def test_only_env_bash_with_one_space_is_the_line(self, line: str, ok: bool) -> None:
        """A first line meets SH-11 exactly when it is `#!/usr/bin/env bash`.

        Args:
            line: The first line as written.
            ok: Whether the line meets SH-11.
        """
        found = interpreter.first_line_ok(line)

        assert found is ok, f"first_line_ok({line!r}) was {found}"
