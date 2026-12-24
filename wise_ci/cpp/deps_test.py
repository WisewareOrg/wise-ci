"""Specifies the dependency lists of C and C++ compiles: their reading, F´'s mark, the host entry and the header unit."""

from pathlib import Path

import pytest
from wise_ci.cpp.warnings import Entry

from wise_ci.cpp import deps

COMPILER = "g++"


class TestParse:
    """`parse(text)`: a make-format dependency file read as the paths it lists."""

    def test_one_dependency_is_one_path(self) -> None:
        """`a.o: a.cpp` lists the one dependency, the target dropped."""
        found = deps.parse("a.o: a.cpp\n")

        assert found == (Path("a.cpp"),), f"parse returned {found!r}"

    def test_continuation_lines_join_the_list(self) -> None:
        """A list broken over backslash-newline lines is one list, in order."""
        found = deps.parse("a.o: a.cpp \\\n inc/b.hpp \\\n inc/c.hpp\n")

        assert found == (Path("a.cpp"), Path("inc/b.hpp"), Path("inc/c.hpp")), f"parse returned {found!r}"

    def test_an_escaped_space_stays_inside_one_path(self) -> None:
        """A backslash-escaped space is part of one path, so `a b.hpp` is one dependency."""
        found = deps.parse("a.o: a.cpp inc/a\\ b.hpp\n")

        assert found == (Path("a.cpp"), Path("inc/a b.hpp")), f"parse returned {found!r}"

    def test_the_target_before_the_colon_is_dropped(self) -> None:
        """The object file named before `:` is no dependency."""
        found = deps.parse("build/out/a.o: a.cpp\n")

        assert Path("build/out/a.o") not in found, f"parse returned {found!r}"


class TestOnFprime:
    """`on_fprime(deps)`: whether a dependency lies under a directory holding `cmake/FPrime.cmake` and `Fw/`."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Keep the case's temporary directory, where each framework directory is built.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.root = tmp_path

    def framework(self, name: str, *, cmake: bool, fw: bool) -> Path:
        """Build a directory holding a header, and as many of the two marks as asked.

        Args:
            name: The directory's name under the case's directory.
            cmake: Whether to write `cmake/FPrime.cmake`.
            fw: Whether to make the `Fw/` directory.

        Returns:
            The header, `<name>/Fw/Types/FwTypes.hpp` or `<name>/include/Types.hpp` without `Fw/`.
        """
        top = self.root / name
        header = top / "Fw" / "Types" / "FwTypes.hpp" if fw else top / "include" / "Types.hpp"
        header.parent.mkdir(parents=True)
        header.write_text("#pragma once\n", encoding="utf-8")
        if cmake:
            (top / "cmake").mkdir()
            (top / "cmake" / "FPrime.cmake").write_text("# F Prime\n", encoding="utf-8")
        return header

    @pytest.mark.parametrize(
        ("cmake", "fw", "expected"),
        [
            pytest.param(True, True, True, id="both-marks"),
            pytest.param(True, False, False, id="only-cmake-fprime"),
            pytest.param(False, True, False, id="only-fw"),
        ],
    )
    def test_a_dependency_is_on_fprime_only_under_a_directory_holding_both_marks(
        self, cmake: bool, fw: bool, expected: bool
    ) -> None:
        """`cmake/FPrime.cmake` and `Fw/` together mark F´'s framework directory, neither alone.

        Args:
            cmake: Whether the directory holds `cmake/FPrime.cmake`.
            fw: Whether it holds `Fw/`.
            expected: What `on_fprime` returns.
        """
        header = self.framework("fprime", cmake=cmake, fw=fw)

        found = deps.on_fprime([header])

        assert found is expected, f"on_fprime returned {found!r}, expected {expected!r}"

    def test_no_dependency_is_not_on_fprime(self) -> None:
        """An empty list names no framework."""
        assert deps.on_fprime([]) is False, "on_fprime of no dependency was not False"


class TestHost:
    """`host(header, entries)`: the entry whose source shares the longest directory prefix with the header."""

    def entry(self, source: str) -> Entry:
        """Make an entry compiling one source.

        Args:
            source: The source's path.

        Returns:
            The entry, its directory the source's parent.
        """
        file = Path(source)
        return Entry(file.parent, file, (COMPILER, "-c", str(file)))

    def test_the_entry_sharing_the_longest_directory_prefix_hosts_the_header(self) -> None:
        """A header under `/p/lib/core` is hosted by the entry in `/p/lib/core/src`, not the one in `/p/app`."""
        entries = [self.entry("/p/app/main.cpp"), self.entry("/p/lib/core/src/a.cpp"), self.entry("/p/lib/b.cpp")]

        found = deps.host(Path("/p/lib/core/include/a.hpp"), entries)

        assert found == entries[1], f"host returned {found!r}"

    def test_a_tie_goes_to_the_first_entry(self) -> None:
        """Two entries sharing the same prefix leave the first the host."""
        entries = [self.entry("/p/lib/a.cpp"), self.entry("/p/lib/b.cpp")]

        found = deps.host(Path("/p/lib/c.hpp"), entries)

        assert found == entries[0], f"host returned {found!r}"


class TestHeader:
    """`header(header, entry)` over the pinned compiler: a header's one-line unit preprocessed alone."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Keep the case's temporary directory, where each header is written.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.root = tmp_path
        (tmp_path / "inc").mkdir()

    def host(self) -> Entry:
        """Make the entry whose arguments the header's unit is preprocessed under.

        Returns:
            An entry whose directory is the case's and whose arguments add `inc` to the include path.
        """
        return Entry(self.root, self.root / "a.cpp", (COMPILER, "-std=c++17", "-I", str(self.root / "inc")))

    def test_a_headers_one_line_unit_gives_its_dependency_list(self) -> None:
        """A header including another gives a list naming the header and the one it includes."""
        (self.root / "inc" / "b.hpp").write_text("#define B 1\n", encoding="utf-8")
        header = self.root / "a.hpp"
        header.write_text('#include "b.hpp"\n', encoding="utf-8")

        found = deps.header(header, self.host())

        assert found is not None, "a header that preprocesses gave None"
        names = {Path(path).name for path in found}
        assert {"a.hpp", "b.hpp"} <= names, f"header returned {found!r}"

    def test_a_header_whose_preprocess_exits_non_zero_gives_none(self) -> None:
        """A header including a file no search path holds does not preprocess, so it has no list."""
        header = self.root / "a.hpp"
        header.write_text('#include "absent.hpp"\n', encoding="utf-8")

        found = deps.header(header, self.host())

        assert found is None, f"header returned {found!r}"
