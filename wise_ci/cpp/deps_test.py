"""Specifies the dependency lists of C and C++ compiles: their reading, F´'s mark, the host entry, the header unit."""

from pathlib import Path

import pytest

from wise_ci.cpp import deps
from wise_ci.cpp.warnings import Entry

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


class TestFlight:
    """`flight(root, entries, deps, headers, test)`: the tracked files that are flight code, by their own compile."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build F´'s framework directory under the case's temporary directory, apart from the repository root.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.root = tmp_path / "repo"
        self.root.mkdir()
        framework = tmp_path / "fprime"
        (framework / "cmake").mkdir(parents=True)
        (framework / "cmake" / "FPrime.cmake").write_text("# F Prime\n", encoding="utf-8")
        (framework / "Fw" / "Types").mkdir(parents=True)
        self.fprime = framework / "Fw" / "Types" / "FwTypes.hpp"
        self.fprime.write_text("#pragma once\n", encoding="utf-8")

    def entry(self, source: str) -> Entry:
        """Make an entry compiling one source of the repository.

        Args:
            source: The source's path under the repository's root.

        Returns:
            The entry.
        """
        file = self.root / source
        return Entry(self.root, file, (COMPILER, "-c", str(file)))

    def flight(
        self,
        entries: list[Entry],
        lists: dict[Path, tuple[Path, ...]],
        headers: dict[Path, tuple[Path, ...]] | None = None,
        test: frozenset[str] = frozenset(),
    ) -> frozenset[str]:
        """Call `flight` over the repository's root.

        Args:
            entries: The database's entries.
            lists: Each entry's source and its dependency list.
            headers: Each tracked header and the dependency list of its own one-line unit.
            test: The repository-relative paths that are test code by name.

        Returns:
            The flight files, repository-relative.
        """
        return deps.flight(self.root, entries, lists, headers or {}, test)

    def test_an_entry_whose_list_holds_an_fprime_header_gives_its_source(self) -> None:
        """A source whose compile reads F´'s framework is flight code."""
        entry = self.entry("src/a.cpp")

        found = self.flight([entry], {entry.file: (entry.file, self.fprime)})

        assert found == {"src/a.cpp"}, f"flight returned {found!r}"

    @pytest.mark.parametrize(
        "source",
        [
            pytest.param("src/a_test.cpp", id="a-test-postfix"),
            pytest.param("fsw/mock/actuator/Actuator.cpp", id="a-mock-path-word"),
        ],
    )
    def test_a_source_that_is_test_code_by_name_is_not_flight(self, source: str) -> None:
        """A source named in `test` is not flight code though its compile reads F´'s framework.

        Args:
            source: The source's repository-relative path.
        """
        entry = self.entry(source)

        found = self.flight([entry], {entry.file: (entry.file, self.fprime)}, test=frozenset({source}))

        assert found == frozenset(), f"flight returned {found!r}"

    @pytest.mark.parametrize(
        "header",
        [
            pytest.param("src/a_test.hpp", id="a-test-postfix"),
            pytest.param("fsw/mock/actuator/Actuator.hpp", id="a-mock-path-word"),
        ],
    )
    def test_a_header_that_is_test_code_by_name_is_not_flight(self, header: str) -> None:
        """A header named in `test` is not flight code though its own list holds an F´ header.

        Args:
            header: The header's repository-relative path.
        """
        entry = self.entry("src/a.cpp")
        path = self.root / header

        found = self.flight(
            [entry],
            {entry.file: (entry.file, self.fprime, path)},
            {path: (path, self.fprime)},
            frozenset({header}),
        )

        assert found == {"src/a.cpp"}, f"flight returned {found!r}"

    @pytest.mark.parametrize(
        "binding",
        [
            pytest.param("include/Python.h", id="python-h"),
            pytest.param("include/pybind11/pybind11.h", id="a-header-under-pybind11"),
        ],
    )
    def test_an_entry_that_reads_a_python_binding_is_not_flight(self, binding: str) -> None:
        """A source whose list holds `Python.h` or a header under `pybind11/` is a binding, never flight code.

        Args:
            binding: The binding header's path in the dependency list.
        """
        entry = self.entry("src/binding.cpp")

        found = self.flight([entry], {entry.file: (entry.file, self.fprime, self.root / binding)})

        assert found == frozenset(), f"flight returned {found!r}"

    def test_an_entry_not_built_on_fprime_is_not_flight(self) -> None:
        """A source whose list holds no F´ header is not flight code."""
        entry = self.entry("src/plain.cpp")

        found = self.flight([entry], {entry.file: (entry.file, self.root / "inc" / "plain.hpp")})

        assert found == frozenset(), f"flight returned {found!r}"

    def test_a_header_only_tests_include_whose_own_list_holds_an_fprime_header_is_flight(self) -> None:
        """A header is judged by its own preprocessed list, never by who includes it."""
        entry = self.entry("src/a_test.cpp")
        header = self.root / "inc" / "shared.hpp"

        found = self.flight(
            [entry],
            {entry.file: (entry.file, header)},
            {header: (header, self.fprime)},
            frozenset({"src/a_test.cpp"}),
        )

        assert found == {"inc/shared.hpp"}, f"flight returned {found!r}"

    def test_a_header_a_flight_entry_includes_whose_own_list_holds_none_is_not_flight(self) -> None:
        """A flight source includes a header that reads nothing of F´'s: the header is not flight code."""
        entry = self.entry("src/a.cpp")
        header = self.root / "inc" / "plain.hpp"

        found = self.flight([entry], {entry.file: (entry.file, self.fprime, header)}, {header: (header,)})

        assert found == {"src/a.cpp"}, f"flight returned {found!r}"

    def test_an_untracked_header_is_never_returned(self) -> None:
        """A dependency no tracked header table holds is not flight code, whatever it includes."""
        entry = self.entry("src/a.cpp")
        generated = self.root / "build" / "Gen.hpp"

        found = self.flight([entry], {entry.file: (entry.file, self.fprime, generated)})

        assert found == {"src/a.cpp"}, f"flight returned {found!r}"

    def test_an_entry_whose_file_lies_outside_the_root_is_not_flight(self) -> None:
        """A source outside the repository is no tracked file."""
        outside = Entry(self.root, self.root.parent / "elsewhere" / "a.cpp", (COMPILER, "-c", "a.cpp"))

        found = self.flight([outside], {outside.file: (outside.file, self.fprime)})

        assert found == frozenset(), f"flight returned {found!r}"

    def test_an_entry_written_with_a_parent_step_is_returned_by_its_resolved_relative_path(self) -> None:
        """`<root>/build/../src/a.cpp` is `src/a.cpp`."""
        written = self.root / "build" / ".." / "src" / "a.cpp"
        entry = Entry(self.root, written, (COMPILER, "-c", str(written)))

        found = self.flight([entry], {written: (written, self.fprime)})

        assert found == {"src/a.cpp"}, f"flight returned {found!r}"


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
        """Make the entry whose arguments the header's unit is preprocessed under, as a recorded compile writes them.

        Returns:
            An entry whose directory is the case's, whose source `a.cpp` does not preprocess, and whose arguments add
            `inc` to the include path, name the standard, write a dependency file and an object, and compile.
        """
        source = self.root / "a.cpp"
        source.write_text('#include "absent_for_a.hpp"\n', encoding="utf-8")
        return Entry(
            self.root,
            source,
            (
                COMPILER,
                "-std=c++17",
                "-I",
                str(self.root / "inc"),
                "-I",
                str(self.root),
                "-MD",
                "-MF",
                str(self.root / "a.d"),
                "-o",
                str(self.root / "a.o"),
                "-c",
                str(source),
            ),
        )

    def test_a_headers_one_line_unit_gives_its_dependency_list(self) -> None:
        """A header including another gives a list naming both, and writes no object."""
        (self.root / "inc" / "b.hpp").write_text("#define B 1\n", encoding="utf-8")
        header = self.root / "a.hpp"
        header.write_text('#include "b.hpp"\n', encoding="utf-8")

        found = deps.header(header, self.host())

        assert found is not None, "a header that preprocesses gave None"
        names = {Path(path).name for path in found}
        assert {"a.hpp", "b.hpp"} <= names, f"header returned {found!r}"
        assert not (self.root / "a.o").exists(), "the header's unit wrote the entry's object"

    def test_a_header_whose_preprocess_exits_non_zero_gives_none(self) -> None:
        """A header including a file no search path holds does not preprocess, so it has no list."""
        header = self.root / "a.hpp"
        header.write_text('#include "absent.hpp"\n', encoding="utf-8")

        found = deps.header(header, self.host())

        assert found is None, f"header returned {found!r}"


class TestLists:
    """`lists(entries)` over the pinned compiler: each entry preprocessed in its directory for its dependency list."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Keep the case's temporary directory, where each source is written, and the entries' directory under it.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.root = tmp_path
        self.build = tmp_path / "build"
        (self.build / "inc").mkdir(parents=True)

    def entry(self, source: Path, *flags: str) -> Entry:
        """Make the entry that compiles a source, as a recorded compile writes it.

        Args:
            source: The source the entry compiles.
            *flags: Arguments placed before the object and the source.

        Returns:
            An entry whose directory is `build`, whose arguments name the standard, leave out the compiler's predefined
            header so a list holds only what a case writes, then the flags, an object and `-c` and the source.
        """
        return Entry(
            self.build,
            source,
            (COMPILER, "-std=c++17", "-ffreestanding", *flags, "-o", str(self.root / "a.o"), "-c", str(source)),
        )

    def test_an_entry_is_preprocessed_in_its_directory_for_its_source_and_headers_and_writes_no_object(self) -> None:
        """A relative `-I inc` resolves only from the entry's directory, and the entry's own object is not written."""
        (self.build / "inc" / "b.hpp").write_text("#define B 1\n", encoding="utf-8")
        source = self.root / "a.cpp"
        source.write_text('#include "b.hpp"\n', encoding="utf-8")

        found = deps.lists([self.entry(source, "-I", "inc")])

        assert found == {source: (source, Path("inc/b.hpp"))}, f"lists returned {found!r}"
        assert not (self.root / "a.o").exists(), "the entry's own object was written"

    def test_a_source_two_entries_compile_keeps_the_first_entrys_list(self) -> None:
        """Two entries for one source differ by a `-D` that selects different headers: the mapping holds the first's."""
        (self.root / "first.hpp").write_text("#define FIRST 1\n", encoding="utf-8")
        (self.root / "second.hpp").write_text("#define SECOND 1\n", encoding="utf-8")
        source = self.root / "a.cpp"
        source.write_text('#ifdef PICK\n#include "first.hpp"\n#else\n#include "second.hpp"\n#endif\n', encoding="utf-8")

        found = deps.lists([self.entry(source, "-DPICK"), self.entry(source)])

        assert found == {source: (source, self.root / "first.hpp")}, f"lists returned {found!r}"

    def test_an_entry_whose_preprocess_fails_leaves_its_source_out_beside_one_that_does_not(self) -> None:
        """A source including a file no search path holds is not in the mapping, and the entry beside it is."""
        bad = self.root / "bad.cpp"
        bad.write_text('#include "absent.hpp"\n', encoding="utf-8")
        good = self.root / "good.cpp"
        good.write_text("int good();\n", encoding="utf-8")

        found = deps.lists([self.entry(bad), self.entry(good)])

        assert found == {good: (good,)}, f"lists returned {found!r}"
