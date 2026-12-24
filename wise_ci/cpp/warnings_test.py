"""Specifies the compile database's reading, the recompile's arguments and GCC's SARIF, as `warnings` uses them."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from wise_ci.cpp import warnings
from wise_ci.cpp.warnings import Diagnostic, Entry

CAPTURES = Path(__file__).resolve().parent.parent / "_testing" / "captures" / "cpp"
SET = [
    "-Wall",
    "-Wextra",
    "-Wpedantic",
    "-Wconversion",
    "-Wfloat-equal",
    "-Wduplicated-cond",
    "-Wduplicated-branches",
    "-Wlogical-op",
    "-Wvla",
]
LOCATIONLESS_MESSAGE = "command-line option '[-fno-rtti](https://gcc.gnu.org/onlinedocs/gcc-15.2.0/gcc/C_002b_002b-Dialect-Options.html#index-fno-rtti)' is valid for C++/D/ObjC++ but not for C"
FLIGHT = ["-Wold-style-cast", "-Wsuggest-override", "-Wnon-virtual-dtor", "-fno-exceptions", "-fno-rtti"]
SARIF_OPTION = "-fdiagnostics-add-output=sarif:file="


class TestEntries:
    """`entries(database)`: a JSON Compilation Database read as the format defines it."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Keep the case's temporary directory, where each database is written.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.directory = tmp_path

    def database(self, text: str) -> Path:
        """Write a database.

        Args:
            text: Its text.

        Returns:
            Its path.
        """
        path = self.directory / "compile_commands.json"
        path.write_text(text, encoding="utf-8")
        return path

    def test_an_arguments_list_is_read_as_given(self) -> None:
        """An entry's `arguments` are its argument vector, the compiler first."""
        path = self.database(
            json.dumps([{"directory": "/b", "file": "/b/a.cpp", "arguments": ["g++", "-c", "/b/a.cpp", "-o", "a.o"]}])
        )

        found = warnings.entries(path)

        assert found == (Entry(Path("/b"), Path("/b/a.cpp"), ("g++", "-c", "/b/a.cpp", "-o", "a.o")),), (
            f"entries returned {found!r}"
        )

    def test_a_command_string_is_split_under_posix_rules_keeping_a_quoted_space(self) -> None:
        """`command` is split as a shell would, so `-DNAME="a b"` is one argument."""
        path = self.database(
            json.dumps([{"directory": "/b", "file": "/b/a.cpp", "command": 'g++ -DNAME="a b" -c /b/a.cpp'}])
        )

        found = warnings.entries(path)

        assert found[0].arguments == ("g++", "-DNAME=a b", "-c", "/b/a.cpp"), f"entries returned {found!r}"

    def test_a_relative_file_is_resolved_against_the_entrys_directory(self) -> None:
        """`src/a.cpp` in directory `/b` is `/b/src/a.cpp`."""
        path = self.database(json.dumps([{"directory": "/b", "file": "src/a.cpp", "arguments": ["g++", "-c"]}]))

        found = warnings.entries(path)

        assert found[0].file == Path("/b/src/a.cpp"), f"entries returned {found!r}"

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param(None, id="a-missing-file"),
            pytest.param("this is not json", id="text-that-is-not-json"),
            pytest.param('{"directory": "/b"}', id="a-json-object"),
            pytest.param('[{"directory": "/b"}]', id="an-entry-with-no-file"),
        ],
    )
    def test_a_database_that_cannot_be_read_raises_databaseerror_naming_its_path(self, text: str | None) -> None:
        """A missing file, text that is not JSON, a JSON object and an entry with no file each raise `DatabaseError`.

        Args:
            text: The database's text, or None for no file.
        """
        path = self.directory / "compile_commands.json" if text is None else self.database(text)

        with pytest.raises(warnings.DatabaseError) as raised:
            warnings.entries(path)

        assert Path(raised.value.path) == path, f"raised {raised.value!r}"
        assert raised.value.cause, f"the cause was empty: {raised.value!r}"


class TestNamesStd:
    """`names_std(entry)`: whether an entry's arguments name a language version."""

    @pytest.mark.parametrize(
        ("arguments", "expected"),
        [
            pytest.param(("g++", "-std=c++17", "-c"), True, id="a-standard"),
            pytest.param(("gcc", "-std=gnu11", "-c"), True, id="a-gnu-standard"),
            pytest.param(("g++", "-c", "-O2"), False, id="none"),
        ],
    )
    def test_an_entry_names_a_standard_by_a_std_option(self, arguments: tuple[str, ...], expected: bool) -> None:
        """A `-std=` argument names the language version; an entry without one names none.

        Args:
            arguments: The entry's arguments.
            expected: What `names_std` returns.
        """
        found = warnings.names_std(Entry(Path("/b"), Path("/b/a.cpp"), arguments))

        assert found is expected, f"names_std returned {found!r}"


class TestArgv:
    """`argv(entry, output, sarif, deps, tracked, flight)`: the recorded arguments rewritten as the recompile runs them.

    Attributes:
        OUTPUT: The object file the recompile writes.
        SARIF: The SARIF file the recompile writes.
        DEPS: The dependency file the recompile writes.
    """

    OUTPUT = Path("/t/out.o")
    SARIF = Path("/t/out.sarif")
    DEPS = Path("/t/out.d")

    def argv(self, arguments: tuple[str, ...], *, tracked: tuple[str, ...] = (), flight: bool = False) -> list[str]:
        """Rewrite one entry's arguments.

        Args:
            arguments: The entry's recorded arguments.
            tracked: The directories that hold a tracked file.
            flight: Whether the entry is flight code.

        Returns:
            The recompile's argument vector.
        """
        entry = Entry(Path("/b"), Path("/b/a.cpp"), arguments)
        return warnings.argv(entry, self.OUTPUT, self.SARIF, self.DEPS, [Path(path) for path in tracked], flight)

    def test_the_output_option_points_at_the_output(self) -> None:
        """`-o a.o` becomes `-o <output>`, in the place it was."""
        found = self.argv(("g++", "-c", "a.cpp", "-o", "a.o"))

        assert found[found.index("-o") + 1] == str(self.OUTPUT), f"argv returned {found}"
        assert "a.o" not in found, f"argv returned {found}"

    def test_a_dependency_file_option_and_its_argument_are_removed(self) -> None:
        """`-MF x.d` is removed with its argument; the added `-MF` names the temporary dependency file."""
        found = self.argv(("g++", "-MD", "-MF", "build/x.d", "-c", "a.cpp"))

        assert "build/x.d" not in found, f"argv returned {found}"
        assert found[found.index("-MF") + 1] == str(self.DEPS), f"argv returned {found}"
        assert found.count("-MF") == 1, f"argv returned {found}"

    def test_a_recorded_error_setting_is_removed(self) -> None:
        """`-Werror` is removed and no `-Werror` is appended."""
        found = self.argv(("g++", "-Werror", "-c", "a.cpp"))

        assert "-Werror" not in found, f"argv returned {found}"

    def test_a_named_error_setting_becomes_the_warning_it_names(self) -> None:
        """`-Werror=conversion` enables what it named without promoting it: it becomes `-Wconversion`."""
        found = self.argv(("g++", "-Werror=conversion", "-c", "a.cpp"))

        assert "-Werror=conversion" not in found, f"argv returned {found}"
        assert found.count("-Wconversion") >= 2, f"the recorded option did not become -Wconversion: {found}"

    @pytest.mark.parametrize("option", ["-w", "-Wno-conversion", "-Wno-error", "-Wno-error=x"])
    def test_an_option_that_turns_a_warning_off_is_removed(self, option: str) -> None:
        """`-w`, `-Wno-<name>` and `-Wno-error[=…]` are removed, for GCC lets a specific option beat a group.

        Args:
            option: The recorded option.
        """
        found = self.argv(("g++", option, "-c", "a.cpp"))

        assert option not in found, f"argv returned {found}"

    def test_the_standards_set_is_appended_in_order_with_no_werror(self) -> None:
        """The nine options follow the recorded arguments in cpp.md's order, `-Wpedantic` among them."""
        found = self.argv(("g++", "-std=c++17", "-c", "a.cpp"))

        start = found.index("-Wall")
        assert found[start : start + len(SET)] == SET, f"argv returned {found}"
        assert not any(argument.startswith("-Werror") for argument in found), f"argv returned {found}"

    def test_the_sarif_option_is_added(self) -> None:
        """GCC is asked to write SARIF to the given file."""
        found = self.argv(("g++", "-c", "a.cpp"))

        assert f"{SARIF_OPTION}{self.SARIF}" in found, f"argv returned {found}"

    def test_every_other_argument_is_kept_in_order(self) -> None:
        """Arguments the rewrite does not name keep their place and order."""
        found = self.argv(("g++", "-std=c++17", "-I", "inc", "-DX=1", "-Wno-conversion", "-c", "a.cpp"))

        kept = [
            argument for argument in found if argument in {"g++", "-std=c++17", "-I", "inc", "-DX=1", "-c", "a.cpp"}
        ]
        assert kept == ["g++", "-std=c++17", "-I", "inc", "-DX=1", "-c", "a.cpp"], f"argv returned {found}"

    def test_the_whole_vector_keeps_the_arguments_then_the_set_then_the_sarif_option_then_the_dependency_file(
        self,
    ) -> None:
        """With `-o a.o` recorded: its argument is replaced where it stood, and `-Werror=conversion` where it stood."""
        found = self.argv(
            (
                "g++", "-std=c++17", "-I", "inc", "-DX=1", "-Werror=conversion", "-Wno-error",
                "-MF", "build/x.d", "-c", "a.cpp", "-o", "a.o",
            )
        )  # fmt: skip

        assert found == [
            "g++", "-std=c++17", "-I", "inc", "-DX=1", "-Wconversion", "-c", "a.cpp", "-o", str(self.OUTPUT),
            *SET, f"{SARIF_OPTION}{self.SARIF}", "-MD", "-MF", str(self.DEPS),
        ], f"argv returned {found}"  # fmt: skip

    def test_the_whole_vector_of_a_flight_entry_with_no_output_option_ends_with_the_output(self) -> None:
        """With no `-o` recorded: the set, the flight flags, the SARIF option, the dependency file, then `-o <output>`."""
        found = self.argv(("g++", "-std=c++14", "-c", "a.cpp"), flight=True)

        assert found == [
            "g++", "-std=c++14", "-c", "a.cpp",
            *SET, *FLIGHT, f"{SARIF_OPTION}{self.SARIF}", "-MD", "-MF", str(self.DEPS), "-o", str(self.OUTPUT),
        ], f"argv returned {found}"  # fmt: skip

    @pytest.mark.parametrize(
        ("argument", "expected"),
        [
            pytest.param(("-isystem", "/b/inc"), ["-I", "/b/inc"], id="isystem-on-a-tracked-directory"),
            pytest.param(("-idirafter", "/b/inc"), ["-I", "/b/inc"], id="idirafter-on-a-tracked-directory"),
            pytest.param(("-isystem", "/usr/include"), ["-isystem", "/usr/include"], id="isystem-elsewhere-is-kept"),
            pytest.param(("-isystem/b/inc",), ["-I", "/b/inc"], id="joined-isystem-on-a-tracked-directory"),
            pytest.param(("-idirafter/b/inc",), ["-I", "/b/inc"], id="joined-idirafter-on-a-tracked-directory"),
            pytest.param(("-isystem=/b/inc",), ["-isystem=/b/inc"], id="isystem-of-the-sysroot-is-left-as-written"),
        ],
    )
    def test_an_include_directory_holding_a_tracked_file_is_no_system_directory(
        self, argument: tuple[str, ...], expected: list[str]
    ) -> None:
        """`-isystem` and `-idirafter` on a tracked directory silence its headers, so they become `-I`.

        Args:
            argument: The recorded include option, separate or joined.
            expected: What it becomes among the arguments.
        """
        found = self.argv(("g++", *argument, "-c", "a.cpp"), tracked=("/b/inc",))

        start = found.index(expected[0])
        assert found[start : start + len(expected)] == expected, f"argv returned {found}"

    def test_a_dependency_file_is_written_with_md_and_mf(self) -> None:
        """`-MD -MF <deps>` is added, so each recompile writes its dependency list."""
        found = self.argv(("g++", "-c", "a.cpp"))

        index = found.index("-MD")
        assert found[index : index + 3] == ["-MD", "-MF", str(self.DEPS)], f"argv returned {found}"

    def test_flight_code_gets_four_more_flags_after_the_set_in_order(self) -> None:
        """A flight entry appends `-Wold-style-cast`, `-Wsuggest-override`, `-Wnon-virtual-dtor`, `-fno-exceptions`, `-fno-rtti`."""
        found = self.argv(("g++", "-c", "a.cpp"), flight=True)

        start = found.index("-Wold-style-cast")
        assert found[start : start + len(FLIGHT)] == FLIGHT, f"argv returned {found}"
        assert start > found.index("-Wvla"), f"the flight flags came before the set: {found}"

    def test_code_that_is_not_flight_gets_none_of_them(self) -> None:
        """A non-flight entry's arguments hold none of the flight flags."""
        found = self.argv(("g++", "-c", "a.cpp"), flight=False)

        assert not set(FLIGHT) & set(found), f"argv returned {found}"


class TestResults:
    """`results(sarif)`: GCC's SARIF read as one `Diagnostic` per result."""

    def test_a_result_located_in_an_included_header_gives_the_headers_path_resolved_against_the_compile(self) -> None:
        """A `uri` relative to `originalUriBaseIds[PWD]` is the header's path under that directory, not the entry's."""
        found = warnings.results(CAPTURES / "gcc-header-warning.sarif")

        assert found == (
            Diagnostic(
                "/seed/inc/h.hpp",
                1,
                "-Wconversion",
                "warning",
                "conversion from ‘long int’ to ‘int’ may change value",
            ),
        ), f"results returned {found!r}"

    def test_an_error_whose_uri_is_absolute_with_no_base_gives_that_path(self) -> None:
        """An `error` result's absolute `uri` is the path as written; its `ruleId` is `error`, the option as written."""
        found = warnings.results(CAPTURES / "gcc-absolute-error.sarif")

        assert found == (
            Diagnostic("/seed/err.cpp", 1, "error", "error", "‘missing’ was not declared in this scope"),
        ), f"results returned {found!r}"

    def test_a_result_with_no_location_gives_one_diagnostic_with_no_path_or_line(self) -> None:
        """GCC 15.2's report of `-fno-rtti` given to a C file has one result with `locations` empty and `ruleId` `warning`.

        The capture is the pinned `conda-gxx` 15.2.0's `gcc -fdiagnostics-add-output=sarif:file=a.sarif -fno-rtti -c a.c`
        over `int main(void) { return 0; }`, its scratch directory written `/seed` and its toolchain `/toolchain`.
        """
        found = warnings.results(CAPTURES / "gcc-locationless-warning.sarif")

        assert found == (Diagnostic(None, None, "warning", "warning", LOCATIONLESS_MESSAGE),), (
            f"results returned {found!r}"
        )

    def variant(self, tmp_path: Path, name: str, edit: Callable[[dict[str, Any]], None]) -> Path:
        """Write a copy of a captured report with one result edited.

        Args:
            tmp_path: The case's temporary directory.
            name: The capture's file name.
            edit: Changes the report's first result.

        Returns:
            The copy's path.
        """
        report = json.loads((CAPTURES / name).read_text(encoding="utf-8"))
        edit(report["runs"][0]["results"][0])
        path = tmp_path / "out.sarif"
        path.write_text(json.dumps(report), encoding="utf-8")
        return path

    def test_a_percent_encoded_uri_gives_the_decoded_path(self, tmp_path: Path) -> None:
        """`inc/a%20b.hpp` under the `PWD` base `file:///seed/` is `/seed/inc/a b.hpp`.

        Args:
            tmp_path: The case's temporary directory.
        """

        def encode(result: dict[str, Any]) -> None:
            """Percent-encode the one space of the result's location.

            Args:
                result: The SARIF result to change.
            """
            result["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] = "inc/a%20b.hpp"

        found = warnings.results(self.variant(tmp_path, "gcc-header-warning.sarif", encode))

        assert found is not None and [diagnostic.path for diagnostic in found] == ["/seed/inc/a b.hpp"], (
            f"results returned {found!r}"
        )

    def test_a_result_with_no_rule_id_gives_an_empty_option(self, tmp_path: Path) -> None:
        """A result carrying no `ruleId` is a `Diagnostic` whose `option` is `""`.

        Args:
            tmp_path: The case's temporary directory.
        """

        def drop(result: dict[str, Any]) -> None:
            """Remove the result's rule ID.

            Args:
                result: The SARIF result to change.
            """
            del result["ruleId"]

        found = warnings.results(self.variant(tmp_path, "gcc-absolute-error.sarif", drop))

        assert found == (Diagnostic("/seed/err.cpp", 1, "", "error", "‘missing’ was not declared in this scope"),), (
            f"results returned {found!r}"
        )

    @pytest.mark.parametrize(
        "text",
        [pytest.param(None, id="a-missing-file"), pytest.param("this is not json", id="text-that-does-not-parse")],
    )
    def test_a_missing_file_and_text_that_does_not_parse_give_none(self, tmp_path: Path, text: str | None) -> None:
        """A report that is not there, or not JSON, has no diagnostics.

        Args:
            tmp_path: The case's temporary directory.
            text: The file's text, or None for no file.
        """
        path = tmp_path / "out.sarif"
        if text is not None:
            path.write_text(text, encoding="utf-8")

        found = warnings.results(path)

        assert found is None, f"results returned {found!r}"
