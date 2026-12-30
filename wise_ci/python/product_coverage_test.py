"""Specifies which tracked Python paths the coverage check treats as test code, by the organization standard's rule."""

import subprocess
from pathlib import Path

import pytest

from wise_ci.python import product_coverage
from wise_ci.python.product_coverage import is_test_code, stated_product_code, stated_system_tests, stated_test_code

# standards/README.md LANG-17 table row: the worked examples of a path that names test code.
LANG_17_EXAMPLES = ("labgrid_mock.py", "_testing/repo.py", "fixtures.py", "tests/helpers.py")
# standards/python.md: "A `conftest.py`, which pytest loads for tests alone, is the test framework's file (LANG-17)."
CONFTEST_PATHS = ("conftest.py", "wise_ci/arch/conftest.py")
# standards/README.md LANG-17 table row: "in any case, is a word of its tracked path".
ANY_CASE_PATHS = ("Tests/helpers.py", "FIXTURES.py")
# standards/README.md LANG-17 table row: a test word must be "a word of its tracked path", so a longer word holding
# one, and a path with none, are product code; LANG-17 text: "all other code is product code".
PRODUCT_PATHS = ("latest.py", "wise_ci/attest.py", "wise_ci/python/check.py", "wise_ci/_steps.py")

# standards/README.md LANG-17 table row: "A file the repository states as product code is product code whatever its
# path".
STATED = ("wisebench/fixtures",)
NONE_STATED: tuple[str, ...] = ()


@pytest.mark.parametrize("path", [*LANG_17_EXAMPLES, *CONFTEST_PATHS, *ANY_CASE_PATHS])
def test_a_path_the_standard_names_as_test_code_is_test_code(path: str) -> None:
    """A path the standard's LANG-17 examples, its `conftest.py` sentence or its any-case clause name is test code.

    Args:
        path: The tracked path.
    """
    assert is_test_code(path, NONE_STATED, ()), f"{path} is product code, but the standard names it test code"


@pytest.mark.parametrize("path", PRODUCT_PATHS)
def test_a_path_that_only_resembles_test_code_is_product_code(path: str) -> None:
    """A path whose words are not a test word, though a longer word holds one, is product code.

    Args:
        path: The tracked path.
    """
    assert not is_test_code(path, NONE_STATED, ()), f"{path} is test code, but the standard names no test word in it"


@pytest.mark.parametrize("path", ["wisebench/fixtures/board.py", "wisebench/fixtures"])
def test_a_path_the_repository_states_as_product_code_is_product_code(path: str) -> None:
    """A path under, or equal to, an entry of the repository's `[tests] product-code` list is product code.

    Args:
        path: The tracked path.
    """
    assert not is_test_code(path, STATED, ()), f"{path} is test code, but the repository states it product code"


@pytest.mark.parametrize("path", ["other/fixtures/board.py", "wisebench/fixtures_extra/board.py"])
def test_a_path_the_repository_does_not_state_is_still_test_code(path: str) -> None:
    """A fixtures path outside every stated entry stays test code, an entry matching whole path segments only.

    Args:
        path: The tracked path.
    """
    assert is_test_code(path, STATED, ()), f"{path} is product code, but the repository does not state it"


TRACKED = ["wisebench/fixtures/board.py", "app.py"]


def test_a_listed_entry_that_matches_a_tracked_file_is_returned() -> None:
    """The entries of a well-formed `[tests] product-code` list that each match a tracked path are returned."""
    assert stated_product_code({"tests": {"product-code": ["wisebench/fixtures"]}}, TRACKED) == ("wisebench/fixtures",)


def test_no_list_states_nothing() -> None:
    """A `wise-ci.toml` with no `[tests] product-code` states no product code."""
    assert stated_product_code({}, TRACKED) == ()


@pytest.mark.parametrize("value", ["wisebench/fixtures", [1], {"a": "b"}])
def test_a_value_that_is_not_a_list_of_strings_is_refused(value: object) -> None:
    """A `[tests] product-code` value that is not a list of strings is refused.

    Args:
        value: The configured value.
    """
    with pytest.raises(ValueError, match="not a list of strings"):
        stated_product_code({"tests": {"product-code": value}}, TRACKED)


@pytest.mark.parametrize("entry", ["wisebench/fixture", "gone/fixtures"])
def test_an_entry_that_matches_no_tracked_file_is_refused_by_name(entry: str) -> None:
    """An entry matching no tracked path, a partial segment included, is a stale record and is refused naming it.

    Args:
        entry: The configured entry.
    """
    with pytest.raises(ValueError, match=entry):
        stated_product_code({"tests": {"product-code": [entry]}}, TRACKED)


def test_a_listed_system_location_that_matches_a_tracked_file_is_returned() -> None:
    """The entries of a well-formed `[tests] system` list that each match a tracked path are returned."""
    assert stated_system_tests({"tests": {"system": ["wisebench"]}}, TRACKED) == ("wisebench",)


@pytest.mark.parametrize("config", [{}, {"tests": {"system": []}}])
def test_no_system_list_or_an_empty_one_states_no_system_tests(config: dict[str, object]) -> None:
    """An absent `[tests] system` and `system = []` both state no system tests.

    Args:
        config: The parsed `wise-ci.toml`.
    """
    assert stated_system_tests(config, TRACKED) == ()


@pytest.mark.parametrize("value", ["wisebench", [1], {"a": "b"}])
def test_a_system_value_that_is_not_a_list_of_strings_is_refused(value: object) -> None:
    """A `[tests] system` value that is not a list of strings is refused.

    Args:
        value: The configured value.
    """
    with pytest.raises(ValueError, match="not a list of strings"):
        stated_system_tests({"tests": {"system": value}}, TRACKED)


@pytest.mark.parametrize("entry", ["wisebench/fixture", "gone/system"])
def test_a_system_location_that_matches_no_tracked_file_is_refused_by_name(entry: str) -> None:
    """A location matching no tracked path, a partial segment included, is refused naming it.

    Args:
        entry: The configured entry.
    """
    with pytest.raises(ValueError, match=entry):
        stated_system_tests({"tests": {"system": [entry]}}, TRACKED)


class MockRun:
    """A mock of `subprocess.run` that records each command and gives the two pytest runs a chosen status each.

    Only `coverage run` carries `measured_status`; combine and report pass.
    """

    def __init__(
        self, unmeasured_status: int, tracked: str = "app.py\0system/release_test.py\0", measured_status: int = 0
    ) -> None:
        """Keep the status the unmeasured run gives, the status of the run under coverage and the files listed.

        Args:
            unmeasured_status: The exit status of the run that is not under coverage.
            tracked: The output of `git ls-files -z`.
            measured_status: The exit status of the pytest run under coverage.
        """
        self.measured_status = measured_status
        self.unmeasured_status = unmeasured_status
        self.tracked = tracked
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        """Record the command and answer it.

        Args:
            command: The command.

        Returns:
            The tracked files for `git ls-files`, else the status the command's kind is given.
        """
        self.commands.append(command)
        if command[0] == "git":
            return subprocess.CompletedProcess(command, 0, self.tracked, "")
        status = self.measured_status if self.subcommand(command) == "run" else 0
        if "coverage" not in command:
            status = self.unmeasured_status
        return subprocess.CompletedProcess(command, status, "", "")

    @staticmethod
    def subcommand(command: list[str]) -> str | None:
        """Name the coverage subcommand a command runs.

        Args:
            command: The command.

        Returns:
            The word after `coverage`, or None for a command that does not run coverage.
        """
        return command[command.index("coverage") + 1] if "coverage" in command else None

    def subcommands(self) -> list[str | None]:
        """List the coverage subcommand of each recorded command.

        Returns:
            One entry per command, None where it runs no coverage.
        """
        return [self.subcommand(command) for command in self.commands]


@pytest.fixture
def system_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A working directory whose `wise-ci.toml` states `system` as the system tests.

    Args:
        tmp_path: The case's temporary directory.
        monkeypatch: The case's patcher.

    Returns:
        The directory.
    """
    (tmp_path / "wise-ci.toml").write_text('[tests]\nsystem = ["system"]\n')
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_a_stated_system_location_is_ignored_by_the_measured_run_and_run_apart(
    system_repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The measured pytest run ignores the stated location; a second run, not under coverage, runs only it.

    Args:
        system_repo: The working directory.
        monkeypatch: The case's patcher.
    """
    mock_run = MockRun(unmeasured_status=0)
    monkeypatch.setattr(subprocess, "run", mock_run)

    assert product_coverage.main("coverage.toml") == 0
    measured = next(command for command in mock_run.commands if mock_run.subcommand(command) == "run")
    unmeasured = mock_run.commands[-1]
    assert "--ignore=system" in measured, f"measured run: {measured}"
    assert "coverage" not in unmeasured and unmeasured[-1] == "system", f"unmeasured run: {unmeasured}"


def test_a_failing_unmeasured_system_run_fails_the_check(system_repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The check fails when the run of the stated system tests fails, the measured run passing.

    Args:
        system_repo: The working directory.
        monkeypatch: The case's patcher.
    """
    monkeypatch.setattr(subprocess, "run", MockRun(unmeasured_status=1))

    assert product_coverage.main("coverage.toml") == 1


NO_PRODUCT = ('[tests]\ntest-code = ["tools"]\n', "tools/gate.py\0")
PRODUCT = ("", "app.py\0")
PRODUCT_AND_TEST_CODE = (NO_PRODUCT[0], "app.py\0tools/gate.py\0")
NO_PRODUCT_WITH_SYSTEM = (
    '[tests]\ntest-code = ["tools"]\nsystem = ["system"]\n',
    "tools/gate.py\0system/release_test.py\0",
)
PYTEST_NO_TESTS_COLLECTED = 5


@pytest.mark.parametrize(
    ("repo", "measured_status", "unmeasured_status", "exit_status", "included"),
    [
        (NO_PRODUCT, 0, 0, 0, []),
        (NO_PRODUCT, PYTEST_NO_TESTS_COLLECTED, 0, 0, []),
        (NO_PRODUCT, 1, 0, 1, []),
        (PRODUCT, PYTEST_NO_TESTS_COLLECTED, 0, 1, ["--include=app.py"]),
        (PRODUCT_AND_TEST_CODE, 0, 0, 0, ["--include=app.py"]),
        (NO_PRODUCT_WITH_SYSTEM, 0, PYTEST_NO_TESTS_COLLECTED, 1, []),
    ],
    ids=[
        "no product, tests pass: no report",
        "no product, no test collected: forgiven",
        "no product, a test fails: fails",
        "product, no test collected: fails",
        "product and test code: report over the product only",
        "no product, system location collecting nothing: fails",
    ],
)
def test_the_check_reports_over_the_product_and_forgives_no_test_collected_only_with_no_product(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    repo: tuple[str, str],
    measured_status: int,
    unmeasured_status: int,
    exit_status: int,
    included: list[str],
) -> None:
    """With no product file the tests run and no report is made, and pytest collecting no test is not a failure.

    Args:
        tmp_path: The case's temporary directory.
        monkeypatch: The case's patcher.
        repo: The `wise-ci.toml` text and the output of `git ls-files -z`.
        measured_status: The exit status of the pytest run under coverage.
        unmeasured_status: The exit status of the stated system tests' run.
        exit_status: The check's exit status.
        included: The `--include` argument of each coverage report made.
    """
    config, tracked = repo
    (tmp_path / "wise-ci.toml").write_text(config)
    monkeypatch.chdir(tmp_path)
    mock_run = MockRun(unmeasured_status, tracked, measured_status)
    monkeypatch.setattr(subprocess, "run", mock_run)

    result = product_coverage.main("coverage.toml")

    assert result == exit_status, f"exit status {result}, expected {exit_status}: {mock_run.commands}"
    assert mock_run.subcommands().count("run") == 1, f"no run under coverage: {mock_run.commands}"
    reported = [command[-1] for command in mock_run.commands if mock_run.subcommand(command) == "report"]
    assert reported == included, f"reports over {reported}, expected {included}"


@pytest.mark.parametrize("path", ["gates/check_x.py", "gates"])
def test_a_path_the_repository_states_as_test_code_is_test_code(path: str) -> None:
    """A path under, or equal to, an entry of `[tests] test-code` is test code though no word of it says so.

    Args:
        path: The tracked path.
    """
    assert is_test_code(path, NONE_STATED, ("gates",)), (
        f"{path} is product code, but the repository states it test code"
    )


def test_a_path_stated_as_product_code_stays_product_code_over_a_test_code_entry() -> None:
    """The product-code statement is read first, as the standard's rule says a stated file is product code."""
    assert not is_test_code("wisebench/fixtures/board.py", STATED, ("wisebench",))


def test_a_listed_test_code_entry_that_matches_a_tracked_file_is_returned() -> None:
    """The entries of a well-formed `[tests] test-code` list that each match a tracked path are returned."""
    assert stated_test_code({"tests": {"test-code": ["app.py"]}}, TRACKED, NONE_STATED) == ("app.py",)


def test_no_test_code_list_states_nothing() -> None:
    """A `wise-ci.toml` with no `[tests] test-code` states no test code."""
    assert stated_test_code({}, TRACKED, NONE_STATED) == ()


@pytest.mark.parametrize("value", ["app.py", [1]])
def test_a_test_code_value_that_is_not_a_list_of_strings_is_refused(value: object) -> None:
    """A `[tests] test-code` value that is not a list of strings is refused.

    Args:
        value: The configured value.
    """
    with pytest.raises(ValueError, match="not a list of strings"):
        stated_test_code({"tests": {"test-code": value}}, TRACKED, NONE_STATED)


def test_a_test_code_entry_that_matches_no_tracked_file_is_refused_by_name() -> None:
    """An entry matching no tracked path is a stale record and is refused naming it."""
    with pytest.raises(ValueError, match="gone/gates"):
        stated_test_code({"tests": {"test-code": ["gone/gates"]}}, TRACKED, NONE_STATED)


def test_a_path_stated_as_both_test_code_and_product_code_is_refused_naming_it() -> None:
    """A tracked path under an entry of each list is refused."""
    with pytest.raises(ValueError, match="app.py is stated under both"):
        stated_test_code({"tests": {"test-code": ["app.py"]}}, TRACKED, ("app.py",))
