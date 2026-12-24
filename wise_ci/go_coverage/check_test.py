"""Specifies `go_coverage`: every statement of a module's product code is reached by a passing, unskipped test.

The parts run in the order `locations`, `tests`, `skips`, `system tier`, `reach`, each under a `go_coverage: <name>`
header. A clean part prints nothing. The measured run is `go test -race -covermode=atomic -coverpkg=./...` over every
package outside the stated system locations, and test code is told by name, so a file a path word names test code is
outside the population. Each launch holds one family of seeds, each in its own package and each named under its own
part: a reach tree, a tests tree and a skips tree. A build failure in any package stops every test binary, since
`-coverpkg=./...` compiles every package into each, so a build failure has its own launch.
"""

import re
import subprocess
from pathlib import Path

import pytest

from wise_ci import _testing
from wise_ci._testing import go_project, wiring
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.go_coverage import fixtures

CHECK = "go_coverage"
PARTS = ("locations", "tests", "skips", "system tier", "reach")
GOSRC = go_project.DIRECTORY
IMPORT = go_project.MODULE_PATH
RUNNER_ENVIRONMENT = {"GITHUB_TOKEN": "the-runners-value"}
WISE_LINE = re.compile(rf"not judged: .+|{re.escape(go_project.MODULE_PATH)}/\S+: (?:\S+: failed|failed|build failed)")
ABSENT = "absent from the coverage report (not built or not loaded in the measured run)"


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


def go_file(package: str, body: str = "") -> str:
    """Write a Go file of one documented package.

    Args:
        package: The package's name.
        body: Everything after the package clause.

    Returns:
        The file's text.
    """
    return f"// Package {package} is a seed.\npackage {package}\n{body}"


def go_test_file(package: str, body: str) -> str:
    """Write a Go test file of one package.

    Args:
        package: The package's name.
        body: Everything after the imports, which are `testing`.

    Returns:
        The file's text.
    """
    return f'package {package}\n\nimport "testing"\n\n{body}'


def section_lines(run: Run, part: str) -> list[str]:
    """Read one part's lines.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        The lines the part printed, none for a part that printed nothing or has no header.
    """
    return _testing.sections(run.output, CHECK).get(part, "").strip("\n").splitlines()


def wise_lines(run: Run, part: str = "tests") -> list[str]:
    """Pick the lines wise-ci wrote in a part, never go's own text.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        The part's `<package>: <Test>: failed`, `<package>: failed`, `<package>: build failed` and not-judged lines, in
        the order printed.
    """
    return [line for line in section_lines(run, part) if WISE_LINE.fullmatch(line)]


def lines_with_nothing_after(run: Run, part: str = "tests") -> list[str]:
    """Find wise-ci's lines in a part that no line of the tool's own text follows.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        Each such line.
    """
    lines = section_lines(run, part)
    return [
        line
        for place, line in enumerate(lines)
        if WISE_LINE.fullmatch(line) and (place + 1 == len(lines) or WISE_LINE.fullmatch(lines[place + 1]))
    ]


UNREACHED = go_file(
    "unreached",
    "\n// Used is called by the test.\nfunc Used() int {\n\treturn 1\n}\n\n"
    "// Unused is called by none.\nfunc Unused() int {\n\treturn 2\n}\n",
)
UNREACHED_TEST = go_test_file(
    "unreached", 'func TestUsed(t *testing.T) {\n\tif Used() != 1 {\n\t\tt.Fatal("Used")\n\t}\n}\n'
)
ZERO_PACKAGE = go_file(
    "zeropkg", "\n// Idle is called by no test, and no test imports the package.\nfunc Idle() int {\n\treturn 3\n}\n"
)
BUILT_OUT = "//go:build never\n\n" + go_file(
    "builtout", "\n// Never is built out by a tag.\nfunc Never() int {\n\treturn 4\n}\n"
)
BUILT_OUT_LIVE = go_file("builtout")
DECLARATIONS = go_file(
    "decls",
    '\n// Name is a constant.\nconst Name = "decls"\n\n// Pair holds two numbers.\ntype Pair struct{ A, B int }\n',
)
REACHED_BY_OTHER = go_file(
    "reachedb", "\n// Reached is called by another package's test.\nfunc Reached() int {\n\treturn 5\n}\n"
)
REACHING = go_file("reacheda")
REACHING_TEST = (
    f'package reacheda\n\nimport (\n\t"testing"\n\n\t"{IMPORT}/reachedb"\n)\n\n'
    'func TestReach(t *testing.T) {\n\tif reachedb.Reached() != 5 {\n\t\tt.Fatal("Reached")\n\t}\n}\n'
)
SYSTEM_REACH = go_file("sysreach", "\n// Hit is called only by a system-tier test.\nfunc Hit() int {\n\treturn 6\n}\n")
SYSTEM_REACH_TEST = (
    f'package systemtest\n\nimport (\n\t"testing"\n\n\t"{IMPORT}/sysreach"\n)\n\n'
    'func TestHit(t *testing.T) {\n\tif sysreach.Hit() != 6 {\n\t\tt.Fatal("Hit")\n\t}\n}\n'
)
NESTED = go_file(
    "nested",
    "\n// Used is called by the test.\nfunc Used() int {\n\treturn 7\n}\n\n"
    "// Unused is called by none.\nfunc Unused() int {\n\treturn 8\n}\n",
)
NESTED_TEST = go_test_file("nested", 'func TestUsed(t *testing.T) {\n\tif Used() != 7 {\n\t\tt.Fatal("Used")\n\t}\n}\n')
MOCKS = go_file("mocks", "\n// Idle is called by no test.\nfunc Idle() int {\n\treturn 9\n}\n")
MOCK_CLIENT = go_file("client", "\n// Idle is called by no test.\nfunc Idle() int {\n\treturn 10\n}\n")
CANARY = go_file(
    "canarytest",
    '\n// Name is a constant.\nconst Name = "canary"\n\n// Idle is called by no test.\nfunc Idle() int {\n\treturn 11\n}\n',
)
CANARY_USER = go_file("canaryuser")
CANARY_USER_TEST = (
    f'package canaryuser\n\nimport (\n\t"testing"\n\n\t"{IMPORT}/canarytest"\n)\n\n'
    'func TestName(t *testing.T) {\n\tif canarytest.Name == "" {\n\t\tt.Fatal("Name")\n\t}\n}\n'
)
REACH_FILES = {
    f"{GOSRC}/unreached/unreached.go": UNREACHED,
    f"{GOSRC}/unreached/unreached_test.go": UNREACHED_TEST,
    f"{GOSRC}/zeropkg/zeropkg.go": ZERO_PACKAGE,
    f"{GOSRC}/builtout/builtout.go": BUILT_OUT,
    f"{GOSRC}/builtout/live.go": BUILT_OUT_LIVE,
    f"{GOSRC}/decls/decls.go": DECLARATIONS,
    f"{GOSRC}/reachedb/reachedb.go": REACHED_BY_OTHER,
    f"{GOSRC}/reacheda/reacheda.go": REACHING,
    f"{GOSRC}/reacheda/reacheda_test.go": REACHING_TEST,
    f"{GOSRC}/sysreach/sysreach.go": SYSTEM_REACH,
    f"{GOSRC}/systemtest/reach_test.go": SYSTEM_REACH_TEST,
    f"{GOSRC}/nested/nested.go": NESTED,
    f"{GOSRC}/nested/nested_test.go": NESTED_TEST,
    f"{GOSRC}/mocks/mocks.go": MOCKS,
    f"{GOSRC}/client/mock_client.go": MOCK_CLIENT,
    f"{GOSRC}/canarytest/canarytest.go": CANARY,
    f"{GOSRC}/canaryuser/canaryuser.go": CANARY_USER,
    f"{GOSRC}/canaryuser/canaryuser_test.go": CANARY_USER_TEST,
}
FAILING_TEST = go_test_file("failing", 'func TestFails(t *testing.T) {\n\tt.Fatal("this test fails")\n}\n')
SUBTEST_FAILING = go_test_file(
    "subfail",
    'func TestParent(t *testing.T) {\n\tt.Run("child", func(t *testing.T) {\n\t\tt.Fatal("the child fails")\n\t})\n}\n',
)
TESTMAIN_EXIT = (
    'package mainexit\n\nimport (\n\t"os"\n\t"testing"\n)\n\nfunc TestMain(m *testing.M) {\n\tm.Run()\n\tos.Exit(1)\n}\n\n'
    "func TestFine(t *testing.T) {}\n"
)
RACY = go_test_file(
    "racy",
    "func TestRace(t *testing.T) {\n\tvar n int\n\tdone := make(chan struct{})\n\tgo func() {\n\t\tn++\n\t\tclose(done)\n\t}()\n"
    "\tn++\n\t<-done\n}\n",
)
SKIPPING = go_test_file(
    "skipper",
    'func TestSkipTop(t *testing.T) {\n\tt.Skip("skipped at the top")\n}\n\nfunc TestSkips(t *testing.T) {\n'
    '\tt.Run("kid", func(t *testing.T) {\n\t\tt.Skip("skipped inside")\n\t})\n}\n',
)
BUILD_BROKEN = go_file("broken", '\nvar Number int = "not a number"\n')
ENVIRONMENT_TEST = (
    'package tokencheck\n\nimport (\n\t"os"\n\t"testing"\n)\n\n'
    'func TestNoToken(t *testing.T) {\n\tif os.Getenv("GITHUB_TOKEN") != "" {\n\t\tt.Fatal("the token reached the test")\n\t}\n}\n'
)

UNREADABLE_PROFILE_TEST = (
    'package corrupt\n\nimport (\n\t"flag"\n\t"os"\n\t"testing"\n)\n\n'
    "func TestMain(m *testing.M) {\n\tcode := m.Run()\n"
    '\t_ = os.WriteFile(flag.Lookup("test.coverprofile").Value.String(), []byte("not a profile\\n"), 0o600)\n'
    "\tos.Exit(code)\n}\n\n"
    'func TestRuns(t *testing.T) {\n\tif Count() != 4 {\n\t\tt.Fatal("Count")\n\t}\n}\n'
)


class TestReachTree:
    """One launch over the valid module and every reach seed: each row reads its own file's lines."""

    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory: pytest.TempPathFactory) -> Run:
        """Build the valid module beside the reach seeds, commit and launch `go_coverage` once.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("go-reach-tree") / "repo")
        fixtures.build_valid(repo)
        go_project.assert_toolchain()
        repo.seed(REACH_FILES)
        repo.seed({f"{GOSRC}/nested/go.mod": f"module {IMPORT}/nested\n\ngo {go_project.pin(go_project.GO_PIN)}\n"})
        repo.commit()
        return repo.launch(CHECK)

    def test_the_run_fails_with_the_five_parts_in_order_and_only_reach_has_findings(self, run: Run) -> None:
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
        ("path", "text", "needle"),
        [
            pytest.param(f"{GOSRC}/unreached/unreached.go", UNREACHED, "return 2", id="an-unreached-statement"),
            pytest.param(f"{GOSRC}/zeropkg/zeropkg.go", ZERO_PACKAGE, "return 3", id="a-package-no-test-imports"),
            pytest.param(f"{GOSRC}/sysreach/sysreach.go", SYSTEM_REACH, "return 6", id="reached-only-by-a-system-test"),
            pytest.param(f"{GOSRC}/nested/nested.go", NESTED, "return 8", id="in-a-nested-module"),
            pytest.param(f"{GOSRC}/canarytest/canarytest.go", CANARY, "return 11", id="a-package-only-tests-import"),
        ],
    )
    def test_a_block_no_measured_test_reaches_fails_reach_naming_the_file_and_the_line(
        self, run: Run, path: str, text: str, needle: str
    ) -> None:
        """The block's start line is the line of its first statement: `describe`'s line, whole, in the `reach` section.

        Args:
            run: The run.
            path: The file's repository path.
            text: The file's text.
            needle: What the line of the block's start holds.
        """
        expected = f"{path}:{at(text, needle)}: line not reached"

        assert expected in section_lines(run, "reach"), f"reach was:\n{run.output}"

    def test_a_file_built_out_by_a_tag_fails_reach_as_absent(self, run: Run) -> None:
        """A file `//go:build never` is never built, so it is absent from the profile and fails whole.

        Args:
            run: The run.
        """
        expected = f"{GOSRC}/builtout/builtout.go: {ABSENT}"

        assert expected in section_lines(run, "reach"), f"reach was:\n{run.output}"

    @pytest.mark.parametrize(
        "path",
        [
            pytest.param(f"{GOSRC}/decls/decls.go", id="a-file-with-only-declarations"),
            pytest.param(f"{GOSRC}/reachedb/reachedb.go", id="reached-only-by-another-packages-test"),
            pytest.param(f"{GOSRC}/mocks/mocks.go", id="a-mocks-package"),
            pytest.param(f"{GOSRC}/client/mock_client.go", id="a-mock-client-file"),
        ],
    )
    def test_a_file_that_is_reached_has_no_statement_or_is_test_code_by_name_is_not_named_in_reach(
        self, run: Run, path: str
    ) -> None:
        """No line of any part names the file.

        Args:
            run: The run.
            path: The file's repository path.
        """
        named = [line for line in run.output.splitlines() if line.startswith(f"{path}:")]

        assert named == [], f"{path} was named: {named!r}"


class TestTestsTree:
    """One launch over the valid module and one failing package of each form: each row reads its own lines."""

    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory: pytest.TempPathFactory) -> Run:
        """Build the valid module beside the failing packages, commit and launch `go_coverage` once.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("go-tests-tree") / "repo")
        fixtures.build_valid(repo)
        go_project.assert_toolchain()
        repo.seed(
            {
                f"{GOSRC}/failing/failing_test.go": FAILING_TEST,
                f"{GOSRC}/subfail/subfail_test.go": SUBTEST_FAILING,
                f"{GOSRC}/mainexit/mainexit_test.go": TESTMAIN_EXIT,
                f"{GOSRC}/racy/racy_test.go": RACY,
            }
        )
        repo.commit()
        return repo.launch(CHECK)

    def test_tests_holds_each_failed_test_and_package_once_in_the_order_go_reports_them(self, run: Run) -> None:
        """One line per `fail` event, whole: a package with a failed test adds no `<package>: failed` of its own.

        Args:
            run: The run.
        """
        expected = [
            f"{IMPORT}/failing: TestFails: failed",
            f"{IMPORT}/mainexit: failed",
            f"{IMPORT}/racy: TestRace: failed",
            f"{IMPORT}/subfail: TestParent/child: failed",
            f"{IMPORT}/subfail: TestParent: failed",
        ]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert wise_lines(run) == expected, f"tests was:\n{run.output}"

    def test_each_failure_line_is_followed_by_the_tools_own_text(self, run: Run) -> None:
        """A test's line is followed by its output events, and a package's by the package's own output.

        Args:
            run: The run.
        """
        assert lines_with_nothing_after(run) == [], f"lines with no text after them:\n{run.output}"


class TestSkipsTree:
    """One launch over the valid module and one package that skips in each form."""

    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory: pytest.TempPathFactory) -> Run:
        """Build the valid module beside the skipping package, commit and launch `go_coverage` once.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("go-skips-tree") / "repo")
        fixtures.build_valid(repo)
        go_project.assert_toolchain()
        repo.seed({f"{GOSRC}/skipper/skipper_test.go": SKIPPING})
        repo.commit()
        return repo.launch(CHECK)

    @pytest.mark.parametrize(
        "name",
        [pytest.param("TestSkipTop", id="a-skipped-test"), pytest.param("TestSkips/kid", id="a-skipped-subtest")],
    )
    def test_a_skipped_test_fails_skips_naming_the_package_and_the_test(self, run: Run, name: str) -> None:
        """Any `skip` event fails `skips`, as one whole line.

        Args:
            run: The run.
            name: The test's name as `go test` reports it.
        """
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert f"{IMPORT}/skipper: {name}: skipped" in section_lines(run, "skips"), f"skips was:\n{run.output}"


class TestOwnLaunches:
    """Rows that change the environment, the `PATH`, `wise-ci.toml` or the tracked set: each its own launch."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid module, which each case then changes.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        go_project.assert_toolchain()
        self.repo.commit()

    def launch(self, files: dict[str, str | bytes | None], **env: str) -> Run:
        """Seed the files over the valid module, commit and launch `go_coverage`.

        Args:
            files: The files to write, or None to remove.
            **env: Variables set over the repository's environment.

        Returns:
            The run.
        """
        self.repo.seed(files)
        self.repo.commit()
        return self.repo.launch(CHECK, **env)

    def test_the_valid_module_passes_and_every_part_prints_nothing(self) -> None:
        """Every statement is reached by a passing test, the system tier ran nothing measured and nothing is skipped."""
        run = self.repo.launch(CHECK)

        found = _testing.sections(run.output, CHECK)
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(found) == list(PARTS), f"parts printed were {list(found)!r}"
        assert all(not text.strip() for text in found.values()), f"a part printed:\n{run.output}"

    def test_a_system_location_package_a_measured_test_imports_fails_the_system_tier(self) -> None:
        """A package under `gosrc/systemtest/` that a measured test calls ran in the measured run."""
        run = self.launch(
            {
                f"{GOSRC}/systemtest/helper/helper.go": go_file(
                    "helper", "\n// Help helps.\nfunc Help() int {\n\treturn 12\n}\n"
                ),
                f"{GOSRC}/helped/helped.go": go_file("helped"),
                f"{GOSRC}/helped/helped_test.go": (
                    f'package helped\n\nimport (\n\t"testing"\n\n\t"{IMPORT}/systemtest/helper"\n)\n\n'
                    'func TestHelp(t *testing.T) {\n\tif helper.Help() != 12 {\n\t\tt.Fatal("Help")\n\t}\n}\n'
                ),
            }
        )

        expected = f"{GOSRC}/systemtest/helper/helper.go: a system-tier file ran in the measured run"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert expected in section_lines(run, "system tier"), f"system tier was:\n{run.output}"

    def test_a_path_with_go_and_git_and_no_c_compiler_is_not_judged_naming_the_module_and_the_status(self) -> None:
        """`go test -race` needs cgo, so with no compiler on the `PATH` it exits 2 with no event stream."""
        path = _testing.isolated_path(self.tmp_path / "go-and-git", ["go", "git"])

        run = self.repo.launch(CHECK, PATH=path)

        lines = section_lines(run, "tests")
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines == [
            f"not judged: {go_project.GO_MOD}: go test exited 2",
            "go: -race requires cgo; enable cgo by setting CGO_ENABLED=1",
        ], f"tests was {lines!r}"

    def test_a_go_test_exiting_one_with_no_failed_test_is_not_judged_and_adds_nothing_to_the_other_parts(self) -> None:
        """A `TestMain` that overwrites its profile makes `go test` exit 1 with every package `ok`: nothing names a fault."""
        files = {
            f"{GOSRC}/corrupt/corrupt.go": go_file(
                "corrupt", "\n// Count counts.\nfunc Count() int {\n\treturn 4\n}\n"
            ),
            f"{GOSRC}/corrupt/corrupt_test.go": UNREADABLE_PROFILE_TEST,
        }
        self.repo.seed(files)
        self.repo.commit()
        profile = self.tmp_path / "profile.out"
        went = subprocess.run(
            ["go", "test", f"-coverprofile={profile}", "./corrupt/"],
            cwd=self.repo.root / GOSRC,
            capture_output=True,
            text=True,
            check=False,
        )
        assert "test wrote malformed coverage profile" in went.stdout + went.stderr, (
            f"go's output did not hold the malformed-profile line:\n{went.stdout}\n{went.stderr}"
        )

        run = self.repo.launch(CHECK)

        lines = section_lines(run, "tests")
        found = _testing.sections(run.output, CHECK)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == f"not judged: {go_project.GO_MOD}: go test exited 1", f"tests was {lines!r}"
        assert len(lines) >= 2, f"go's own text did not follow the line: {lines!r}"
        for part in ("skips", "system tier", "reach"):
            assert f"{GOSRC}/" not in found.get(part, ""), f"{part} named the module's files:\n{run.output}"

    def test_github_token_is_absent_from_a_test_while_the_runner_holds_one(self) -> None:
        """The runner's `GITHUB_TOKEN` is dropped from every child, so a test that fails on it passes."""
        run = self.launch({f"{GOSRC}/tokencheck/tokencheck_test.go": ENVIRONMENT_TEST}, **RUNNER_ENVIRONMENT)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_callers_goflags_tags_does_not_compile_in_a_failing_test_behind_that_tag(self) -> None:
        """`GOFLAGS=-tags=x` in the caller's environment is dropped, so a test behind `//go:build x` is not built."""
        run = self.launch(
            {
                f"{GOSRC}/tagged/tagged.go": go_file("tagged"),
                f"{GOSRC}/tagged/tagged_test.go": "//go:build x\n\n"
                + go_test_file("tagged", 'func TestBehindTheTag(t *testing.T) {\n\tt.Fatal("built with the tag")\n}\n'),
            },
            GOFLAGS="-tags=x",
        )

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_product_code_location_makes_a_file_under_it_product_code(self) -> None:
        """`[tests] product-code = ["gosrc/mocks"]`: the mocks package's unreached statement fails `reach`."""
        self.repo.seed({f"{GOSRC}/mocks/mocks.go": MOCKS})
        self.repo.declare_key("tests", "product-code", [f"{GOSRC}/mocks"])
        self.repo.commit()

        run = self.repo.launch(CHECK)

        expected = f"{GOSRC}/mocks/mocks.go:{at(MOCKS, 'return 9')}: line not reached"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert expected in section_lines(run, "reach"), f"reach was:\n{run.output}"

    def test_a_go_mod_that_go_list_cannot_read_is_not_judged_under_tests_and_adds_nothing_to_the_other_parts(
        self,
    ) -> None:
        """`go list` exits 1 over it: the line is in `tests`, another module is still judged, and nothing is absent."""
        run = self.launch(
            {
                "broken/go.mod": "this is not a go.mod {\n",
                "broken/main.go": go_file("broken"),
                "skipmod/go.mod": f"module example.com/skipmod\n\ngo {go_project.pin(go_project.GO_PIN)}\n",
                "skipmod/skipmod.go": go_file("skipmod"),
                "skipmod/skipmod_test.go": go_test_file(
                    "skipmod", 'func TestSkipped(t *testing.T) {\n\tt.Skip("skipped")\n}\n'
                ),
            }
        )

        named = [
            line for part in ("skips", "system tier", "reach") for line in section_lines(run, part) if "broken/" in line
        ]
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert "not judged: broken/go.mod: go list exited 1" in wise_lines(run), f"tests was:\n{run.output}"
        assert "example.com/skipmod: TestSkipped: skipped" in section_lines(run, "skips"), f"skips was:\n{run.output}"
        assert named == [], f"the module whose list failed was named: {named!r}"

    def test_a_package_that_does_not_build_fails_tests_with_one_build_failed_line_then_the_compilers_text(self) -> None:
        """A build failure stops every test binary, yet `tests` names the broken package once, suffix and all."""
        run = self.launch({f"{GOSRC}/broken/broken.go": BUILD_BROKEN})

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert wise_lines(run) == [f"{IMPORT}/broken: build failed"], f"tests was:\n{run.output}"
        assert lines_with_nothing_after(run) == [], f"nothing followed the line:\n{run.output}"
        assert any("broken.go" in line for line in section_lines(run, "tests")), (
            f"the compiler's error did not name the file:\n{run.output}"
        )


class TestWiring(
    wiring.ConfigWiring,
    wiring.NothingToJudge,
    wiring.GoModule,
    wiring.AbsentLocation,
    wiring.CoverageKeys,
    wiring.UntouchedTree,
):
    """The shapes every coverage check carries, instantiated for `go_coverage`.

    Attributes:
        CHECK: The check's name.
        NOTHING_LINE: The line printed with nothing to judge, none for this check.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    NOTHING_LINE = None
    build_valid = staticmethod(fixtures.build_valid)
