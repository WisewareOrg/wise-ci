"""Specifies `find`, which locates the toolchain's own `gcov` and `readelf` from what the compiler answers (R-N5b).

The compiler is the mock compiler of `_testing/compiler.py`, answering `-print-prog-name=readelf`, `-dumpmachine` and
`-dumpfullversion` as each row sets them, so the rows read what `find` does with the answers and not the host's layout.
"""

import stat
from pathlib import Path
from typing import Any

import pytest

from wise_ci._testing import compiler
from wise_ci.cpp_coverage import tools

MACHINE = "x86_64-conda-linux-gnu"
VERSION = "15.2.0"
GCOV_BANNER = "gcov (conda-forge gcc {version}-7) {version}\nCopyright (C) 2025 Free Software Foundation, Inc.\n"
NO_SUCH_FILE = "no such file"
BARE_CAUSE = "the compiler answered a bare name for readelf, and no absolute PATH entry holds it"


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
        self.monkeypatch = monkeypatch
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

    def toolchain(self, *, gcov_version: str = VERSION, gcov_banner: str | None = None) -> None:
        """Write both of `D`'s tools, the gcov printing `gcov_banner` or else `gcov_version` on its `--version` line.

        Args:
            gcov_version: The version `gcov --version` prints.
            gcov_banner: What `gcov --version` prints whole, in place of the usual banner.
        """
        banner = GCOV_BANNER.format(version=gcov_version) if gcov_banner is None else gcov_banner
        executable(self.gcov, f"#!/bin/sh\nprintf '%s' '{banner}'\n")
        executable(self.readelf, "#!/bin/sh\n")

    def mock(self, answer: str, *, machine: str = MACHINE, version: str = VERSION, machine_status: int = 0) -> str:
        """Install the mock compiler answering `readelf` with `answer`.

        Args:
            answer: What `-print-prog-name=readelf` prints.
            machine: What `-dumpmachine` prints.
            version: What `-dumpfullversion` prints.
            machine_status: The exit status of `-dumpmachine`.

        Returns:
            The compiler's path as the database would hold it.
        """
        return str(
            compiler.install(self.bin, readelf=answer, machine=machine, version=version, machine_status=machine_status)
        )

    def test_an_answer_naming_the_toolchains_readelf_gives_its_gcov_and_readelf_whole(self) -> None:
        """`D/<machine>-gcov` and `D/<machine>-readelf` are returned, `D` being the answer's directory."""
        self.toolchain()
        path = self.mock(str(self.readelf))

        found = tools.find(path)

        assert found == tools.Tools(gcov=self.gcov, readelf=self.readelf), f"find returned {found!r}"

    def decoy(self) -> None:
        """Make the working directory hold a whole toolchain reachable by the bare name `readelf`."""
        banner = GCOV_BANNER.format(version=VERSION)
        executable(self.work / f"{MACHINE}-gcov", f"#!/bin/sh\nprintf '%s' '{banner}'\n")
        executable(self.work / f"{MACHINE}-readelf", "#!/bin/sh\n")
        executable(self.work / "readelf", "#!/bin/sh\n")

    @pytest.mark.parametrize(
        "path",
        [
            pytest.param("{bin}", id="an-absolute-entry-holding-no-readelf"),
            pytest.param(".", id="the-working-directory"),
            pytest.param(":{bin}", id="a-leading-empty-entry"),
        ],
    )
    def test_a_bare_name_answer_resolving_through_no_absolute_entry_is_refused(self, path: str) -> None:
        """`readelf` alone is refused when no absolute `PATH` entry holds it, though the working directory does.

        Args:
            path: The `PATH`, with the mock compiler's directory at `{bin}`.
        """
        self.toolchain()
        self.decoy()
        compiler_path = self.mock("readelf")
        self.monkeypatch.setenv("PATH", path.format(bin=self.bin))

        with pytest.raises(tools.ToolsError) as raised:
            tools.find(compiler_path)

        error = raised.value
        assert (error.compiler, error.tried, error.cause) == (compiler_path, "readelf", BARE_CAUSE), (
            f"the error was {error.compiler!r}, {error.tried!r}, {error.cause!r}"
        )

    @pytest.mark.parametrize(
        "path",
        [
            pytest.param("{bin}:{directory}", id="an-absolute-entry-holding-readelf"),
            pytest.param(".:{directory}", id="the-working-directory-first"),
        ],
    )
    def test_a_bare_name_answer_resolves_through_an_absolute_entry_to_the_toolchains_directory(self, path: str) -> None:
        """`readelf`, a link in `D` to `<machine>-readelf`, gives `D`'s tools whole, never the working directory's.

        Args:
            path: The `PATH`, with the mock compiler's directory at `{bin}` and `D` at `{directory}`.
        """
        self.toolchain()
        (self.directory / "readelf").symlink_to(self.readelf)
        self.decoy()
        compiler_path = self.mock("readelf")
        self.monkeypatch.setenv("PATH", path.format(bin=self.bin, directory=self.directory))

        found = tools.find(compiler_path)

        assert found == tools.Tools(gcov=self.gcov, readelf=self.readelf), f"find returned {found!r}"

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

    @pytest.mark.parametrize(
        ("answers", "banner", "installed", "query", "cause"),
        [
            pytest.param(
                {"answer": ""},
                None,
                True,
                "{compiler} -print-prog-name=readelf",
                "printed nothing",
                id="readelf-nothing",
            ),
            pytest.param(
                {"machine": ""}, None, True, "{compiler} -dumpmachine", "printed nothing", id="machine-nothing"
            ),
            pytest.param(
                {"version": ""}, None, True, "{compiler} -dumpfullversion", "printed nothing", id="version-nothing"
            ),
            pytest.param({}, "", True, "{gcov} --version", "printed nothing", id="gcov-version-nothing"),
            pytest.param(
                {"machine_status": 3}, None, True, "{compiler} -dumpmachine", "exited 3", id="machine-exits-3-printing"
            ),
            pytest.param(
                {},
                None,
                False,
                "{compiler} -print-prog-name=readelf",
                "[Errno 2] No such file or directory: '{compiler}'",
                id="compiler-cannot-start",
            ),
        ],
    )
    def test_a_query_that_fails_is_refused_naming_the_command_whole_and_why(
        self, answers: dict[str, Any], banner: str | None, installed: bool, query: str, cause: str
    ) -> None:
        """A run that prints nothing, exits non-zero or cannot start is refused as such, before any other refusal.

        Each of the four runs gets a parameter for printing nothing, since an empty answer from each would otherwise
        reach a different refusal or a crash. A `-dumpmachine` that exits 3 after printing a machine is refused on
        the status, not the text.

        Args:
            answers: What the mock compiler is set to answer or exit with, beyond a readelf in `D`.
            banner: What `gcov --version` prints whole, or None for the usual one.
            installed: Whether the compiler is the mock, or a path where no compiler exists.
            query: The command line `find` ran, with the compiler's and the gcov's paths to fill in.
            cause: The reason, with the compiler's path to fill in.
        """
        self.toolchain(gcov_banner=banner)
        arguments: dict[str, Any] = {"answer": str(self.readelf), **answers}
        path = self.mock(**arguments) if installed else str(self.bin / "g++")

        with pytest.raises(tools.ToolsError) as raised:
            tools.find(path)

        error = raised.value
        assert (error.compiler, error.tried, error.cause) == (
            path,
            query.format(compiler=path, gcov=self.gcov),
            cause.format(compiler=path),
        ), f"the error was {error.compiler!r}, {error.tried!r}, {error.cause!r}"
