"""Specifies which tracked files are C or C++ sources and headers, by GCC's 17 suffixes matched as GCC matches them."""

import fnmatch
from pathlib import Path

import pytest

from wise_ci._testing.repo import FixtureRepo, Untracked
from wise_ci.cpp import file_set

SOURCE_SUFFIXES = [".c", ".cc", ".cp", ".cxx", ".cpp", ".CPP", ".c++", ".C"]
HEADER_SUFFIXES = [".h", ".hh", ".H", ".hp", ".hxx", ".hpp", ".HPP", ".h++", ".tcc"]


class TestFileSet:
    """`sources`, `headers` and `TEST_NAMES` over a committed fixture repository holding the files a case writes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the committed fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    @pytest.mark.parametrize("suffix", SOURCE_SUFFIXES)
    def test_a_tracked_file_of_each_source_suffix_is_a_source(self, suffix: str) -> None:
        """Each of GCC's eight source suffixes, `.C` and `.c++` included, puts a tracked file in `sources`.

        Args:
            suffix: The source suffix.
        """
        name = f"src/x{suffix}"
        self.repo.seed({name: "int main() { return 0; }\n"})

        found = file_set.sources(self.repo.root)

        assert name in found, f"{name} was absent from sources {found}"

    @pytest.mark.parametrize("suffix", HEADER_SUFFIXES)
    def test_a_tracked_file_of_each_header_suffix_is_a_header(self, suffix: str) -> None:
        """Each of the nine header suffixes, `.hp` and `.tcc` included, puts a tracked file in `headers`.

        Args:
            suffix: The header suffix.
        """
        name = f"include/x{suffix}"
        self.repo.seed({name: "int f();\n"})

        found = file_set.headers(self.repo.root)

        assert name in found, f"{name} was absent from headers {found}"

    @pytest.mark.parametrize("suffix", [".CC", ".CXX", ".Hpp", ".inl", ".txt"])
    def test_a_suffix_gcc_does_not_read_as_c_or_c_plus_plus_is_in_neither_set(self, suffix: str) -> None:
        """The match is case-sensitive as GCC's is, and `.inl` and `.txt` are no C or C++ file.

        Args:
            suffix: The suffix that is neither a source nor a header.
        """
        name = f"src/x{suffix}"
        self.repo.seed({name: "int f();\n"})

        found = {
            "sources": set(file_set.sources(self.repo.root)),
            "headers": set(file_set.headers(self.repo.root)),
            "file_set": set(file_set.file_set(self.repo.root)),
        }

        assert [part for part, paths in found.items() if name in paths] == [], f"{name} was found in {found}"

    @pytest.mark.parametrize("name", ["src/x.cpp", "include/x.hpp"])
    def test_an_untracked_file_is_left_out(self, name: str) -> None:
        """An untracked source or header is in no set, however the working tree holds it.

        Args:
            name: The untracked file's path.
        """
        self.repo.seed({name: Untracked("int f();\n")})

        found = {
            "sources": set(file_set.sources(self.repo.root)),
            "headers": set(file_set.headers(self.repo.root)),
            "file_set": set(file_set.file_set(self.repo.root)),
        }

        assert [part for part, paths in found.items() if name in paths] == [], f"{name} was found in {found}"


class TestTestNames:
    """`TEST_NAMES`: the `*_test<suffix>` of each source suffix, read as `fnmatch` patterns."""

    @pytest.mark.parametrize("name", ["x_test.C", "x_test.c++"])
    def test_a_test_postfix_of_a_source_suffix_matches_whatever_its_case_or_spelling(self, name: str) -> None:
        """`x_test.C` and `x_test.c++` match, the suffixes being the source suffixes themselves.

        Args:
            name: The file's name.
        """
        assert any(fnmatch.fnmatchcase(name, pattern) for pattern in file_set.TEST_NAMES), (
            f"{name} matched none of {file_set.TEST_NAMES}"
        )

    def test_a_header_suffix_is_no_test_postfix(self) -> None:
        """`x_test.h` matches none, a header suffix being no test postfix."""
        assert not any(fnmatch.fnmatchcase("x_test.h", pattern) for pattern in file_set.TEST_NAMES), (
            f"x_test.h matched one of {file_set.TEST_NAMES}"
        )
