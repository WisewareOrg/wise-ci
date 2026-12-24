"""Specifies the reading of clang-tidy's output and of the compiler's search list, over documents captured from them."""

from pathlib import Path

import pytest

from wise_ci.cpp import tidy

CAPTURES = Path(__file__).resolve().parent.parent / "_testing" / "captures" / "cpp"
STORE = "/nix/store/vcl03wprz13z197xl5bjsyi575bglqxg-gcc-16.2.0"
FRAMEWORK = (
    "#include <...> search starts here:\n /usr/include\n /System/Library/Frameworks (framework directory)\n"
    "End of search list.\n"
)


class TestSearchList:
    """`search_list(output)`: the directories a compiler searches for `<...>` includes, from its `-v` standard error."""

    def test_the_directories_between_the_two_markers_of_a_capture_are_given_in_order(self) -> None:
        """GCC's own `-E -x c++ -v /dev/null` output gives the directories listed between its markers."""
        output = (CAPTURES / "gxx-search-list.txt").read_text(encoding="utf-8")

        found = tidy.search_list(output)

        assert found == (
            Path(f"{STORE}/include/c++/16.2.0"),
            Path(f"{STORE}/include/c++/16.2.0/x86_64-unknown-linux-gnu"),
            Path(f"{STORE}/include/c++/16.2.0/backward"),
            Path(f"{STORE}/lib/gcc/x86_64-unknown-linux-gnu/16.2.0/include"),
            Path(f"{STORE}/include"),
            Path(f"{STORE}/lib/gcc/x86_64-unknown-linux-gnu/16.2.0/include-fixed"),
            Path("/nix/store/s6ggsikd0cy3qn71wymac3lfd5mxab5f-glibc-2.44-79-dev/include"),
        ), f"search_list returned {found!r}"

    def test_a_framework_directory_loses_its_suffix(self) -> None:
        """` (framework directory)` is dropped from a line, and each line is stripped."""
        found = tidy.search_list(FRAMEWORK)

        assert found == (Path("/usr/include"), Path("/System/Library/Frameworks")), f"search_list returned {found!r}"

    @pytest.mark.parametrize(
        "output", [pytest.param("", id="empty"), pytest.param("gcc: error: no input\n", id="none")]
    )
    def test_output_with_no_markers_gives_none(self, output: str) -> None:
        """Output that holds neither marker lists no directory.

        Args:
            output: The compiler's standard error.
        """
        found = tidy.search_list(output)

        assert found == (), f"search_list returned {found!r}"


class TestRead:
    """`read(output)`: clang-tidy's warnings, its `error:` lines and the lines it reports a configuration error by."""

    def read(self, name: str) -> tidy.Tidy:
        """Read one captured output.

        Args:
            name: The capture's file name.

        Returns:
            What `read` returned.
        """
        return tidy.read((CAPTURES / name).read_text(encoding="utf-8"))

    def test_a_warning_line_gives_its_tidywarning_whole(self) -> None:
        """`b.cpp:2:19: warning: use nullptr [modernize-use-nullptr]` is a warning with each of its five fields."""
        found = self.read("tidy-warning.txt")

        assert found.warnings == (tidy.TidyWarning("b.cpp", 2, 19, "use nullptr", "modernize-use-nullptr"),), (
            f"read returned {found!r}"
        )
        assert found.errors == () and found.config_errors == (), f"read returned {found!r}"

    def test_an_error_line_is_one_of_the_errors(self) -> None:
        """A front-end error is kept, as the line, beside the warning of the same run."""
        found = self.read("tidy-error.txt")

        assert found.errors == (
            "a.cpp:5:19: error: use of undeclared identifier 'missing_symbol' [clang-diagnostic-error]",
        ), f"read returned {found!r}"
        assert [warning.check for warning in found.warnings] == ["modernize-use-nullptr"], f"read returned {found!r}"

    def test_a_line_ending_in_clang_tidy_config_is_a_configuration_error(self) -> None:
        """A malformed custom matcher is reported by a line ending `[clang-tidy-config]`, which is kept whole."""
        found = self.read("tidy-config.txt")

        assert found.config_errors == ("1:9: Matcher not found: hasTypeee in 'bare-float' [clang-tidy-config]",), (
            f"read returned {found!r}"
        )

    def test_a_suppressed_line_is_ignored(self) -> None:
        """`Suppressed 1 warnings (1 with check filters).` is no warning and no error."""
        found = self.read("tidy-warning.txt")

        assert len(found.warnings) == 1 and found.errors == (), f"read returned {found!r}"
