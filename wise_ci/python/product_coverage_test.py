"""Specifies which tests the Python coverage check runs, and which product code it reports over."""

import subprocess
from pathlib import Path

import pytest

from wise_ci.python import product_coverage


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
            The tracked files for `git ls-files`, only the `.py` ones when it asks for those, else the status the
            command's kind is given.
        """
        self.commands.append(command)
        if command[0] == "git":
            names = [name for name in self.tracked.split("\0") if name.endswith(".py") or "*.py" not in command]
            return subprocess.CompletedProcess(command, 0, "\0".join(names), "")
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


@pytest.mark.parametrize(
    ("config", "run_apart"),
    [
        pytest.param('product-code = ["web"]', [], id="product-code"),
        pytest.param('test-code = ["web"]', [], id="test-code"),
        pytest.param('system = ["web"]', [], id="system"),
        pytest.param('system = ["system", "web"]', ["system"], id="system-beside-a-python-location"),
    ],
)
def test_an_entry_that_holds_no_python_file_changes_nothing_for_python(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, config: str, run_apart: list[str]
) -> None:
    """An entry holding only a `.ts` file is accepted, and neither reported over nor handed to pytest.

    Args:
        tmp_path: The case's temporary directory.
        monkeypatch: The case's patcher.
        config: The key of `[tests]` in `wise-ci.toml`.
        run_apart: The locations the unmeasured pytest runs are given.
    """
    (tmp_path / "wise-ci.toml").write_text(f"[tests]\n{config}\n")
    monkeypatch.chdir(tmp_path)
    mock_run = MockRun(unmeasured_status=0, tracked="app.py\0system/release_test.py\0web/live.ts\0")
    monkeypatch.setattr(subprocess, "run", mock_run)

    result = product_coverage.main("coverage.toml")

    assert result == 0, f"exit status {result}, expected 0: {mock_run.commands}"
    reported = [command[-1] for command in mock_run.commands if mock_run.subcommand(command) == "report"]
    assert reported == ["--include=app.py"], f"reports over {reported}, expected app.py alone"
    unmeasured = [command for command in mock_run.commands if "pytest" in command and "coverage" not in command]
    handed = [word for command in unmeasured for word in command if word in ("system", "web")]
    assert handed == run_apart, f"locations run apart {handed}, expected {run_apart}"
