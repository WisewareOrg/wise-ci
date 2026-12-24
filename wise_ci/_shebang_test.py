"""Specifies the first-line rule that reads a file's shebang: its interpreter, its words and the line itself."""

from pathlib import Path

import pytest

from wise_ci import _shebang
from wise_ci._shebang import Shebang

PYTHON_LINE = "#!/usr/bin/env python3"
LONG_DIRECTORY = "a" * (256 - len("#!/") - len("/python3"))
LAST_BYTE_LINE = f"#!/{LONG_DIRECTORY}/python3"
LATE_WORD_LINE = f"#!/usr/bin/env{' ' * (256 - len('#!/usr/bin/env'))}python3"


class TestShebang:
    """`_shebang.read` over a file written in the case's temporary directory."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Name the file every case writes.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.path = tmp_path / "script"

    @pytest.mark.parametrize(
        ("content", "expected"),
        [
            pytest.param(f"{PYTHON_LINE}\n".encode(), Shebang("python3", (), PYTHON_LINE), id="env-and-an-interpreter"),
            pytest.param(
                b"#!/usr/bin/python3.12\n", Shebang("python3.12", (), "#!/usr/bin/python3.12"), id="a-versioned-path"
            ),
            pytest.param(
                b"#!/usr/bin/env -S uv run --script\n",
                Shebang("uv", ("run", "--script"), "#!/usr/bin/env -S uv run --script"),
                id="env-s-and-the-words-after-the-interpreter",
            ),
            pytest.param(f"{PYTHON_LINE}\r\nx = 1\r\n".encode(), Shebang("python3", (), PYTHON_LINE), id="crlf"),
            pytest.param(b"#!/bin/sh -e\n", Shebang("sh", ("-e",), "#!/bin/sh -e"), id="a-word-after-the-interpreter"),
            pytest.param(b"import os\n", None, id="a-first-line-that-is-not-a-shebang"),
            pytest.param(b"\x00\x01\x02\xff\xfe\n", None, id="binary"),
            pytest.param(b"", None, id="empty"),
            pytest.param(b"#!/usr/bin/env\n", Shebang("env", (), "#!/usr/bin/env"), id="env-and-nothing-after-it"),
            pytest.param(b"#!\n", Shebang("", (), "#!"), id="a-bare-shebang-marker"),
            pytest.param(
                b"#!/usr/bin/env -i python3\n", Shebang("python3", (), "#!/usr/bin/env -i python3"), id="an-env-flag"
            ),
            pytest.param(
                f"{LAST_BYTE_LINE}\n".encode(), Shebang("python3", (), LAST_BYTE_LINE), id="the-word-ends-at-byte-256"
            ),
        ],
    )
    def test_the_first_line_is_read_as_the_rule_states(self, content: bytes, expected: Shebang | None) -> None:
        """The interpreter, its words and the line come from the first line only, whole.

        Args:
            content: The file's bytes.
            expected: What `read` returns.
        """
        self.path.write_bytes(content)

        found = _shebang.read(self.path)

        assert found == expected, f"read returned {found!r}, expected {expected!r}"

    def test_a_word_that_begins_after_byte_256_is_neither_the_interpreter_nor_a_word(self) -> None:
        """An interpreter word starting at byte 257 is beyond the first line the rule reads."""
        self.path.write_bytes(f"{LATE_WORD_LINE}\n".encode())

        found = _shebang.read(self.path)

        assert found is None or (found.interpreter != "python3" and "python3" not in found.words), (
            f"read returned {found!r}, which holds the word that begins at byte 257"
        )
