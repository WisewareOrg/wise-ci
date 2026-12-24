"""Specifies which tracked files `file_set` calls Python: by suffix, by shebang or by a PEP 723 block."""

from pathlib import Path

import pytest

from wise_ci._testing.repo import FixtureRepo
from wise_ci.python import file_set

PEP_723 = b"# /// script\n# dependencies = []\n# ///\nprint(1)\n"


class TestFileSet:
    """`file_set(root)` over a committed fixture repository holding one tracked file a case writes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the committed fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    @pytest.mark.parametrize(
        ("name", "content", "python"),
        [
            pytest.param("script", b"#!/usr/bin/env python3\nprint(1)\n", True, id="row-1-env-python3"),
            pytest.param("script", b"#!/usr/bin/python3.12\nprint(1)\n", True, id="row-2-a-versioned-path"),
            pytest.param("script", b"#!/usr/bin/python3.13t\nprint(1)\n", True, id="row-3-the-free-threaded-name"),
            pytest.param("script", b"#!/usr/bin/env -S uv run --script\n", True, id="row-4-uv-run-script"),
            pytest.param("script", PEP_723, True, id="row-5-a-pep-723-block"),
            pytest.param("script", b"#!/usr/bin/env python3\r\nprint(1)\r\n", True, id="row-6-a-crlf-first-line"),
            pytest.param("script", b"\x00\x01\x02\xff\xfe", False, id="row-7-a-binary-file"),
            pytest.param("script", b"#!/bin/sh\necho 1\n", False, id="row-8-a-shell-shebang"),
            pytest.param("script", b"#!/usr/bin/env -S uv run\n", False, id="row-9-uv-run-without-script"),
            pytest.param("x.pyi", b"x: int\n", True, id="row-10-a-stub"),
            pytest.param("script", b"#!/usr/bin/env python2\nprint 1\n", False, id="row-11-python2"),
            pytest.param("x.sh", b"#!/usr/bin/env python3\nprint(1)\n", False, id="row-12-a-suffix-other-than-py"),
        ],
    )
    def test_a_tracked_file_is_python_by_its_suffix_or_its_content(
        self, name: str, content: bytes, python: bool
    ) -> None:
        """A tracked file is in the set when `.py` or `.pyi`, or suffixless with a Python first line or PEP 723 block.

        Args:
            name: The file's path.
            content: The file's bytes.
            python: Whether the file is in the set.
        """
        self.repo.seed({f"bin/{name}": content})

        found = file_set.file_set(self.repo.root)

        assert (f"bin/{name}" in found) == python, f"bin/{name} was {'absent' if python else 'present'} in {found}"

    def test_a_tracked_suffixless_file_missing_from_the_working_tree_is_not_in_the_set(self) -> None:
        """A tracked path that was deleted and not `git rm`-ed cannot be read, so it is left out without a crash."""
        self.repo.seed({"bin/script": b"#!/usr/bin/env python3\nprint(1)\n"})
        (self.repo.root / "bin" / "script").unlink()

        found = file_set.file_set(self.repo.root)

        assert "bin/script" not in found, f"the missing file was in {found}"
