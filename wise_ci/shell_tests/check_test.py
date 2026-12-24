"""Specifies `shell_tests`: the repository's `.bats` tests run under the pinned bash, a failed or skipped one failing.

The parts are `locations`, `tests`, `skips`, each under a `shell_tests: <part>` header. Bats runs once from the root
over the tracked `.bats` files outside `[tests] system`, in an environment of the check's own with the pinned bash first
on `PATH`. `tests` names each failed or errored case as `<case>: <outcome>`; `skips` names each skipped case. A case's
name is the file's repository-relative path and the test's name joined by `::`.
Nothing is measured: no coverage, no reach.

The valid repository is the shared shell project; the tree of one failing and one skipped test is built once and
launched once, and a row that edits `wise-ci.toml`, the tracked set or the environment keeps its own launch.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from wise_ci import _testing
from wise_ci._junit import Case
from wise_ci._runner import Verdict
from wise_ci._testing import shell_project, wiring
from wise_ci._testing.repo import FixtureRepo, Run, Untracked
from wise_ci.shell_tests import check, fixtures

CHECK = "shell_tests"
PARTS = ("locations", "tests", "skips")
NOTHING_LINE = "shell_tests: no shell tests — no tracked .bats file outside [tests] system."
CASES = "shsrc/cases"
FAILING = f"{CASES}/failing.bats"
FAILING_TEXT = '# A failing test.\n\n@test "fails" {\n  false\n}\n'
NESTED = f"{CASES}/nested/deeper.bats"
OUTSIDE = f"{shell_project.DIRECTORY}/elsewhere/outside.bats"
SKIPPED = f"{CASES}/skipped.bats"
SKIPPED_TEXT = '# A skipped test.\n\n@test "is skipped" {\n  skip "not run"\n}\n'
SYNTAX = f"{CASES}/syntax.bats"
SYNTAX_TEXT = '# A file bats cannot read.\n\n@test "never read" {\n  if\n}\n'
CREDENTIAL = f"{CASES}/token.bats"
CREDENTIAL_TEXT = (
    '# A test of the run\'s environment.\n\n@test "the token is absent" {\n  [[ -z "${GITHUB_TOKEN-}" ]]\n}\n'
)
LEAK = "WISECI_BASH_ENV_LEAK"
BASH_ENV_TEST = f"{CASES}/bash_env.bats"
BASH_ENV_TEXT = (
    f'# A test of the run\'s environment.\n\n@test "bash env is not inherited" {{\n  [[ -z "${{{LEAK}-}}" ]]\n}}\n'
)
SYSTEM_FAILING = f"{shell_project.SYSTEM_DIRECTORY}/failing.bats"
KILLS_THE_FORMATTER = f"{CASES}/kills_the_formatter.bats"
KILLS_THE_FORMATTER_TEXT = """# A test that kills the JUnit formatter of its own run, found through its ancestry.

@test "the formatter of this run is killed" {
  local pid="$$" command queue next children targets=()
  while [[ "${pid}" -gt 1 ]]; do
    command="$(ps -o args= -p "${pid}" || true)"
    if [[ "${command}" == *"--report-formatter"* ]]; then
      break
    fi
    pid="$(ps -o ppid= -p "${pid}" | tr -d ' ')"
  done
  queue=("${pid}")
  while [[ "${#queue[@]}" -gt 0 ]]; do
    next="${queue[0]}"
    queue=("${queue[@]:1}")
    command="$(ps -o args= -p "${next}" || true)"
    if [[ "${command}" == *"bats-format-junit"* ]]; then
      targets+=("${next}")
    fi
    mapfile -t children < <(pgrep -P "${next}" || true)
    queue+=("${children[@]}")
  done
  [[ "${#targets[@]}" -gt 0 ]]
  kill "${targets[@]}"
}
"""


def lines_of(run: Run, part: str) -> list[str]:
    """Read the lines of one part's section.

    Args:
        run: The run.
        part: The part.

    Returns:
        The section's non-empty lines.
    """
    return [line for line in _testing.sections(run.output, CHECK).get(part, "").splitlines() if line]


def names(lines: list[str], path: str, test: str, outcome: str) -> bool:
    """Say whether a section holds the line for a test with an outcome, whole.

    Args:
        lines: The section's lines.
        path: The repository-relative `.bats` file.
        test: The test's name.
        outcome: The outcome.

    Returns:
        True when `<path>::<test>: <outcome>` is a line.
    """
    return f"{path}::{test}: {outcome}" in lines


def path_without_the_pinned_bash() -> str:
    """Build the `PATH` the caller has, less every directory whose `bash` is the pinned one.

    Returns:
        The `PATH`.

    Raises:
        AssertionError: When no other bash remains on it, so a script started through its shebang could not run.
    """
    pin = shell_project.pin()
    kept = []
    for directory in os.environ["PATH"].split(os.pathsep):
        bash = Path(directory) / "bash"
        banner = (
            subprocess.run([bash, "--version"], capture_output=True, text=True, check=False).stdout
            if bash.exists()
            else ""
        )
        if f"version {pin}(" not in banner:
            kept.append(directory)
    path = os.pathsep.join(kept)
    assert shutil.which("bash", path=path) is not None, f"no bash other than {pin} is on PATH {path}"
    return path


@pytest.fixture(scope="class")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """Build and commit the valid repository with one failing and one skipped test, and launch the check once.

    Args:
        tmp_path_factory: The session's temporary directory factory.

    Returns:
        The one launch.
    """
    repo = FixtureRepo(tmp_path_factory.mktemp("tests-tree") / "repo")
    fixtures.build_valid(repo)
    shell_project.assert_toolchain()
    repo.seed({FAILING: FAILING_TEXT, NESTED: FAILING_TEXT, OUTSIDE: FAILING_TEXT, SKIPPED: SKIPPED_TEXT})
    repo.commit()
    return repo.launch(CHECK)


class TestTestsAndSkips:
    """One tree holding one failing and one skipped test, each marker under its own part."""

    def test_a_failing_test_fails_the_run(self, tree: Run) -> None:
        """The failing cases fail the run.

        Args:
            tree: The one launch.
        """
        assert tree.verdict == "failed", f"verdict was {tree.verdict!r}; output:\n{tree.output}\n{tree.stderr}"

    @pytest.mark.parametrize(
        "path",
        [
            pytest.param(FAILING, id="the-first-file-in-bats-argument-order"),
            pytest.param(NESTED, id="a-file-in-a-subdirectory-of-the-first-files-directory"),
            pytest.param(OUTSIDE, id="a-file-outside-the-first-files-directory"),
        ],
    )
    def test_a_failing_case_is_named_by_its_repository_relative_path_wherever_the_file_lies(
        self, tree: Run, path: str
    ) -> None:
        """Bats writes a classname relative to its first file's directory, or absolute outside it; the line is the path.

        Args:
            tree: The one launch.
            path: The failing `.bats` file's repository-relative path.
        """
        found = lines_of(tree, "tests")

        assert names(found, path, "fails", "failed"), f"tests' section was {found}"

    def test_a_skip_fails_skips_naming_it_while_tests_names_no_skipped_case(self, tree: Run) -> None:
        """The skipped case is named under `skips`, and `tests` names no case as skipped.

        Args:
            tree: The one launch.
        """
        assert names(lines_of(tree, "skips"), SKIPPED, "is skipped", "skipped"), (
            f"skips' section was {lines_of(tree, 'skips')}"
        )
        assert not [line for line in lines_of(tree, "tests") if line.endswith(": skipped")], (
            f"tests' section was {lines_of(tree, 'tests')}"
        )


class TestShellTests:
    """`shell_tests` launched over the valid repository, plus the files and environment a case gives it."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        shell_project.assert_toolchain()
        self.repo.commit()

    def test_the_valid_repository_passes_with_every_part_in_order(self) -> None:
        """Every part prints under its own header, in order, and the verdict is passed."""
        run = self.repo.launch(CHECK)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"output:\n{run.output}"

    def test_a_file_bats_cannot_read_is_not_judged_naming_the_exit_status(self) -> None:
        """A `.bats` file with a syntax error ends the run with status 1 and no failed case: not judged, not failed."""
        self.repo.seed({SYNTAX: SYNTAX_TEXT})

        run = self.repo.launch(CHECK)

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert "not judged: bats exited 1" in lines_of(run, "tests"), f"tests' section was {lines_of(run, 'tests')}"

    def test_a_script_started_through_its_shebang_runs_under_the_pinned_bash(self) -> None:
        """With no pinned bash on the caller's `PATH`, the builder's `BASH_VERSION` test still reports the pin."""
        run = self.repo.launch(CHECK, PATH=path_without_the_pinned_bash())

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_github_token_in_the_callers_environment_is_absent_from_a_test(self) -> None:
        """A test reading `GITHUB_TOKEN` finds it unset while the runner holds one."""
        self.repo.seed({CREDENTIAL: CREDENTIAL_TEXT})

        run = self.repo.launch(CHECK, **{"GITHUB_TOKEN": "held-by-the-runner"})

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_bash_env_set_outside_is_not_inherited(self) -> None:
        """A `BASH_ENV` file that exports a variable leaves it unset in a test, so bats did not source it."""
        leak = self.tmp_path / "leak.sh"
        leak.write_text(f"export {LEAK}=1\n")
        self.repo.seed({BASH_ENV_TEST: BASH_ENV_TEXT})

        run = self.repo.launch(CHECK, BASH_ENV=str(leak))

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_failing_test_under_a_stated_system_location_is_not_run(self) -> None:
        """A failing `.bats` under `[tests] system` is left out, so the check passes."""
        self.repo.seed({SYSTEM_FAILING: FAILING_TEXT})

        run = self.repo.launch(CHECK)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_the_same_file_runs_and_fails_when_no_system_location_is_stated(self) -> None:
        """With no `[tests] system` key the key means no location, so the failing `.bats` runs and is named."""
        self.repo.seed({SYSTEM_FAILING: FAILING_TEXT})
        self.repo.remove("wise-ci.toml")

        run = self.repo.launch(CHECK)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert names(lines_of(run, "tests"), SYSTEM_FAILING, "fails", "failed"), (
            f"tests' section was {lines_of(run, 'tests')}"
        )

    def test_an_untracked_failing_test_is_not_run(self) -> None:
        """A failing `.bats` left untracked is no tracked test, so it is not run."""
        self.repo.seed({FAILING: Untracked(FAILING_TEXT)})

        run = self.repo.launch(CHECK)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    @pytest.mark.parametrize(
        "removed",
        [
            pytest.param(
                [shell_project.SCRIPT_TESTS, shell_project.VERSION_TESTS, shell_project.SYSTEM_TESTS],
                id="scripts-and-no-bats-file",
            ),
            pytest.param(
                [shell_project.SCRIPT_TESTS, shell_project.VERSION_TESTS],
                id="every-bats-file-is-under-a-stated-location",
            ),
        ],
    )
    def test_no_tracked_bats_file_outside_the_stated_locations_is_nothing_to_judge(self, removed: list[str]) -> None:
        """Scripts with no tests, and tests only under a stated location, leave nothing to run: not a failure.

        Args:
            removed: The `.bats` files taken out of the valid repository.
        """
        for path in removed:
            self.repo.remove(path)

        run = self.repo.launch(CHECK)

        assert run.verdict == "nothing to judge", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert run.output == f"{NOTHING_LINE}\n", f"standard output was {run.output!r}"


class TestStatus:
    """The `tests` part's status table, with no repository: a captured exit status and the report's cases."""

    @pytest.mark.parametrize(
        ("code", "cases", "verdict", "printed"),
        [
            pytest.param(
                0,
                (Case("a.bats::one", "passed", None), Case("a.bats::two", "skipped", None)),
                Verdict.PASSED,
                [],
                id="exit-0-every-case-passed-or-skipped",
            ),
            pytest.param(
                1,
                (
                    Case("a.bats::one", "failed", None),
                    Case("a.bats::two", "passed", None),
                    Case("b.bats::three", "failed", None),
                ),
                Verdict.FAILED,
                ["a.bats::one: failed", "b.bats::three: failed"],
                id="exit-1-with-failed-cases-in-report-order",
            ),
            pytest.param(
                1,
                (Case("a.bats::one", "passed", None),),
                Verdict.NOT_JUDGED,
                ["not judged: bats exited 1"],
                id="exit-1-with-no-failed-case",
            ),
            pytest.param(0, None, Verdict.NOT_JUDGED, [wiring.NOT_READ_LINE], id="exit-0-with-no-report"),
            pytest.param(
                143,
                None,
                Verdict.NOT_JUDGED,
                ["not judged: bats exited 143", wiring.NOT_READ_LINE],
                id="a-killed-run-with-no-report",
            ),
            pytest.param(
                0,
                (Case("a.bats::one", "error", None),),
                Verdict.FAILED,
                ["a.bats::one: error"],
                id="an-error-case-at-exit-0",
            ),
        ],
    )
    def test_the_status_and_the_cases_give_the_verdict_and_its_lines(
        self,
        capsys: pytest.CaptureFixture[str],
        code: int,
        cases: tuple[Case, ...] | None,
        verdict: Verdict,
        printed: list[str],
    ) -> None:
        """Each exit status and report gives its verdict and the lines `tests` prints, whole and in order.

        Args:
            capsys: Captures what the part prints.
            code: bats' exit status.
            cases: The report's cases, or None when it cannot be read.
            verdict: The expected verdict.
            printed: The expected lines.
        """
        found = check.status(code, cases)

        lines = capsys.readouterr().out.splitlines()
        assert found == verdict, f"verdict was {found!r}, expected {verdict!r}"
        assert lines == printed, f"printed {lines}, expected {printed}"


class TestWiring(wiring.ConfigWiring, wiring.MiseWiring, wiring.JunitWiring, wiring.AbsentLocation):
    """The shapes every test-running check carries, instantiated for `shell_tests`.

    Attributes:
        CHECK: The check's name.
        JUNIT_PART: The part that reads the JUnit report.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    JUNIT_PART = "tests"
    build_valid = staticmethod(fixtures.build_valid)

    def unparseable_report(self) -> None:
        """Arrange one `.bats` test that kills only its own run's JUnit formatter, so the report holds no test case."""
        self.repo.write(KILLS_THE_FORMATTER, KILLS_THE_FORMATTER_TEXT)
