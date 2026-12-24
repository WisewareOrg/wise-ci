"""Specifies `cpp_coverage`: every line and branch of a project's product code is reached by a passing, unskipped test.

The parts run in the order `locations`, `tests`, `skips`, `system tier`, `reach`, each under a `cpp_coverage: <name>`
header. A clean part prints nothing. The measured run is the repository's `[cpp] test`, which builds with `--coverage`
and runs every tier but the system tier; test code is told by name, so a file a path word names test code is outside
the population. One launch holds the reach seeds, each in its own file; a row that changes the command, the
declarations or the tracked set has its own launch. The reach seeds are asserted by whole printed line, as
`_coverage.describe` prints them, and gcovr's, gcov's and cppcheck's own numbers are those measured at the pins.
"""

import errno
import json
import os
import re
import shlex
import subprocess
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import cast

import pytest

from wise_ci import _junit, _testing
from wise_ci._runner import Verdict
from wise_ci._testing import compiler, cpp_project, wiring
from wise_ci._testing.repo import FixtureRepo, Run, render_toml
from wise_ci.cpp_coverage import check, fixtures

CHECK = "cpp_coverage"
PARTS = ("locations", "tests", "skips", "sanitizers", "system tier", "reach")
GROUND = cpp_project.DIRECTORY
CMAKE = f"{GROUND}/CMakeLists.txt"
REACH = f"{GROUND}/reach"
MOCK = f"{GROUND}/fsw/mock/actuator"
RUNNER_ENVIRONMENT = {"GITHUB_TOKEN": "the-runners-value"}
ABSENT = "absent from the coverage report (not built or not loaded in the measured run)"
BARE_ANSWER = "no-such-readelf-on-any-path"
NOT_READ = "not read: the measured run failed"
NOT_XML = "this is not a JUnit report\n"
PASSING_REPORT = '<testsuite name="s"><testcase name="t" classname="c"/></testsuite>\n'
BUILD_AND_TEST = ["sh", "-c", "cmake --build cppsrc/build && cd cppsrc/build && ctest --output-junit junit.xml"]
EXCLUDING_MONTECARLO = [
    "sh",
    "-c",
    "cmake --build cppsrc/build && cd cppsrc/build && ctest -LE montecarlo --output-junit junit.xml",
]
OVERFLOW_TEST = f"{GROUND}/test/overflow_test.cpp"
SHIFT_TEST = f"{GROUND}/test/shift_test.cpp"
RUNTIME_ERROR = "runtime error: shift exponent 40 is too large for 32-bit type 'int'"
FAILED_RUN = "failed: [cpp] test exited "
OWN_RECIPE = {"ASAN_OPTIONS": "detect_leaks=0:new_delete_type_mismatch=0"}


def lines(*rows: str) -> str:
    """Join rows into a file's text, one line per row, ending with a newline.

    Args:
        *rows: The file's lines.

    Returns:
        The file's text.
    """
    return "\n".join(rows) + "\n"


def at(text: str, needle: str) -> int:
    """Find the 1-based number of the first line of a text that holds a needle.

    Args:
        text: The text.
        needle: What the line holds.

    Returns:
        The line number.
    """
    for number, line in enumerate(text.splitlines(), start=1):
        if needle in line:
            return number
    raise AssertionError(f"no line of the text holds {needle!r}")


def guarded(guard: str, *rows: str) -> str:
    """Write a header of one include guard.

    Args:
        guard: The include guard's name.
        *rows: The lines inside the guard.

    Returns:
        The file's text.
    """
    return lines(f"#ifndef {guard}", f"#define {guard}", "", *rows, "", "#endif")


def section_lines(run: Run, part: str) -> list[str]:
    """Read one part's lines.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        The lines the part printed, none for a part that printed nothing or has no header.
    """
    return _testing.sections(run.output, CHECK).get(part, "").strip("\n").splitlines()


def named(run: Run, path: str, part: str = "reach") -> list[str]:
    """Pick the lines of a part that begin with a file's path.

    Args:
        run: The run.
        path: The file's repository path.
        part: The part's name.

    Returns:
        The lines, in the order printed.
    """
    return [line for line in section_lines(run, part) if line.startswith(f"{path}:")]


def cmake(*extra: str) -> dict[str, str]:
    """Write the valid project's `CMakeLists.txt` with more lines after it.

    Args:
        *extra: The lines to add.

    Returns:
        The file, by path.
    """
    return {CMAKE: cpp_project.FILES[CMAKE] + "".join(f"{row}\n" for row in extra)}


LINES = lines(
    "int reachedLine(int value) {",
    "    return value + 1;",
    "}",
    "",
    "int unreachedLine(int value) {",
    "    return value + 2;",
    "}",
)
BRANCHES = lines("int branchTaken(int value) {", "    return value > 0 ? 1 : 2;", "}")
PARTIAL = guarded(
    "REACH_PARTIAL_HPP",
    "inline int partial(int value) {",
    "    if (value > 100) {",
    "        return 0;",
    "    }",
    "    return value;",
    "}",
)
UNUSED = guarded("REACH_UNUSED_HPP", "inline int unusedInline() {", "    return 9;", "}")
ORPHAN = guarded("REACH_ORPHAN_HPP", "inline int orphanInline() {", "    return 7;", "}")
SUPPORT = guarded("REACH_SUPPORT_HPP", "inline int supportInline() {", "    return 8;", "}")
DECLARATIONS = guarded(
    "REACH_DECLARATIONS_HPP",
    "enum class Mode { ON, OFF };",
    "",
    "struct Pair {",
    "    int first;",
    "    int second;",
    "};",
    "",
    "int declared(int value);",
)
TEMPLATES = guarded("REACH_TEMPLATES_HPP", "template <typename T>", "T neverUsed(T value) {", "    return value;", "}")
USER = lines(
    '#include "Declarations.hpp"',
    '#include "Partial.hpp"',
    '#include "Templates.hpp"',
    '#include "Unused.hpp"',
    "",
    "int userValue() {",
    "    return partial(5);",
    "}",
)
REACH_TEST = lines(
    "int reachedLine(int value);",
    "int branchTaken(int value);",
    "int userValue();",
    "",
    "int main() {",
    "    const bool reached = reachedLine(1) == 2 && branchTaken(1) == 1 && userValue() == 5;",
    "    return reached ? 0 : 1;",
    "}",
)
ONLY_TESTS = lines('#include "Support.hpp"', "", "int main() {", "    return 0;", "}")
NULL_TEST = lines("int main() {", "    int* pointer = nullptr;", "    return *pointer;", "}")
NO_COVERAGE = lines("int noCoverage() {", "    return 6;", "}")
NO_COVERAGE_CMAKE = 'set(CMAKE_CXX_FLAGS "-O0")\nadd_library(nocoverage nocoverage.cpp)\n'
NEVER_BUILT = lines("int neverBuilt() {", "    return 4;", "}")
MOCK_SOURCE = lines(
    '#include "Actuator.hpp"', '#include "Template.hpp"', "", "int actuatorIdle() {", "    return 1;", "}"
)
MOCK_HEADER = guarded("MOCK_ACTUATOR_HPP", "inline int actuate(int value) {", "    return value * 2;", "}")
MOCK_TEMPLATE = guarded(
    "MOCK_TEMPLATE_HPP", "template <typename T>", "T unusedMock(T value) {", "    return value;", "}"
)
REACH_CMAKE = (
    'file(WRITE ${CMAKE_BINARY_DIR}/gen/generated.cpp "int generatedIdle() {\\n    return 5;\\n}\\n")',
    "add_library(generated STATIC ${CMAKE_BINARY_DIR}/gen/generated.cpp)",
    "add_library(reachseeds reach/lines.cpp reach/branches.cpp reach/user.cpp)",
    "add_subdirectory(reach/nocoverage)",
    "add_executable(reach_test reach/reach_test.cpp)",
    "target_link_libraries(reach_test reachseeds)",
    "add_test(NAME reach_test COMMAND reach_test)",
    "add_executable(only_tests_test reach/only_tests_test.cpp)",
    "add_test(NAME only_tests_test COMMAND only_tests_test)",
    "add_executable(null_test reach/null_test.cpp)",
    "add_library(mockseeds fsw/mock/actuator/Actuator.cpp)",
)
REACH_FILES = {
    f"{REACH}/lines.cpp": LINES,
    f"{REACH}/branches.cpp": BRANCHES,
    f"{REACH}/Partial.hpp": PARTIAL,
    f"{REACH}/Unused.hpp": UNUSED,
    f"{REACH}/Orphan.hpp": ORPHAN,
    f"{REACH}/Support.hpp": SUPPORT,
    f"{REACH}/Declarations.hpp": DECLARATIONS,
    f"{REACH}/Templates.hpp": TEMPLATES,
    f"{REACH}/user.cpp": USER,
    f"{REACH}/reach_test.cpp": REACH_TEST,
    f"{REACH}/only_tests_test.cpp": ONLY_TESTS,
    f"{REACH}/null_test.cpp": NULL_TEST,
    f"{REACH}/nocoverage/nocoverage.cpp": NO_COVERAGE,
    f"{REACH}/nocoverage/CMakeLists.txt": NO_COVERAGE_CMAKE,
    f"{REACH}/never_built.cpp": NEVER_BUILT,
    f"{MOCK}/Actuator.cpp": MOCK_SOURCE,
    f"{MOCK}/Actuator.hpp": MOCK_HEADER,
    f"{MOCK}/Template.hpp": MOCK_TEMPLATE,
    **cmake(*REACH_CMAKE),
}
OVERFLOW_TEXT = lines(
    "int main() {",
    "    int* const values = new int[4];",
    "    const int past = values[4];",
    "    delete[] values;",
    "    return past;",
    "}",
)
SHIFT_TEXT = lines("int main() {", "    const int one = 1;", "    volatile int by = 40;", "    return one << by;", "}")
OVERFLOW_CMAKE = (
    "add_executable(overflow_test test/overflow_test.cpp)",
    "add_test(NAME overflow_test COMMAND overflow_test)",
)
SHIFT_REGISTRATION = (
    "add_executable(shift_test test/shift_test.cpp)",
    "add_test(NAME shift_test COMMAND shift_test)",
    "set_tests_properties(shift_test PROPERTIES LABELS montecarlo)",
)
UNSANITIZED_SOURCE = f"{GROUND}/unsanitized/unsanitized.cpp"
NO_DEBUG_SOURCE = f"{GROUND}/nodebug/nodebug.cpp"
NO_DEBUG_OBJECT = f"{cpp_project.BUILD}/nodebug/CMakeFiles/nodebug.dir/nodebug.cpp.o"
EXECUTED = lines("int executed(int value) {", "    return value + 1;", "}")
EXECUTES = lines("int executed(int value);", "", "int main() {", "    return executed(0) == 1 ? 0 : 1;", "}")


def library(directory: str, flags: str) -> dict[str, str]:
    """Write a product library built under its own compile flags and a test that executes it.

    Args:
        directory: The library's directory under the project, also its target's name.
        flags: The `CMAKE_CXX_FLAGS` the library is compiled with.

    Returns:
        The files by path, the project's `CMakeLists.txt` among them.
    """
    return {
        f"{GROUND}/{directory}/{directory}.cpp": EXECUTED,
        f"{GROUND}/{directory}/CMakeLists.txt": (
            f'set(CMAKE_CXX_FLAGS "{flags}")\nset(CMAKE_CXX_FLAGS_DEBUG "")\nadd_library({directory} {directory}.cpp)\n'
        ),
        f"{GROUND}/test/{directory}_test.cpp": EXECUTES,
        **cmake(
            f"add_subdirectory({directory})",
            f"add_executable({directory}_test test/{directory}_test.cpp)",
            f"target_link_libraries({directory}_test {directory})",
            f"add_test(NAME {directory}_test COMMAND {directory}_test)",
        ),
    }


RELATIVE_COMMAND = [
    "sh",
    "-c",
    "cmake --build cppsrc/build && cd cppsrc/build && ctest --output-junit junit.xml"
    " && g++ -g --coverage -O0 -c ../relative/relative.cpp -o relative.o && g++ --coverage relative.o -o relative_run"
    " && ./relative_run",
]
NO_DEBUG_FLAGS = "--coverage -O0 -fsanitize=address,undefined -fno-sanitize-recover=all"
TEST_CODE_NO_DEBUG_FILES = {
    f"{GROUND}/nodebug/nodebug_test.cpp": "int main() {\n    return 0;\n}\n",
    f"{GROUND}/nodebug/CMakeLists.txt": (
        f'set(CMAKE_CXX_FLAGS "{NO_DEBUG_FLAGS}")\nset(CMAKE_CXX_FLAGS_DEBUG "")\n'
        "add_executable(nodebug_test nodebug_test.cpp)\n"
    ),
    **cmake("add_subdirectory(nodebug)", "add_test(NAME nodebug_test COMMAND nodebug_test)"),
}
TEST_CODE_FILES = {
    f"{GROUND}/plain/plain_test.cpp": "int main() {\n    return 0;\n}\n",
    f"{GROUND}/plain/CMakeLists.txt": (
        'set(CMAKE_CXX_FLAGS "-g --coverage -O0")\nadd_executable(plain_test plain_test.cpp)\n'
    ),
    **cmake("add_subdirectory(plain)", "add_test(NAME plain_test COMMAND plain_test)"),
}
SKIPPER = lines("int main() {", "    return 77;", "}")
SKIP_CMAKE = (
    "add_executable(skipper test/skipper_test.cpp)",
    "add_test(NAME skipper COMMAND skipper)",
    "set_tests_properties(skipper PROPERTIES SKIP_RETURN_CODE 77)",
)
GTEST_MOCK = "cppsrc/test/gtest_mock.sh"
GTEST_MOCK_TEXT = """#!/bin/sh
# A mock of a GoogleTest binary: it writes the report GoogleTest writes under $GTEST_OUTPUT, in the form of its capture.
# Arguments: the report's file name, the tested source, the suite, the test and its result (completed or skipped).
directory="${GTEST_OUTPUT#xml:}"
mkdir -p "$directory"
child=''
skipped=0
if [ "$5" = skipped ]; then
    child='<skipped message="skipped"/>'
    skipped=1
fi
stamp='2026-12-23T18:03:38.156'
cat > "$directory$1" <<REPORT
<?xml version="1.0" encoding="UTF-8"?>
<testsuites tests="1" failures="0" disabled="0" errors="0" time="0." timestamp="$stamp" name="AllTests">
  <testsuite name="$3" tests="1" failures="0" disabled="0" skipped="$skipped" errors="0" time="0." timestamp="$stamp">
    <testcase name="$4" file="$2" line="2" status="run" result="$5" time="0." timestamp="$stamp"
      classname="$3">$child</testcase>
  </testsuite>
</testsuites>
REPORT
"""
ARGUMENTS = "cppsrc/test/arguments.sh"
ARGUMENTS_TEXT = f"""#!/bin/sh
for argument in "$@"; do
    printf '%s\\n' "$argument"
done > cppsrc/build/arguments.txt
printf '%s' '{PASSING_REPORT}' > {cpp_project.JUNIT}
"""
RUNNER_CHECK = "cppsrc/test/runner_variable.sh"
RUNNER_CHECK_TEXT = '#!/bin/sh\n[ -z "${GITHUB_TOKEN-}" ]\n'
STALE = f"{GROUND}/stale"
STALE_SOURCE = lines("int staleTarget(int value) {", "    return value + 3;", "}")
STALE_USER = lines("int staleTarget(int value);", "", "int main() {", "    return staleTarget(0) == 3 ? 0 : 1;", "}")
STALE_IDLE = lines("int staleTarget(int value);", "", "int main() {", "    return 0;", "}")
STALE_CMAKE = (
    "add_library(stalelib stale/stale.cpp)",
    "add_executable(stale_idle_test stale/stale_idle_test.cpp)",
    "target_link_libraries(stale_idle_test stalelib)",
    "add_test(NAME stale_idle_test COMMAND stale_idle_test)",
    "if(EXISTS ${CMAKE_SOURCE_DIR}/stale/stale_user_test.cpp)",
    "    add_executable(stale_user_test stale/stale_user_test.cpp)",
    "    target_link_libraries(stale_user_test stalelib)",
    "    add_test(NAME stale_user_test COMMAND stale_user_test)",
    "endif()",
)
MARKED = lines(
    "int markedUsed(int value) {",
    "    return value + 4;",
    "}",
    "",
    "// GCOVR_EXCL_START",
    "int markedUnused(int value) {",
    "    return value + 5;",
    "}",
    "// GCOVR_EXCL_STOP",
)
MARKED_TEST = lines("int markedUsed(int value);", "", "int main() {", "    return markedUsed(1) == 5 ? 0 : 1;", "}")
MARKED_CMAKE = (
    "add_library(markedlib marked/marked.cpp)",
    "add_executable(marked_test marked/marked_test.cpp)",
    "target_link_libraries(marked_test markedlib)",
    "add_test(NAME marked_test COMMAND marked_test)",
)
CONFIGURED = lines(
    "int configuredUsed(int value) {",
    "    return value + 6;",
    "}",
    "",
    "int configuredUnused(int value) {",
    "    return value + 7;",
    "}",
)
CONFIGURED_TEST = lines(
    "int configuredUsed(int value);", "", "int main() {", "    return configuredUsed(1) == 7 ? 0 : 1;", "}"
)
CONFIGURED_CMAKE = (
    "add_library(configuredlib configured/configured.cpp)",
    "add_executable(configured_test configured/configured_test.cpp)",
    "target_link_libraries(configured_test configuredlib)",
    "add_test(NAME configured_test COMMAND configured_test)",
)
CONFIG_FILE = f"{GROUND}/configured/configured.cpp"
GCOVR_CONFIG = "exclude = cppsrc/configured/.*\n"
SECOND_CONFIGURATION = lines(
    "int secondOnly(int value) {",
    "    return value + 8;",
    "}",
)
SECOND_USER = lines("int secondOnly(int value);", "", "int secondUser() {", "    return secondOnly(1);", "}")
SECOND_TEST = lines("int secondUser();", "", "int main() {", "    return secondUser() == 9 ? 0 : 1;", "}")
SECOND_CMAKE = (
    "add_library(secondlib second/second.cpp second/user.cpp)",
    "add_executable(second_test second/second_test.cpp)",
    "target_link_libraries(second_test secondlib)",
    "add_test(NAME second_test COMMAND second_test)",
)
SYSTEM_CMAKE = ("add_test(NAME system_test COMMAND system_test)",)


class TestReachTree:
    """One launch over the valid project and every reach seed: each row reads its own file's lines."""

    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory: pytest.TempPathFactory) -> Run:
        """Build the valid project beside the reach seeds, commit, prepare and launch `cpp_coverage` once.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("cpp-reach-tree") / "repo")
        fixtures.build_valid(repo)
        cpp_project.Compiled(repo).stage(REACH_FILES)
        return repo.launch(CHECK)

    def test_the_run_fails_with_the_six_parts_in_order_and_only_reach_has_findings(self, run: Run) -> None:
        """Every test passes and none is skipped, so only `reach` prints, and the parts are the design's in order.

        Args:
            run: The run.
        """
        found = _testing.sections(run.output, CHECK)
        printed = [part for part, text in found.items() if text.strip()]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(found) == list(PARTS), f"parts were {list(found)!r}"
        assert printed == ["reach"], f"parts that printed: {printed!r}"

    @pytest.mark.parametrize(
        ("path", "text", "needles", "reached"),
        [
            pytest.param(
                f"{REACH}/lines.cpp", LINES, ("int unreachedLine", "value + 2"), "value + 1", id="an-unreached-line"
            ),
            pytest.param(
                f"{REACH}/Partial.hpp",
                PARTIAL,
                ("return 0;",),
                "return value;",
                id="an-included-headers-unreached-line",
            ),
            pytest.param(
                f"{REACH}/Unused.hpp",
                UNUSED,
                ("inline int unusedInline", "return 9;"),
                None,
                id="an-inline-no-unit-calls",
            ),
            pytest.param(
                f"{REACH}/Orphan.hpp",
                ORPHAN,
                ("inline int orphanInline", "return 7;"),
                None,
                id="a-header-no-unit-includes",
            ),
            pytest.param(
                f"{REACH}/Support.hpp",
                SUPPORT,
                ("inline int supportInline", "return 8;"),
                None,
                id="a-header-only-tests-include",
            ),
        ],
    )
    def test_a_line_no_measured_test_reaches_fails_reach_naming_the_file_and_the_line(
        self, run: Run, path: str, text: str, needles: tuple[str, ...], reached: str | None
    ) -> None:
        """Each unreached line is `describe`'s line, whole, in the `reach` section, and a reached line of it is not.

        Args:
            run: The run.
            path: The file's repository path.
            text: The file's text.
            needles: What each unreached line holds.
            reached: What a line of the file that a measured test reaches holds, none for a file with no such line.
        """
        expected = [f"{path}:{at(text, needle)}: line not reached" for needle in needles]
        printed = section_lines(run, "reach")

        assert [line for line in expected if line not in printed] == [], f"reach was:\n{run.output}"
        if reached is not None:
            assert f"{path}:{at(text, reached)}: line not reached" not in printed, f"a reached line:\n{run.output}"

    @pytest.mark.parametrize(
        ("path", "text", "needle", "label"),
        [
            pytest.param(f"{REACH}/branches.cpp", BRANCHES, "value > 0 ? 1 : 2", "1", id="an-untaken-real-branch"),
            pytest.param(f"{REACH}/Partial.hpp", PARTIAL, "if (value > 100)", "0", id="in-an-included-header"),
        ],
    )
    def test_a_branch_no_measured_test_takes_fails_reach_naming_the_file_and_its_label(
        self, run: Run, path: str, text: str, needle: str, label: str
    ) -> None:
        """A reached line whose branch is untaken fails by the branch, `<line>:<index>`, and not by the line.

        Args:
            run: The run.
            path: The file's repository path.
            text: The file's text.
            needle: What the branch's line holds.
            label: The untaken branch's index on the line.
        """
        line = at(text, needle)

        printed = section_lines(run, "reach")

        assert f"{path}: branch {line}:{label} not taken" in printed, f"reach was:\n{run.output}"
        assert f"{path}:{line}: line not reached" not in printed, f"the reached line was named:\n{run.output}"

    @pytest.mark.parametrize(
        "path",
        [
            pytest.param(f"{REACH}/never_built.cpp", id="a-source-no-build-compiles"),
            pytest.param(f"{REACH}/nocoverage/nocoverage.cpp", id="a-source-compiled-without-coverage"),
        ],
    )
    def test_a_source_absent_from_the_coverage_report_fails_reach_as_absent(self, run: Run, path: str) -> None:
        """A tracked source the report does not hold fails whole, whether never built or built without `--coverage`.

        Args:
            run: The run.
            path: The file's repository path.
        """
        assert f"{path}: {ABSENT}" in section_lines(run, "reach"), f"reach was:\n{run.output}"

    def test_a_template_no_unit_instantiates_fails_reach_as_cppchecks_unused_function(self, run: Run) -> None:
        """Gcov counts no line of a template nobody instantiates, so cppcheck's line is `<file>:<line>: <message>`.

        Args:
            run: The run.
        """
        expected = f"{REACH}/Templates.hpp:{at(TEMPLATES, 'T neverUsed')}: The function 'neverUsed' is never used."

        assert expected in section_lines(run, "reach"), f"reach was:\n{run.output}"

    @pytest.mark.parametrize(
        "path",
        [
            pytest.param(f"{REACH}/Declarations.hpp", id="a-declaration-only-header"),
            pytest.param(f"{GROUND}/build/gen/generated.cpp", id="an-untracked-generated-source-in-the-report"),
            pytest.param(f"{GROUND}/src/clean.cpp", id="a-throw-branch-no-test-takes"),
            pytest.param(f"{GROUND}/include/cppsrc/clean.h", id="a-template-only-a-test-instantiates"),
            pytest.param(f"{REACH}/null_test.cpp", id="a-null-dereference-cppchecks-always-on-checks-report"),
            pytest.param(f"{MOCK}/Actuator.cpp", id="an-unreached-mock-source"),
            pytest.param(f"{MOCK}/Actuator.hpp", id="an-unreached-mock-header-out-of-the-header-compile"),
            pytest.param(f"{MOCK}/Template.hpp", id="an-uninstantiated-template-in-a-mock-file"),
        ],
    )
    def test_a_file_that_is_reached_holds_no_code_or_is_not_product_code_is_not_named_in_reach(
        self, run: Run, path: str
    ) -> None:
        """No line of any part begins with the file's path.

        Args:
            run: The run.
            path: The file's repository path.
        """
        named_lines = [line for line in run.output.splitlines() if line.startswith(f"{path}:")]

        assert named_lines == [], f"{path} was named: {named_lines!r}"


class TestSkipsTree:
    """One launch over the valid project and a CTest test that skips."""

    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory: pytest.TempPathFactory) -> Run:
        """Build the valid project beside the skipping test, commit, prepare and launch `cpp_coverage` once.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("cpp-skips-tree") / "repo")
        fixtures.build_valid(repo)
        cpp_project.Compiled(repo).stage({f"{GROUND}/test/skipper_test.cpp": SKIPPER, **cmake(*SKIP_CMAKE)})
        return repo.launch(CHECK)

    def test_a_ctest_skip_return_code_test_fails_skips_naming_it(self, run: Run) -> None:
        """CTest writes `<skipped>` for it, and `skips` prints one line for the case, named as `_junit` names it.

        Args:
            run: The run.
        """
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "skips") == ["skipper::skipper: skipped"], f"skips was:\n{run.output}"


class TestValidRun:
    """One launch over the valid project, whose tests include one that leaks and one that frees by a mismatched size."""

    @pytest.fixture(scope="class")
    def repo(self, tmp_path_factory: pytest.TempPathFactory) -> FixtureRepo:
        """Build and commit the valid project.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The repository.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("cpp-coverage-valid") / "repo")
        fixtures.build_valid(repo)
        cpp_project.assert_toolchain()
        repo.commit()
        return repo

    @pytest.fixture(scope="class")
    def run(self, repo: FixtureRepo) -> Run:
        """Launch `cpp_coverage` once over the valid project.

        Args:
            repo: The repository.

        Returns:
            The run.
        """
        return repo.launch(CHECK)

    def test_the_valid_project_passes_and_every_part_prints_nothing(self, run: Run) -> None:
        """Every line and branch of product code is reached, nothing is skipped and the system tier ran nothing.

        Args:
            run: The run.
        """
        found = _testing.sections(run.output, CHECK)
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(found) == list(PARTS), f"parts printed were {list(found)!r}"
        assert all(not text.strip() for text in found.values()), f"a part printed:\n{run.output}"

    @pytest.mark.parametrize(
        "name",
        [
            pytest.param("leak_test", id="a-test-that-leaks-detect-leaks-0"),
            pytest.param("mismatch_test", id="a-test-that-frees-through-a-mismatched-size-new-delete-type-mismatch-0"),
        ],
    )
    def test_a_test_the_sanitizer_setting_forgives_ran_and_passed_and_sanitizers_passed(
        self, repo: FixtureRepo, run: Run, name: str
    ) -> None:
        """The report holds the test as passed, so the setting changed the outcome, and `sanitizers` printed nothing.

        Args:
            repo: The repository.
            run: The run.
            name: The test the setting forgives.
        """
        cases = {case.name: case.outcome for case in _junit.read(repo.root / cpp_project.JUNIT) or ()}

        assert cases.get(f"{name}::{name}") == "passed", f"{name} was {cases.get(f'{name}::{name}')!r} in {cases!r}"
        assert section_lines(run, "sanitizers") == [], f"sanitizers was:\n{run.output}"


class TestOwnLaunches:
    """Rows that change the command, the environment, the declarations or the tracked set: each its own launch."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid project, which each case then changes.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        cpp_project.assert_toolchain()
        self.repo.commit()
        self.compiled = cpp_project.Compiled(self.repo)

    def launch(
        self,
        files: Mapping[str, str | bytes] | None = None,
        command: list[str] | None = None,
        untracked: dict[str, str] | None = None,
        env: dict[str, str] | None = None,
    ) -> Run:
        """Declare the command, stage the files, prepare the project and launch `cpp_coverage`.

        Args:
            files: The tracked files to write over the valid project.
            command: The `[cpp] test` command, or None for the valid project's own.
            untracked: Files written after the commit, never tracked, by path.
            env: Variables set over the repository's environment.

        Returns:
            The run.
        """
        if command is not None:
            self.repo.declare_key("cpp", "test", command)
        self.compiled.stage(files or {}, untracked)
        return self.repo.launch(CHECK, **(env or {}))

    def test_the_command_elements_reach_the_program_literally_and_not_through_a_shell(self) -> None:
        """`a;b`, `$(x)` and `*` arrive as three arguments, as written; a shell would split, expand or glob them."""
        run = self.launch({ARGUMENTS: ARGUMENTS_TEXT}, command=["sh", ARGUMENTS, "a;b", "$(x)", "*"])

        arguments = self.repo.root / GROUND / "build" / "arguments.txt"
        written = arguments.read_text(encoding="utf-8").splitlines() if arguments.exists() else None
        assert written == ["a;b", "$(x)", "*"], f"the arguments were {written!r}; output:\n{run.output}\n{run.stderr}"

    @pytest.mark.parametrize(
        ("command", "expected", "output"),
        [
            pytest.param(
                ["sh", "-c", "echo the-commands-own-output; exit 3"],
                "failed: [cpp] test exited 3",
                "the-commands-own-output",
                id="exits-3",
            ),
            pytest.param(
                ["sh", "-c", "kill -TERM $$"], "failed: [cpp] test ended by signal SIGTERM", "", id="ends-by-sigterm"
            ),
            pytest.param(
                ["no-such-command-for-cpp-test"],
                "failed: [cpp] test cannot start: FileNotFoundError: "
                "[Errno 2] No such file or directory: 'no-such-command-for-cpp-test'",
                "",
                id="cannot-start",
            ),
        ],
    )
    def test_a_command_that_does_not_succeed_fails_tests_with_the_status_the_signal_or_the_error_and_reads_nothing_else(
        self, command: list[str], expected: str, output: str
    ) -> None:
        """`tests` prints the one line, the verdict is failed, and the parts after it print the not-read line.

        Args:
            command: The `[cpp] test` command.
            expected: The line `tests` prints.
            output: A line the command prints, which `tests` prints before `expected`, or "".
        """
        run = self.launch(command=command)

        printed = section_lines(run, "tests")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert expected in printed, f"tests was:\n{run.output}"
        assert not output or output in printed[: printed.index(expected)], f"tests was:\n{run.output}"
        assert section_lines(run, "skips") == [NOT_READ], f"skips was:\n{run.output}"
        assert section_lines(run, "system tier") == [NOT_READ], f"system tier was:\n{run.output}"
        assert section_lines(run, "reach") == [NOT_READ], f"reach was:\n{run.output}"

    def test_github_token_is_absent_from_a_test_while_the_runner_holds_one(self) -> None:
        """The runner's `GITHUB_TOKEN` is dropped from the command, so a test that fails on it passes."""
        run = self.launch(
            {
                RUNNER_CHECK: RUNNER_CHECK_TEXT,
                **cmake(
                    "add_test(NAME runner_variable COMMAND sh ${CMAKE_SOURCE_DIR}/test/runner_variable.sh)",
                ),
            },
            env=RUNNER_ENVIRONMENT,
        )

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    @pytest.mark.parametrize("stale_report", [False, True], ids=["no-report-written", "a-stale-report-left"])
    def test_a_command_that_writes_no_report_is_not_judged_even_where_an_earlier_run_left_one(
        self, stale_report: bool
    ) -> None:
        """`["true"]` writes none, and the check deleted the report an earlier run left: the report is not read.

        Args:
            stale_report: Whether a report from an earlier run lies at `[cpp] junit` before the run.
        """
        stale = {cpp_project.JUNIT: PASSING_REPORT} if stale_report else None
        run = self.launch(command=["true"], untracked=stale)

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "tests") == [
            "not judged: the JUnit report is missing, does not parse or holds no test case"
        ], f"tests was:\n{run.output}"

    def test_a_failed_case_in_a_report_of_an_exit_zero_run_fails_tests_naming_it(self) -> None:
        """A runner that exits 0 on a failure is read closed: `<Case.name>: failed`, whole."""
        report = '<testsuite name="s"><testcase name="t" classname="c"><failure message="no"/></testcase></testsuite>\n'
        script = f"#!/bin/sh\nprintf '%s' '{report}' > {cpp_project.JUNIT}\n"
        run = self.launch({"cppsrc/test/failing.sh": script}, command=["sh", "cppsrc/test/failing.sh"])

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert "c::t: failed" in section_lines(run, "tests"), f"tests was:\n{run.output}"

    @pytest.mark.parametrize(
        "keys",
        [
            pytest.param(("test",), id="no-test"),
            pytest.param(("junit",), id="no-junit"),
            pytest.param(("test", "junit"), id="neither-test-nor-junit"),
        ],
    )
    def test_a_missing_test_or_junit_key_is_not_judged_naming_it_and_stops_the_check(
        self, keys: tuple[str, ...]
    ) -> None:
        """`tests` prints `not judged: wise-ci.toml has no [cpp] <key>` for each, `test` first, and no part after.

        Args:
            keys: The keys removed from `[cpp]`.
        """
        self.compiled.stage({})
        tables = tomllib.loads((self.repo.root / "wise-ci.toml").read_text(encoding="utf-8"))
        for key in keys:
            del tables["cpp"][key]
        self.repo.write("wise-ci.toml", render_toml(tables))

        run = self.repo.launch(CHECK)

        found = _testing.sections(run.output, CHECK)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "tests") == [f"not judged: wise-ci.toml has no [cpp] {key}" for key in keys], (
            f"output:\n{run.output}"
        )
        assert list(found) == ["locations", "tests"], f"parts printed were {list(found)!r}"

    def test_no_compile_commands_key_is_not_judged_under_reach_with_cpps_line(self) -> None:
        """Without `[cpp] compile-commands`, `reach` prints the line `cpp` prints for it; the other parts run."""
        self.compiled.stage({})
        tables = tomllib.loads((self.repo.root / "wise-ci.toml").read_text(encoding="utf-8"))
        del tables["cpp"]["compile-commands"]
        self.repo.write("wise-ci.toml", render_toml(tables))

        run = self.repo.launch(CHECK)

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "reach") == ["not judged: wise-ci.toml has no [cpp] compile-commands"], (
            f"output:\n{run.output}"
        )

    def test_a_listed_database_that_does_not_exist_is_not_judged_naming_it_and_the_cause(self) -> None:
        """The second database is absent: `reach` prints `not judged: <database>: <cause>`, the missing file."""
        absent = f"{cpp_project.BUILD}/absent/compile_commands.json"
        self.repo.declare_key("cpp", "compile-commands", [cpp_project.DATABASE, absent])
        self.compiled.stage({})

        run = self.repo.launch(CHECK)

        printed = [line for line in section_lines(run, "reach") if line.startswith(f"not judged: {absent}: ")]
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert len(printed) == 1, f"reach was:\n{run.output}"
        assert "No such file or directory" in printed[0], f"the line was {printed[0]!r}"

    def test_a_header_that_compiles_only_after_its_includers_include_is_not_judged_and_none_of_its_lines_print(
        self,
    ) -> None:
        """The header uses `std::vector` and includes nothing: alone it does not compile, so `reach` names it only."""
        header = f"{REACH}/Dependent.hpp"
        files = {
            header: guarded(
                "REACH_DEPENDENT_HPP",
                "inline int dependentValue() {",
                "    return static_cast<int>(std::vector<int>(3).size());",
                "}",
            ),
            f"{REACH}/dependent.cpp": lines(
                "#include <vector>",
                '#include "Dependent.hpp"',
                "",
                "int dependentUser() {",
                "    return dependentValue();",
                "}",
            ),
            **cmake("add_library(dependentseeds reach/dependent.cpp)"),
        }

        run = self.launch(files)

        printed = section_lines(run, "reach")
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert f"not judged: {header}: does not compile alone" in printed, f"reach was:\n{run.output}"
        assert [line for line in printed if line.startswith(f"{header}:")] == [], f"reach was:\n{run.output}"

    def test_an_exit_zero_run_with_no_junit_and_one_unparseable_googletest_report_reads_no_report_once(self) -> None:
        """`tests` prints the not-read line once, `skips` prints nothing and the verdict is not judged."""
        script = (
            '#!/bin/sh\ndirectory="${GTEST_OUTPUT#xml:}"\nmkdir -p "$directory"\n'
            f"printf '%s' '{NOT_XML}' > \"${{directory}}bad.xml\"\n"
        )
        run = self.launch({"cppsrc/test/bad_gtest.sh": script}, command=["sh", "cppsrc/test/bad_gtest.sh"])

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "tests") == [
            "not judged: the JUnit report is missing, does not parse or holds no test case"
        ], f"tests was:\n{run.output}"
        assert section_lines(run, "skips") == [], f"skips was:\n{run.output}"

    def test_a_gcda_an_earlier_run_left_does_not_make_a_line_its_deleted_test_reached_read_as_reached(self) -> None:
        """The earlier run's counts merge into a `.gcda` unless the check deletes it, so the line stays unreached."""
        files = {
            f"{STALE}/stale.cpp": STALE_SOURCE,
            f"{STALE}/stale_idle_test.cpp": STALE_IDLE,
            f"{STALE}/stale_user_test.cpp": STALE_USER,
            **cmake(*STALE_CMAKE),
        }
        self.compiled.stage(files)
        earlier = subprocess.run(
            cpp_project.TEST,
            cwd=self.repo.root,
            env={**self.repo.env, **OWN_RECIPE},
            capture_output=True,
            text=True,
            check=False,
        )
        assert earlier.returncode == 0, f"the earlier run failed:\n{earlier.stdout}\n{earlier.stderr}"
        self.repo.seed({f"{STALE}/stale_user_test.cpp": None})
        self.repo.commit()

        run = self.repo.launch(CHECK)

        expected = [
            f"{STALE}/stale.cpp:{at(STALE_SOURCE, 'int staleTarget')}: line not reached",
            f"{STALE}/stale.cpp:{at(STALE_SOURCE, 'value + 3')}: line not reached",
        ]
        printed = section_lines(run, "reach")
        assert [line for line in expected if line not in printed] == [], f"reach was:\n{run.output}"

    def test_a_run_leaves_the_tree_as_the_command_alone_does(self) -> None:
        """`git status --porcelain --ignored` after the check equals the listing after the command run alone."""
        twin = self.repo.copy(self.tmp_path / "twin")
        self.compiled.prepare()
        cpp_project.Compiled(twin).prepare()
        alone = subprocess.run(
            cpp_project.TEST, cwd=twin.root, env={**twin.env, **OWN_RECIPE}, capture_output=True, text=True, check=False
        )
        assert alone.returncode == 0, f"the command alone failed:\n{alone.stdout}\n{alone.stderr}"

        run = self.repo.launch(CHECK)

        after = self.repo.run("git", "status", "--porcelain", "--ignored")
        assert after == twin.run("git", "status", "--porcelain", "--ignored"), f"the check left:\n{after}\n{run.output}"

    def test_a_stated_location_source_the_command_runs_fails_the_system_tier_naming_it(self) -> None:
        """The command runs `cppsrc/system/system_test.cpp`'s program, so its lines count above zero."""
        run = self.launch(cmake(*SYSTEM_CMAKE))

        expected = f"{cpp_project.SYSTEM_TESTS}/system_test.cpp: a system-tier file ran in the measured run"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert expected in section_lines(run, "system tier"), f"system tier was:\n{run.output}"

    def test_an_exclusion_marker_on_unreached_lines_excludes_nothing(self) -> None:
        """`GCOVR_EXCL_START` and `GCOVR_EXCL_STOP` around an unreached function: a marker never exempts a line."""
        run = self.launch(
            {
                f"{GROUND}/marked/marked.cpp": MARKED,
                f"{GROUND}/marked/marked_test.cpp": MARKED_TEST,
                **cmake(*MARKED_CMAKE),
            }
        )

        expected = f"{GROUND}/marked/marked.cpp:{at(MARKED, 'value + 5')}: line not reached"
        assert expected in section_lines(run, "reach"), f"reach was:\n{run.output}"

    def test_a_repository_gcovr_configuration_governs_nothing(self) -> None:
        """A root `gcovr.cfg` excluding a directory leaves that directory's unreached line failing."""
        run = self.launch(
            {
                "gcovr.cfg": GCOVR_CONFIG,
                CONFIG_FILE: CONFIGURED,
                f"{GROUND}/configured/configured_test.cpp": CONFIGURED_TEST,
                **cmake(*CONFIGURED_CMAKE),
            }
        )

        expected = f"{CONFIG_FILE}:{at(CONFIGURED, 'value + 7')}: line not reached"
        assert expected in section_lines(run, "reach"), f"reach was:\n{run.output}"

    def test_a_function_only_one_of_two_databases_uses_passes_because_cppchecks_verdict_is_the_and(self) -> None:
        """The second database lacks the unit that calls `secondOnly`, so cppcheck reports it only there."""
        files = {
            f"{GROUND}/second/second.cpp": SECOND_CONFIGURATION,
            f"{GROUND}/second/user.cpp": SECOND_USER,
            f"{GROUND}/second/second_test.cpp": SECOND_TEST,
            **cmake(*SECOND_CMAKE),
        }
        second = f"{cpp_project.BUILD}/second/compile_commands.json"
        self.repo.declare_key("cpp", "compile-commands", [cpp_project.DATABASE, second])
        self.compiled.stage(files)
        entries = _entries(self.repo.root / cpp_project.DATABASE)
        kept = [entry for entry in entries if not str(entry["file"]).endswith("second/user.cpp")]
        assert len(kept) == len(entries) - 1, "the database did not hold the unit that calls the function"
        _write_entries(self.repo.root / second, kept)

        run = self.repo.launch(CHECK)

        assert named(run, f"{GROUND}/second/second.cpp") == [], f"the function was named:\n{run.output}"
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_product_code_location_makes_a_file_under_it_product_code(self) -> None:
        """`[tests] product-code = ["cppsrc/fsw/mock"]`: the mock source's unreached lines and header fail `reach`."""
        self.repo.declare_key("tests", "product-code", [f"{GROUND}/fsw/mock"])
        files = {
            f"{MOCK}/Actuator.cpp": MOCK_SOURCE,
            f"{MOCK}/Actuator.hpp": MOCK_HEADER,
            f"{MOCK}/Template.hpp": MOCK_TEMPLATE,
            **cmake("add_library(mockseeds fsw/mock/actuator/Actuator.cpp)"),
        }

        run = self.launch(files)

        expected = [
            f"{MOCK}/Actuator.cpp:{at(MOCK_SOURCE, 'int actuatorIdle')}: line not reached",
            f"{MOCK}/Actuator.cpp:{at(MOCK_SOURCE, 'return 1;')}: line not reached",
        ]
        printed = section_lines(run, "reach")
        assert [line for line in expected if line not in printed] == [], f"reach was:\n{run.output}"

    def test_a_test_reading_past_a_new_array_fails_tests_and_sanitizers_naming_the_line_and_the_build_is_not_read(
        self,
    ) -> None:
        """AddressSanitizer's log gives the line whole; the failed run leaves the build read unread."""
        run = self.launch({OVERFLOW_TEST: OVERFLOW_TEXT, **cmake(*OVERFLOW_CMAKE)})

        line = at(OVERFLOW_TEXT, "values[4]")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert any(text.startswith(FAILED_RUN) for text in section_lines(run, "tests")), f"tests was:\n{run.output}"
        assert section_lines(run, "sanitizers") == [
            f"{OVERFLOW_TEST}:{line}: AddressSanitizer: heap-buffer-overflow",
            NOT_READ,
        ], f"sanitizers was:\n{run.output}"

    def test_a_test_shifting_an_int_by_forty_fails_tests_with_ubsans_line_above_and_leaves_the_build_unread(
        self,
    ) -> None:
        """UBSan writes no log: its `runtime error:` line is the command's output, printed before the failed line."""
        run = self.launch({SHIFT_TEST: SHIFT_TEXT, **cmake(*SHIFT_REGISTRATION)})

        printed = section_lines(run, "tests")
        reported = [number for number, text in enumerate(printed) if RUNTIME_ERROR in text]
        failed = [number for number, text in enumerate(printed) if text.startswith(FAILED_RUN)]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert reported and failed and reported[0] < failed[0], f"tests was:\n{run.output}"
        assert section_lines(run, "sanitizers") == [NOT_READ], f"sanitizers was:\n{run.output}"

    def test_a_command_that_leaves_out_the_montecarlo_label_runs_none_of_it_and_nothing_reports(self) -> None:
        """The same seed under `ctest -LE montecarlo` passes `tests` and `sanitizers`: they judge the command's run."""
        run = self.launch({SHIFT_TEST: SHIFT_TEXT, **cmake(*SHIFT_REGISTRATION)}, command=EXCLUDING_MONTECARLO)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert "runtime error:" not in run.output, f"a report was printed:\n{run.output}"
        assert section_lines(run, "tests") == [], f"tests was:\n{run.output}"
        assert section_lines(run, "sanitizers") == [], f"sanitizers was:\n{run.output}"

    @pytest.mark.parametrize(
        ("files", "command", "expected"),
        [
            pytest.param(
                library("unsanitized", "-g --coverage -O0"),
                None,
                [f"{UNSANITIZED_SOURCE}: built without the sanitizers"],
                id="a-product-object-cmake-compiled-from-an-absolute-source",
            ),
            pytest.param(
                {
                    f"{GROUND}/relative/relative.cpp": "int main() {\n    return 0;\n}\n",
                },
                RELATIVE_COMMAND,
                [f"{GROUND}/relative/relative.cpp: built without the sanitizers"],
                id="a-product-object-compiled-from-a-relative-path-in-its-build-directory",
            ),
            pytest.param(
                TEST_CODE_FILES,
                None,
                [],
                id="an-executed-test-code-object-without-fsanitize-is-named-by-no-line",
            ),
        ],
    )
    def test_an_executed_object_built_without_fsanitize_is_named_only_where_it_is_product_code(
        self, files: dict[str, str], command: list[str] | None, expected: list[str]
    ) -> None:
        """`<source>: built without the sanitizers`, the source repository-relative, whole and alone.

        Args:
            files: The tracked files to add to the valid project.
            command: The `[cpp] test` command, or None for the valid project's own.
            expected: The lines `sanitizers` prints.
        """
        run = self.launch(files, command=command)

        assert section_lines(run, "sanitizers") == expected, f"sanitizers was:\n{run.output}"
        assert run.verdict == ("failed" if expected else "passed"), (
            f"verdict was {run.verdict!r}; output:\n{run.output}"
        )

    @pytest.mark.parametrize(
        ("files", "object_file"),
        [
            pytest.param(library("nodebug", NO_DEBUG_FLAGS), NO_DEBUG_OBJECT, id="a-product-object"),
            pytest.param(
                TEST_CODE_NO_DEBUG_FILES,
                f"{cpp_project.BUILD}/nodebug/CMakeFiles/nodebug_test.dir/nodebug_test.cpp.o",
                id="a-test-code-object",
            ),
        ],
    )
    def test_an_executed_object_built_without_g_is_named_by_its_object_whatever_its_source(
        self, files: dict[str, str], object_file: str
    ) -> None:
        """No DWARF, so no source and no way to tell test code: the object's repository-relative path leads the line.

        Args:
            files: The tracked files to add to the valid project.
            object_file: The object, repository-relative.
        """
        run = self.launch(files)

        assert section_lines(run, "sanitizers") == [f"{object_file}: built without -g, so its flags cannot be read"], (
            f"sanitizers was:\n{run.output}"
        )
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_gcda_whose_object_is_gone_is_not_judged_naming_the_object(self) -> None:
        """The command removes `clean.cpp.o` after the tests ran: the line names it whole; the verdict is not judged."""
        object_file = f"{cpp_project.BUILD}/CMakeFiles/cppsrc.dir/src/clean.cpp.o"
        command = [
            "sh",
            "-c",
            "cmake --build cppsrc/build && cd cppsrc/build && ctest --output-junit junit.xml"
            f" && rm {object_file[len(cpp_project.BUILD) + 1 :]}",
        ]

        run = self.launch(command=command)

        assert section_lines(run, "sanitizers") == [f"not judged: {object_file}: no object beside its .gcda"], (
            f"sanitizers was:\n{run.output}"
        )
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_an_object_emptied_after_the_run_is_not_judged_naming_it_and_readelfs_status(self) -> None:
        """The command empties `clean.cpp.o` after the tests ran: readelf exits 1 over it, and the line names both."""
        object_file = f"{cpp_project.BUILD}/CMakeFiles/cppsrc.dir/src/clean.cpp.o"
        command = [
            "sh",
            "-c",
            "cmake --build cppsrc/build && cd cppsrc/build && ctest --output-junit junit.xml"
            f" && : > {object_file[len(cpp_project.BUILD) + 1 :]}",
        ]

        run = self.launch(command=command)

        assert section_lines(run, "sanitizers") == [f"not judged: {object_file}: readelf exited 1"], (
            f"sanitizers was:\n{run.output}"
        )
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_database_naming_a_compiler_that_is_absent_makes_reach_not_judged_naming_the_query(self) -> None:
        """Every entry names `/nonexistent/compiler/g++`: `reach` prints the line of the query that could not start."""
        absent = "/nonexistent/compiler/g++"
        self.repo.declare_key("cpp", "test", BUILD_AND_TEST)
        self.compiled.stage({})
        entries = _entries(self.repo.root / cpp_project.DATABASE)
        for entry in entries:
            entry["command"] = shlex.join([absent, *shlex.split(str(entry["command"]))[1:]])
        _write_entries(self.repo.root / cpp_project.DATABASE, entries)

        run = self.repo.launch(CHECK)

        cause = str(FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), absent))
        line = f"not judged: {absent}: {absent} -print-prog-name=readelf: {cause}"
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert line in section_lines(run, "reach"), f"reach was:\n{run.output}"

    def test_a_header_whose_host_entry_names_an_absent_directory_makes_reach_not_judged_naming_each_header(
        self,
    ) -> None:
        """Every entry's `directory` is absent: each product header prints the error of the compile that could not start."""
        absent = "/nonexistent/directory"
        self.repo.declare_key("cpp", "test", BUILD_AND_TEST)
        self.compiled.stage({})
        entries = _entries(self.repo.root / cpp_project.DATABASE)
        for entry in entries:
            entry["file"] = str((Path(str(entry["directory"])) / str(entry["file"])).resolve())
            entry["directory"] = absent
        _write_entries(self.repo.root / cpp_project.DATABASE, entries)

        run = self.repo.launch(CHECK)

        cause = str(FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), absent))
        headers = [
            f"{GROUND}/binding/Python.h",
            f"{GROUND}/fprime/Fw/FwTypes.hpp",
            f"{GROUND}/fprime/Svc/Flight/Flight.hpp",
            f"{GROUND}/include/cppsrc/clean.h",
        ]
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "reach") == [f"not judged: {header}: {cause}" for header in headers], (
            f"reach was:\n{run.output}"
        )

    def test_the_test_command_runs_with_the_sanitizer_runtimes_preloaded_and_the_two_option_variables(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The child of `[cpp] test` holds `LD_PRELOAD` of the compiler's two runtimes, then both option variables.

        Args:
            monkeypatch: The case's patcher.
        """
        self.compiled.stage({})
        first = shlex.split(str(_entries(self.repo.root / cpp_project.DATABASE)[0]["command"]))[0]
        runtimes = [
            Path(
                subprocess.run(
                    [first, f"-print-file-name={name}"], capture_output=True, text=True, check=True
                ).stdout.strip()
            ).resolve()
            for name in ("libasan.so", "libubsan.so")
        ]
        monkeypatch.chdir(self.repo.root)
        _testing.set_environ(monkeypatch, self.repo.env)
        children = _testing.record_children(monkeypatch, run=True)

        check.main()

        environments = [child.env for child in children if child.args == cpp_project.TEST]
        assert len(environments) == 1, f"the test command was started {len(environments)} times"
        environment = environments[0]
        assert [Path(word) for word in re.split(r"[ :]+", environment.get("LD_PRELOAD", ""))] == runtimes, (
            f"LD_PRELOAD was {environment.get('LD_PRELOAD')!r}"
        )
        assert re.fullmatch(
            r"detect_leaks=0:new_delete_type_mismatch=0:log_path=/.+/asan", environment.get("ASAN_OPTIONS", "")
        ), f"ASAN_OPTIONS was {environment.get('ASAN_OPTIONS')!r}"
        assert environment.get("UBSAN_OPTIONS") == "print_stacktrace=1", (
            f"UBSAN_OPTIONS was {environment.get('UBSAN_OPTIONS')!r}"
        )

    @pytest.mark.parametrize(
        "absolute", [(), ("libasan.so",)], ids=["both-answered-bare", "one-answered-absolute-the-other-bare"]
    )
    def test_the_test_command_preloads_only_the_runtimes_the_compiler_answers_with_a_path(
        self, monkeypatch: pytest.MonkeyPatch, absolute: tuple[str, ...]
    ) -> None:
        """A mock compiler prints an unfound runtime's name unchanged, as GCC does: that name is not preloaded.

        The mock first in the database answers every other query as the pinned compiler does, so only the two
        `-print-file-name` answers differ.

        Args:
            monkeypatch: The case's patcher.
            absolute: The runtimes the mock answers with the pinned compiler's path; the others it answers bare.
        """
        self.compiled.stage({})
        entries = _entries(self.repo.root / cpp_project.DATABASE)
        words = shlex.split(str(entries[0]["command"]))

        def ask(query: str) -> str:
            return subprocess.run([words[0], query], capture_output=True, text=True, check=True).stdout.strip()

        runtimes = ("libasan.so", "libubsan.so")
        mock = compiler.install(
            self.tmp_path,
            readelf=ask("-print-prog-name=readelf"),
            machine=ask("-dumpmachine"),
            version=ask("-dumpfullversion"),
            file_names={name: ask(f"-print-file-name={name}") if name in absolute else name for name in runtimes},
        )
        entries[0]["command"] = shlex.join([str(mock), *words[1:]])
        _write_entries(self.repo.root / cpp_project.DATABASE, entries)
        monkeypatch.chdir(self.repo.root)
        _testing.set_environ(monkeypatch, self.repo.env)
        children = _testing.record_children(monkeypatch, run=True)

        check.main()

        environments = [child.env for child in children if child.args == cpp_project.TEST]
        assert len(environments) == 1, f"the test command was started {len(environments)} times"
        expected = [str(Path(ask(f"-print-file-name={name}")).resolve()) for name in absolute]
        preload = environments[0].get("LD_PRELOAD")
        assert (preload.split(":") if preload else []) == expected, f"LD_PRELOAD was {preload!r}"

    @pytest.mark.parametrize("part", ["reach", "sanitizers"])
    @pytest.mark.parametrize("second_only", [False, True], ids=["every-entry", "the-second-distinct-compiler-only"])
    def test_a_compiler_answering_a_bare_name_for_readelf_makes_reach_and_sanitizers_not_judged_naming_the_cause(
        self, second_only: bool, part: str
    ) -> None:
        """A mock compiler's `-print-prog-name=readelf` prints `readelf`: `reach` prints B-D60's line, for any compiler.

        The valid project's database names two compilers, `cc` for the C source and `c++` for the rest; the mock is
        either every entry's or the second compiler's alone, which a toolchain lookup run for the first compiler only
        never asks.

        Args:
            second_only: Whether only the entries of the database's second distinct compiler name the mock.
            part: The part that reads the toolchain, `reach` or `sanitizers`.
        """
        mock = compiler.install(self.tmp_path, readelf=BARE_ANSWER, machine="x86_64-conda-linux-gnu", version="15.2.0")
        self.repo.declare_key("cpp", "test", BUILD_AND_TEST)
        self.compiled.stage({})
        entries = _entries(self.repo.root / cpp_project.DATABASE)
        distinct = list(dict.fromkeys(shlex.split(str(entry["command"]))[0] for entry in entries))
        assert len(distinct) == 2, f"the database named {distinct!r}, not two compilers"
        for entry in entries:
            words = shlex.split(str(entry["command"]))
            if not second_only or words[0] == distinct[1]:
                entry["command"] = shlex.join([str(mock), *words[1:]])
        _write_entries(self.repo.root / cpp_project.DATABASE, entries)

        run = self.repo.launch(CHECK)

        expected = f"not judged: {mock}: {BARE_ANSWER}: {compiler.BARE_CAUSE}"
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert expected in section_lines(run, part), f"{part} was:\n{run.output}"


class TestPostfix:
    """A GoogleTest report's `<testcase file>` naming a tracked file not named `*_test` fails `tests`, whole."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid project, which each case then changes.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        cpp_project.assert_toolchain()
        self.repo.commit()
        self.compiled = cpp_project.Compiled(self.repo)

    @pytest.mark.parametrize(
        ("path", "tracked", "fails"),
        [
            pytest.param(f"{GROUND}/src/widget.cpp", True, True, id="a-tracked-cpp-source-not-named-test"),
            pytest.param(f"{GROUND}/src/foo.C", True, True, id="a-tracked-capital-c-source-not-named-test"),
            pytest.param(f"{GROUND}/test/foo_test.cp", True, False, id="a-tracked-source-named-test"),
            pytest.param(f"{GROUND}/src/loose.cpp", False, False, id="an-untracked-file"),
        ],
    )
    def test_a_testcase_naming_a_tracked_source_not_named_test_fails_tests_naming_the_file(
        self, path: str, tracked: bool, fails: bool
    ) -> None:
        """The file attribute is the absolute path GoogleTest writes; the printed line holds the tracked path.

        Args:
            path: The file's repository path.
            tracked: Whether the file is tracked.
            fails: Whether `tests` prints the line.
        """
        source = "int fileValue() {\n    return 1;\n}\n"
        files: dict[str, str | bytes] = {GTEST_MOCK: GTEST_MOCK_TEXT}
        untracked = {}
        if tracked:
            files[path] = source
        else:
            untracked[path] = source
        report = (
            f"add_test(NAME postfix COMMAND sh ${{CMAKE_SOURCE_DIR}}/test/gtest_mock.sh report.xml "
            f"${{CMAKE_SOURCE_DIR}}/{path.removeprefix(GROUND + '/')} Suite Case completed)"
        )
        files.update(cmake(report))
        self.compiled.stage(files, untracked)

        run = self.repo.launch(CHECK)

        printed = section_lines(run, "tests")
        line = f"{path}: a test file not named *_test"
        assert (line in printed) is fails, f"tests was:\n{run.output}"

    def test_two_testcases_naming_one_such_file_print_its_line_once(self) -> None:
        """Each report holds one case of the same tracked source not named `*_test`; `tests` names the file once."""
        path = f"{GROUND}/src/widget.cpp"
        reports = [
            f"add_test(NAME postfix{number} COMMAND sh ${{CMAKE_SOURCE_DIR}}/test/gtest_mock.sh report{number}.xml "
            f"${{CMAKE_SOURCE_DIR}}/src/widget.cpp Suite Case{number} completed)"
            for number in (1, 2)
        ]
        files: dict[str, str | bytes] = {
            GTEST_MOCK: GTEST_MOCK_TEXT,
            path: "int fileValue() {\n    return 1;\n}\n",
            **cmake(*reports),
        }
        self.compiled.stage(files)

        run = self.repo.launch(CHECK)

        assert section_lines(run, "tests") == [f"{path}: a test file not named *_test"], f"tests was:\n{run.output}"


class TestGoogleTestSkips:
    """A skip only a GoogleTest report holds, CTest having reported the test passed."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid project, which each case then changes.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        cpp_project.assert_toolchain()
        self.repo.commit()
        self.compiled = cpp_project.Compiled(self.repo)

    @staticmethod
    def report(name: str, suite: str, test: str, result: str) -> str:
        """Write a CMake line registering the mock binary, which writes one report.

        Args:
            name: The CMake test's name.
            suite: The report's suite.
            test: The report's test.
            result: `completed` or `skipped`.

        Returns:
            The line.
        """
        return (
            f"add_test(NAME {name} COMMAND sh ${{CMAKE_SOURCE_DIR}}/test/gtest_mock.sh {name}.xml "
            f"${{CMAKE_SOURCE_DIR}}/test/foo_test.cpp {suite} {test} {result})"
        )

    @pytest.mark.parametrize(
        ("rows", "expected"),
        [
            pytest.param((("one", "Widget", "Skips", "skipped"),), ["Widget::Skips: skipped"], id="one-report"),
            pytest.param(
                (("first", "Widget", "Runs", "completed"), ("second", "Widget", "Skips", "skipped")),
                ["Widget::Skips: skipped"],
                id="the-skip-in-the-second-report",
            ),
        ],
    )
    def test_a_skipped_case_in_a_googletest_report_fails_skips_naming_it_while_ctest_reports_it_passed(
        self, rows: tuple[tuple[str, str, str, str], ...], expected: list[str]
    ) -> None:
        """CTest's report holds every mock binary as passed; `skips` prints one line per skipped case of the reports.

        Args:
            rows: The mock binaries, each its name, suite, test and result.
            expected: The lines `skips` prints.
        """
        files: dict[str, str | bytes] = {
            GTEST_MOCK: GTEST_MOCK_TEXT,
            **cmake(*(self.report(*row) for row in rows)),
        }
        self.compiled.stage(files)

        run = self.repo.launch(CHECK)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "skips") == expected, f"skips was:\n{run.output}"
        assert section_lines(run, "tests") == [], f"tests was:\n{run.output}"


class TestStatusTable:
    """A tool's error status is not judged, never a pass: the tool's answer is mocked, everything else real."""

    @pytest.mark.parametrize(
        ("tool", "status", "stdout", "expected"),
        [
            pytest.param(
                "cppcheck",
                1,
                "",
                [f"not judged: cppcheck exited 1: {cpp_project.DATABASE}"],
                id="cppcheck-exit-1-no-output",
            ),
            pytest.param(
                "gcovr",
                2,
                "gcovr: first line\ngcovr: second line\n",
                ["gcovr: first line", "gcovr: second line", "not judged: gcovr exited 2"],
                id="gcovr-exit-2-with-output",
            ),
            pytest.param("gcovr", 0, "", ["not judged: gcovr wrote no readable report"], id="gcovr-exit-0-no-report"),
        ],
    )
    def test_a_tool_exiting_with_an_error_status_makes_reach_not_judged_naming_it(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        tool: str,
        status: int,
        stdout: str,
        expected: list[str],
    ) -> None:
        """The part prints the tool's own lines when it printed any, then the not-judged line that names it, and no pass.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor.
            tool: The tool whose answer is mocked.
            status: The mocked exit status.
            stdout: The mocked standard output, which the tool wrote no report beside.
            expected: The lines `reach` holds.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        cpp_project.Compiled(repo).stage({})
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        _testing.answer_one(
            monkeypatch,
            lambda args: Path(str(args[0])).name == tool,
            lambda args, _real: subprocess.CompletedProcess(args, status, stdout, ""),
        )

        verdict = check.main()

        printed = capfd.readouterr().out
        reach = _testing.sections(printed, CHECK).get("reach", "").strip("\n").splitlines()
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}; output:\n{printed}"
        assert reach == expected, f"reach was {reach!r}; output:\n{printed}"


def _entries(path: Path) -> list[dict[str, object]]:
    """Read a compile database.

    Args:
        path: The database's path.

    Returns:
        Its entries.
    """
    return cast("list[dict[str, object]]", json.loads(path.read_text(encoding="utf-8")))


def _write_entries(path: Path, entries: list[dict[str, object]]) -> None:
    """Write a compile database.

    Args:
        path: Where to write it.
        entries: The entries.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(entries), encoding="utf-8")


class TestWiring(
    wiring.ConfigWiring,
    wiring.MiseWiring,
    wiring.JunitWiring,
    wiring.NothingToJudge,
    wiring.AbsentLocation,
    wiring.CoverageKeys,
):
    """The shapes every coverage check carries, instantiated for `cpp_coverage`.

    Attributes:
        CHECK: The check's name.
        NOTHING_LINE: The line printed with nothing to judge, none for this check.
        JUNIT_PART: The part that reads the JUnit report.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    NOTHING_LINE = None
    JUNIT_PART = "tests"
    build_valid = staticmethod(fixtures.build_valid)

    def unparseable_report(self) -> None:
        """Arrange a `[cpp] test` that runs the project's workflow and then overwrites the JUnit report with text."""
        script = (
            "#!/bin/sh\n"
            "cmake -E chdir cppsrc cmake --workflow --preset ci\n"
            f"printf '%s' '{NOT_XML}' > {cpp_project.JUNIT}\n"
        )
        self.repo.write("cppsrc/test/not_xml.sh", script)
        self.repo.declare_key("cpp", "test", ["sh", "cppsrc/test/not_xml.sh"])
        self.repo.commit()
