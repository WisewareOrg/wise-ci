"""Specifies `find`, which locates the toolchain's own `gcov` and `readelf` from what the compiler answers (R-N5b).

The compiler is the mock compiler of `_testing/compiler.py`, answering `-print-prog-name=readelf`, `-dumpmachine` and
`-dumpfullversion` as each row sets them, so the rows read what `find` does with the answers and not the host's layout.
"""

import stat
from pathlib import Path

import pytest

from wise_ci._testing import compiler
from wise_ci.cpp_coverage import tools

MACHINE = "x86_64-conda-linux-gnu"
VERSION = "15.2.0"
GCOV_BANNER = "gcov (conda-forge gcc {version}-7) {version}\nCopyright (C) 2025 Free Software Foundation, Inc.\n"
NO_SUCH_FILE = "no such file"
BARE_CAUSE = "the compiler answered a bare name for readelf, not a path"


def executable(path: Path, text: str) -> None:
    """Write an executable script.

    Args:
        path: Where to write it.
        text: Its contents.
    """
    path.write_text(text, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class TestFind:
    """`find(compiler)`: the toolchain directory `D` is named by the compiler's `-print-prog-name=readelf`."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Make the toolchain directory `D`, an empty working directory and the mock compiler's directory.

        Args:
            tmp_path: The temporary directory.
            monkeypatch: The environment's patcher.
        """
        self.directory = (tmp_path / "toolchain" / "bin").resolve()
        self.directory.mkdir(parents=True)
        self.work = tmp_path / "work"
        self.work.mkdir()
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        monkeypatch.chdir(self.work)

    @property
    def gcov(self) -> Path:
        """Give the path of `D`'s `gcov`.

        Returns:
            `D/<machine>-gcov`.
        """
        return self.directory / f"{MACHINE}-gcov"

    @property
    def readelf(self) -> Path:
        """Give the path of `D`'s `readelf`.

        Returns:
            `D/<machine>-readelf`.
        """
        return self.directory / f"{MACHINE}-readelf"

    def toolchain(self, *, gcov_version: str = VERSION) -> None:
        """Write both of `D`'s tools, the gcov printing `gcov_version` on its `--version` line.

        Args:
            gcov_version: The version `gcov --version` prints.
        """
        executable(self.gcov, f"#!/bin/sh\nprintf '%s' '{GCOV_BANNER.format(version=gcov_version)}'\n")
        executable(self.readelf, "#!/bin/sh\n")

    def mock(self, answer: str) -> str:
        """Install the mock compiler answering `readelf` with `answer`.

        Args:
            answer: What `-print-prog-name=readelf` prints.

        Returns:
            The compiler's path as the database would hold it.
        """
        return str(compiler.install(self.bin, readelf=answer, machine=MACHINE, version=VERSION))

    def test_an_answer_naming_the_toolchains_readelf_gives_its_gcov_and_readelf_whole(self) -> None:
        """`D/<machine>-gcov` and `D/<machine>-readelf` are returned, `D` being the answer's directory."""
        self.toolchain()
        path = self.mock(str(self.readelf))

        found = tools.find(path)

        assert found == tools.Tools(gcov=self.gcov, readelf=self.readelf), f"find returned {found!r}"

    def test_a_bare_name_answer_is_refused_before_any_resolution(self) -> None:
        """`readelf` alone would resolve against the working directory, which here holds a whole toolchain."""
        self.toolchain()
        self.gcov.rename(self.work / self.gcov.name)
        self.readelf.rename(self.work / self.readelf.name)
        path = self.mock("readelf")

        with pytest.raises(tools.ToolsError) as raised:
            tools.find(path)

        error = raised.value
        assert (error.compiler, error.tried, error.cause) == (path, "readelf", BARE_CAUSE), (
            f"the error was {error.compiler!r}, {error.tried!r}, {error.cause!r}"
        )

    @pytest.mark.parametrize("missing", ["gcov", "readelf"])
    def test_a_toolchain_directory_missing_a_tool_names_the_first_missing_one(self, missing: str) -> None:
        """With `D/<machine>-<missing>` absent, `tried` is that path and the cause is `no such file`.

        Args:
            missing: Which of the two tools is absent.
        """
        self.toolchain()
        getattr(self, missing).unlink()
        path = self.mock(str(self.readelf))

        with pytest.raises(tools.ToolsError) as raised:
            tools.find(path)

        error = raised.value
        assert (error.compiler, error.tried, error.cause) == (path, str(getattr(self, missing)), NO_SUCH_FILE), (
            f"the error was {error.compiler!r}, {error.tried!r}, {error.cause!r}"
        )

    def test_a_gcov_of_another_version_than_the_compiler_is_refused_naming_both(self) -> None:
        """A `gcov --version` whose first line ends `14.1.0`, against the compiler's `15.2.0`."""
        self.toolchain(gcov_version="14.1.0")
        path = self.mock(str(self.readelf))

        with pytest.raises(tools.ToolsError) as raised:
            tools.find(path)

        error = raised.value
        assert (error.compiler, error.tried, error.cause) == (
            path,
            str(self.gcov),
            "gcov 14.1.0 does not match the compiler's 15.2.0",
        ), f"the error was {error.compiler!r}, {error.tried!r}, {error.cause!r}"
