"""Specifies `cpp`: the C and C++ sources are formatted, compiled warning-free, documented, plain and recorded.

The parts run in the order `toolchain`, `floor`, `format`, `warnings`, `docs`, `line length`, `utf-8`, `pragmas`,
`tidy`, each under a `cpp: <name>` header. The seed tree holds every seed that changes one file, each with its own
database entry, and is launched once after the project's own prepare has written the database; a row that changes the
environment, the declarations or the tracked set at the root has its own launch. Each row asserts its marker under its
own file and line, in its own part; a flight seed that another part also reports for its own reason is asserted in
the part the row names alone.
"""

import json
import shutil
from pathlib import Path
from typing import NamedTuple

import pytest

from wise_ci import _config, _runner, _testing
from wise_ci._testing import cpp_project, wiring
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.cpp import fixtures

CHECK = "cpp"
PARTS = ("toolchain", "floor", "format", "warnings", "docs", "line length", "utf-8", "pragmas", "tidy")
GROUND = cpp_project.DIRECTORY
DATABASE = cpp_project.DATABASE
SEEDS = f"{GROUND}/seeds"
FLIGHT = f"{GROUND}/fprime/Seeds"
STD17 = ("-std=c++17",)
STD14 = ("-std=c++14",)
FLIGHT_ARGS = ("-I{root}/" + f"{GROUND}/fprime", "-std=c++14")
RECORD = "-- the reason is stated here"
NOT_JUDGED = "not judged: "
UNDOCUMENTED = " is undocumented (CXX-5)"


def lines(*rows: str) -> str:
    """Join rows into a file's text, one line per row, ending with a newline.

    Args:
        *rows: The file's lines.

    Returns:
        The file's text.
    """
    return "\n".join(rows) + "\n"


def header(guard: str, *rows: str) -> str:
    """Write a header of one include guard.

    Args:
        guard: The include guard's name.
        *rows: The lines inside the guard.

    Returns:
        The file's text.
    """
    return lines(f"#ifndef {guard}", f"#define {guard}", "", *rows, "", "#endif")


def flight(*rows: str) -> str:
    """Write a source built on the F´-shaped types.

    Args:
        *rows: The lines after the include.

    Returns:
        The file's text.
    """
    return lines("#include <Fw/FwTypes.hpp>", "", *rows)


def at(text: str, needle: str) -> int:
    """Find the line of a text that holds a needle.

    Args:
        text: The file's text.
        needle: What the line holds.

    Returns:
        The line's 1-based number.
    """
    return next(number for number, line in enumerate(text.splitlines(), start=1) if needle in line)


class Seed(NamedTuple):
    """One file that fails one rule, and what the failure is read as.

    Attributes:
        path: The file's path in the repository.
        text: The file's text.
        part: The part that prints the failure.
        marker: What the failure's line holds, beside the file's path and line.
        needle: What the failing line holds, or `""` for a failure that names no line.
        arguments: The recorded compile's arguments before `-c`, or None for a file with no database entry.
    """

    path: str
    text: str
    part: str
    marker: str
    needle: str
    arguments: tuple[str, ...] | None = STD17

    @property
    def line(self) -> int:
        """Find the failing line.

        Returns:
            The 1-based number of the first line holding the needle, or 0 for a failure naming no line.
        """
        return at(self.text, self.needle) if self.needle else 0


NARROW = lines("short seedConversion(int value) {", "    short narrow = value;", "    return narrow;", "}")
NARROW_HEADER = lines(
    "/** Narrow a value; its conversion is the warning. */",
    "inline short seedNarrow(int value) {",
    "    short narrow = value;",
    "    return narrow;",
    "}",
).rstrip("\n")


def user(include: str) -> str:
    """Write a source that includes one header and calls the function it declares.

    Args:
        include: The include with its brackets or quotes.

    Returns:
        The file's text.
    """
    return lines(f"#include {include}", "", "short seedUse() {", "    return seedNarrow(1);", "}")


WARNINGS = (
    Seed(
        f"{SEEDS}/unused_variable.cpp",
        lines("int seedUnusedVariable() {", "    int unused = 1;", "    return 0;", "}"),
        "warnings",
        "-Wunused-variable",
        "int unused",
    ),
    Seed(
        f"{SEEDS}/unused_parameter.cpp",
        lines("int seedUnusedParameter(int unused) {", "    return 0;", "}"),
        "warnings",
        "-Wunused-parameter",
        "int unused",
    ),
    Seed(f"{SEEDS}/conversion.cpp", NARROW, "warnings", "-Wconversion", "short narrow"),
    Seed(
        f"{SEEDS}/float_equal.cpp",
        lines("bool seedFloatEqual(double a, double b) {", "    return a == b;", "}"),
        "warnings",
        "-Wfloat-equal",
        "a == b",
    ),
    Seed(
        f"{SEEDS}/dup_cond.cpp",
        lines(
            "int seedDuplicatedCond(int a) {",
            "    if (a == 1) {",
            "        return 1;",
            "    } else if (a == 1) {",
            "        return 2;",
            "    }",
            "    return 0;",
            "}",
        ),
        "warnings",
        "-Wduplicated-cond",
        "else if",
    ),
    Seed(
        f"{SEEDS}/dup_branches.cpp",
        lines(
            "int seedDuplicatedBranches(int a) {",
            "    if (a == 1) {",
            "        return 1;",
            "    } else {",
            "        return 1;",
            "    }",
            "}",
        ),
        "warnings",
        "-Wduplicated-branches",
        "if (a",
    ),
    Seed(
        f"{SEEDS}/logical_op.cpp",
        lines("bool seedLogicalOp(int a) {", "    return a == 1 || a == 1;", "}"),
        "warnings",
        "-Wlogical-op",
        "a == 1 ||",
    ),
    Seed(
        f"{SEEDS}/vla.cpp",
        lines("int seedVla(int n) {", "    int values[n];", "    values[0] = 1;", "    return values[0];", "}"),
        "warnings",
        "-Wvla",
        "int values",
    ),
    Seed(
        f"{SEEDS}/nested.cpp",
        lines("namespace A::B {", "int seedNested() {", "    return 1;", "}", "}  // namespace A::B"),
        "warnings",
        "-Wc++17-extensions",
        "namespace A::B",
        STD14,
    ),
    Seed(
        f"{SEEDS}/recorded_off.cpp",
        NARROW,
        "warnings",
        "-Wconversion",
        "short narrow",
        ("-Wno-conversion", "-w", "-Werror", "-std=c++17"),
    ),
    Seed(
        f"{SEEDS}/depfile.cpp",
        lines("int seedDepfile() {", "    return 1;", "}"),
        "warnings",
        "",
        "",
        ("-MD", "-MF", "{root}/" + cpp_project.BUILD + "/seed.d", "-std=c++17"),
    ),
    Seed(
        f"{SEEDS}/sys/sys.hpp", header("SEEDS_SYS_HPP", NARROW_HEADER), "warnings", "-Wconversion", "short narrow", None
    ),
    Seed(
        f"{SEEDS}/uses_sys.cpp",
        user("<sys.hpp>"),
        "warnings",
        "",
        "",
        ("-isystem", "{root}/" + f"{SEEDS}/sys", "-std=c++17"),
    ),
    Seed(
        f"{SEEDS}/vendor/vendor.hpp",
        header("SEEDS_VENDOR_HPP", NARROW_HEADER),
        "warnings",
        "-Wconversion",
        "short narrow",
        None,
    ),
    Seed(
        f"{SEEDS}/uses_vendor.cpp",
        user("<vendor.hpp>"),
        "warnings",
        "",
        "",
        ("-I{root}/" + f"{SEEDS}/vendor", "-std=c++17"),
    ),
    Seed(
        f"{SEEDS}/alone.hpp",
        header("SEEDS_ALONE_HPP", NARROW_HEADER),
        "warnings",
        "-Wconversion",
        "short narrow",
        None,
    ),
)
ENTRY_OBJECT = "seed.o"


def section_lines(run: Run, part: str) -> list[str]:
    """Read one part's lines.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        The lines the part printed, none for a part that printed nothing or has no header.
    """
    return _testing.sections(run.output, CHECK).get(part, "").strip("\n").splitlines()


def lines_under(run: Run, part: str, path: str, marker: str, line: int = 0) -> list[str]:
    """Find the lines of one part that begin with a file's path, and its line when given, and hold a marker.

    Args:
        run: The run.
        part: The part's name.
        path: The file's repository path.
        marker: What the line holds.
        line: The 1-based line the finding is located on, or 0 for any.

    Returns:
        The matching lines.
    """
    prefix = f"{path}:{line}:" if line else f"{path}:"
    return [found for found in section_lines(run, part) if found.startswith(prefix) and marker in found]


def prepare(repo: FixtureRepo) -> None:
    """Run the repository's own prepare, as the runner does, so its database exists.

    Args:
        repo: The committed repository.
    """
    config = _config.read(repo.root)
    assert config is not None, "the valid project declares no wise-ci.toml"
    answer = _runner._run_prepare(repo.root, config.prepare)
    assert answer == "passed", f"the repository's prepare was {answer!r}"


def entry(repo: FixtureRepo, path: str, arguments: tuple[str, ...]) -> dict[str, object]:
    """Write a database entry compiling one tracked source with the real compiler.

    Args:
        repo: The repository.
        path: The source's repository path.
        arguments: The arguments before `-c`, `{root}` standing for the repository's root.

    Returns:
        The entry, in the JSON Compilation Database format.
    """
    compiler = shutil.which("g++")
    assert compiler is not None, "g++ is not on PATH"
    root = str(repo.root)
    return {
        "directory": str(repo.root / cpp_project.BUILD),
        "file": str(repo.root / path),
        "arguments": [
            compiler,
            *(word.format(root=root) for word in arguments),
            "-c",
            str(repo.root / path),
            "-o",
            ENTRY_OBJECT,
        ],
    }


def extend(repo: FixtureRepo, entries: list[dict[str, object]]) -> None:
    """Add entries to the database the prepare wrote.

    Args:
        repo: The repository.
        entries: The entries to add.
    """
    path = repo.root / DATABASE
    path.write_text(json.dumps([*json.loads(path.read_text(encoding="utf-8")), *entries]), encoding="utf-8")


def launch_seeds(repo: FixtureRepo, seeds: tuple[Seed, ...]) -> Run:
    """Track the seeds, commit, prepare, add the seeds' own entries and launch `cpp`.

    Args:
        repo: The repository holding the valid project.
        seeds: The seeds to write.

    Returns:
        The run.
    """
    cpp_project.assert_toolchain()
    repo.seed({seed.path: seed.text for seed in seeds})
    repo.commit()
    prepare(repo)
    extend(repo, [entry(repo, seed.path, seed.arguments) for seed in seeds if seed.arguments is not None])
    return repo.launch(CHECK)


class TestWarningSeeds:
    """One launch over the valid project and every `warnings` seed, each with its own database entry."""

    @pytest.fixture(scope="class")
    def repo(self, tmp_path_factory: pytest.TempPathFactory) -> FixtureRepo:
        """Build the valid project, which the run then holds the seeds beside.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The repository.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("cpp-warnings") / "repo")
        fixtures.build_valid(repo)
        return repo

    @pytest.fixture(scope="class")
    def run(self, repo: FixtureRepo) -> Run:
        """Launch `cpp` once over the valid project and every seed.

        Args:
            repo: The repository.

        Returns:
            The run.
        """
        return launch_seeds(repo, WARNINGS)

    def test_the_run_ends_failed_with_the_nine_parts_in_order(self, run: Run) -> None:
        """Every seed fails, so the run is `failed`, and the headers are the nine parts' in order.

        Args:
            run: The run.
        """
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"parts were {run.output!r}"

    def test_the_valid_projects_files_are_in_no_finding(self, run: Run) -> None:
        """No line of any part names a file of the valid project, so no shape it holds is loosened into a finding.

        Args:
            run: The run.
        """
        named = [line for line in run.output.splitlines() if line.startswith(f"{GROUND}/") and "/seeds/" not in line]

        assert named == [], f"the valid project's files were reported: {named!r}"

    @pytest.mark.parametrize("seed", [seed for seed in WARNINGS if seed.marker], ids=lambda seed: Path(seed.path).stem)
    def test_a_seed_fails_warnings_naming_its_file_line_and_option(self, run: Run, seed: Seed) -> None:
        """The seed's file has a `warnings` line at the failing line holding its option, and no other part names it.

        Args:
            run: The run.
            seed: The seed.
        """
        found = lines_under(run, seed.part, seed.path, seed.marker, seed.line)
        elsewhere = [
            part
            for part, text in _testing.sections(run.output, CHECK).items()
            if part != seed.part and seed.path in text
        ]

        assert found, f"{seed.part} held no {seed.marker} line at {seed.path}:{seed.line}:\n{run.output}"
        assert elsewhere == [], f"{seed.path} was also named in {elsewhere!r}"

    def test_a_recorded_dependency_file_in_the_build_tree_is_never_written(self, repo: FixtureRepo, run: Run) -> None:
        """An entry with `-MD -MF <build tree path>` leaves nothing there: the recompile writes its list elsewhere.

        Args:
            repo: The repository.
            run: The run.
        """
        written = repo.root / cpp_project.BUILD / "seed.d"

        assert not written.exists(), f"the recompile wrote {written}; output:\n{run.output}"


class TestOwnLaunches:
    """Rows that change the environment, a declaration or the tracked set: each its own launch."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid project and run its prepare, which each case then changes.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        cpp_project.assert_toolchain()
        self.repo.commit()
        prepare(self.repo)

    def test_the_valid_project_passes_with_every_part_run(self) -> None:
        """The shared project: `passed`, the nine parts in order, and no finding naming any of its files."""
        run = self.repo.launch(CHECK)

        named = [line for line in run.output.splitlines() if line.startswith(f"{GROUND}/")]
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"parts were {run.output!r}"
        assert named == [], f"a finding named the valid project's files: {named!r}"

    def test_a_root_clang_format_that_differs_from_the_floor_fails_floor(self) -> None:
        """A root `.clang-format` with `IndentWidth: 2` is not the shipped floor: `floor` names the file."""
        self.repo.seed(
            {".clang-format": cpp_project.FLOOR.read_text(encoding="utf-8").replace("IndentWidth: 4", "IndentWidth: 2")}
        )
        self.repo.commit()

        run = self.repo.launch(CHECK)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert any(".clang-format" in line for line in section_lines(run, "floor")), f"floor was:\n{run.output}"


class TestWiring(wiring.ConfigWiring, wiring.MiseWiring, wiring.NothingToJudge):
    """The shapes every language check carries, instantiated for `cpp`.

    Attributes:
        CHECK: The check's name.
        NOTHING_LINE: The line printed with nothing to judge, none for this check.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    NOTHING_LINE = None
    build_valid = staticmethod(fixtures.build_valid)

