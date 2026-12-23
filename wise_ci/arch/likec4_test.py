"""Specifies `likec4`, the pinned LikeC4 runner, and the `likec4` console script that passes its arguments through.

The install itself, its cache and its failure are `_npm`'s own tests. Every case here runs the real LikeC4 from the
session's warm install (`npm_cache`), in-process or through the installed console script, or records the environment
each child it starts receives.
"""

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from wise_ci import _npm, _testing
from wise_ci.arch import likec4

GOOD_MODEL = """\
specification {
  element system
}
model {
  a = system 'A'
  b = system 'B'
  a -> b 'uses'
}
views {
  view index {
    include *
  }
}
"""

BAD_MODEL = """\
specification {
  element system
}
model {
  a = system 'A'
  b = = system 'B'
}
"""

SECRETS = {"WISE_CHECKS_SENTINEL": "kept-out", "GITHUB_TOKEN": "ghp_kept_out"}

LIKEC4 = Path(sys.executable).with_name("likec4")

PACKAGE_JSON = Path(likec4.__file__).with_name("package.json")

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def plain(text: str) -> str:
    """Strip ANSI colour, which LikeC4 writes even when piped.

    Args:
        text: LikeC4's output.

    Returns:
        The text without ANSI escapes.
    """
    return _ANSI.sub("", text)


def is_help_page_of(subcommand: str, text: str) -> bool:
    """True when `text` is the help page of `subcommand`: its own usage line, at column 0.

    The top-level help lists ` likec4 start [path]` indented, which this does not match.

    Args:
        subcommand: The `likec4` subcommand.
        text: The file's text.

    Returns:
        True when the text opens with the subcommand's own usage line.
    """
    usage = rf"^likec4 {re.escape(subcommand)} \[path\]"
    return re.search(usage, plain(text), re.MULTILINE) is not None


VALIDATE = [
    pytest.param(GOOD_MODEL, True, None, id="P37 good model"),
    pytest.param(
        BAD_MODEL,
        False,
        "arch: the model does not validate (likec4 exit 1)",
        id="P38 syntax error",
    ),
]

HELP_PAGES = [
    pytest.param(("start", "--help"), "start", True, id="P41 start"),
    pytest.param(
        ("codegen", "webcomponent", "--help"),
        "codegen webcomponent",
        True,
        id="P41 codegen webcomponent",
    ),
    pytest.param(("no-such-subcommand", "--help"), "start", False, id="P42 unknown subcommand is not start"),
]


def drive_validate(model: Path) -> None:
    """Run `likec4.validate` in-process.

    Args:
        model: A directory holding a valid model.
    """
    likec4.validate(model)


def drive_run(model: Path) -> None:
    """Run `likec4.run` in-process.

    Args:
        model: A directory holding a valid model.
    """
    likec4.run("--version")


def drive_passthrough(model: Path) -> None:
    """Run the console script's entry in-process.

    Args:
        model: A directory holding a valid model.
    """
    likec4.main()


CHILD_ENV = [
    pytest.param(drive_validate, id="P43 validate"),
    pytest.param(drive_run, id="P43 run"),
    pytest.param(drive_passthrough, id="P43 passthrough"),
]


@pytest.mark.usefixtures("npm_cache")
class TestLikeC4:
    """The runner and the console script, against the real LikeC4."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Keep the case's directory.

        Args:
            tmp_path: A fresh temporary directory.
        """
        self.tmp_path = tmp_path

    def write_model(self, name: str, text: str) -> Path:
        """Write `<name>/<name>.likec4` and return its directory.

        Args:
            name: The artifact's name.
            text: The file's text.

        Returns:
            The model's directory.
        """
        directory = self.tmp_path / name
        directory.mkdir()
        (directory / f"{name}.likec4").write_text(text)
        return directory

    def run_script(self, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
        """Run the installed `likec4` console script under the case's environment.

        Args:
            *args: The arguments passed to `likec4`.
            cwd: The directory the script runs in, if any.

        Returns:
            The completed run.
        """
        return subprocess.run(
            [str(LIKEC4), *args], cwd=cwd, env=_testing.env(), capture_output=True, text=True, check=False
        )

    @pytest.mark.parametrize(("model_text", "expected", "stderr_line"), VALIDATE)
    def test_validate_reports_whether_the_model_passed(
        self, model_text: str, expected: bool, stderr_line: str | None, capfd: pytest.CaptureFixture[str]
    ) -> None:
        """Validate reports whether the model passed.

        Args:
            model_text: The model's text.
            expected: The expected result.
            stderr_line: The line stderr must carry, if any.
            capfd: The pytest fixture capturing file-descriptor output.
        """
        model = self.write_model("model", model_text)

        valid = likec4.validate(model)

        captured = capfd.readouterr()
        stderr_lines = plain(captured.err).splitlines()
        assert valid is expected, f"validate returned {valid}, expected {expected}"
        assert (stderr_line in stderr_lines) == (stderr_line is not None), (
            f"stderr {captured.err!r} against the line {stderr_line!r}"
        )
        assert "does not validate" not in plain(captured.out), f"the line went to stdout: {captured.out!r}"

    def test_export_json_writes_the_outfile_in_the_callers_working_directory(self) -> None:
        """P39."""
        self.write_model("model", GOOD_MODEL)

        result = self.run_script("export", "json", "model", "-o", "out.json", cwd=self.tmp_path)

        assert result.returncode == 0, f"exit {result.returncode}; stderr {result.stderr!r}"
        elements = json.loads((self.tmp_path / "out.json").read_text())["elements"]
        assert "a" in elements, f"elements {list(elements)} lack 'a'"

    def test_validate_of_a_bad_model_exits_1_and_the_diagnostic_names_the_file(self) -> None:
        """P40."""
        self.write_model("bad", BAD_MODEL)

        result = self.run_script("validate", "bad", cwd=self.tmp_path)

        output = plain(result.stdout + result.stderr)
        assert result.returncode == 1, f"exit {result.returncode}, expected 1"
        assert "bad.likec4" in output, f"the diagnostic does not name bad.likec4: {output!r}"

    def test_the_console_script_prints_the_pinned_version(self) -> None:
        """The console script runs the LikeC4 version `package.json` pins."""
        pinned = json.loads(PACKAGE_JSON.read_text())["dependencies"]["likec4"]

        result = self.run_script("--version")

        assert result.returncode == 0, f"exit {result.returncode}; stderr {result.stderr!r}"
        assert plain(result.stdout).strip() == pinned, f"printed {result.stdout!r}, expected {pinned!r}"

    @pytest.mark.parametrize(("invocation", "page_of", "is_page"), HELP_PAGES)
    def test_the_pinned_cli_offers_the_subcommands_consumers_run(
        self, invocation: tuple[str, ...], page_of: str, is_page: bool
    ) -> None:
        """The pinned cli offers the subcommands consumers run.

        Args:
            invocation: The arguments passed to `likec4`.
            page_of: The subcommand whose help page is looked for.
            is_page: Whether the output is expected to be that help page.
        """
        result = self.run_script(*invocation)

        found = is_help_page_of(page_of, result.stdout + result.stderr)
        assert found is is_page, f"help page of {page_of!r} found={found}, expected {is_page}"
        if is_page:
            assert result.returncode == 0, f"exit {result.returncode} for {invocation}; stderr {result.stderr!r}"


@pytest.mark.usefixtures("npm_cache")
class TestChildEnvironment:
    """The environment each child process `likec4` starts receives: exactly `_npm.child_env()`.

    Recorded in place of `subprocess.run` and `os.execvpe`. The caller's `GITHUB_TOKEN` and a sentinel never reach it.
    """

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Put recorders in place of the two calls that start a child, and set secrets in the caller's environment.

        Args:
            tmp_path: A fresh temporary directory.
            monkeypatch: The pytest monkeypatch fixture.
        """
        self.environments: list[dict[str, str]] = []
        self.model = tmp_path / "model"
        self.model.mkdir()
        (self.model / "model.likec4").write_text(GOOD_MODEL)
        monkeypatch.setattr(subprocess, "run", self.record_run)
        monkeypatch.setattr(os, "execvpe", self.record_exec)
        monkeypatch.setattr(sys, "argv", ["likec4", "--version"])
        for name, value in SECRETS.items():
            monkeypatch.setenv(name, value)

    def record_run(self, args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        """Record the `env` of a `subprocess.run` call; answer success.

        Args:
            args: The command.
            **kwargs: The call's keyword arguments.

        Returns:
            A successful completed process.
        """
        env = kwargs["env"]
        assert isinstance(env, dict), f"subprocess.run was called with env={env!r}, expected a mapping"
        self.environments.append(dict(env))
        return subprocess.CompletedProcess(args, 0)

    def record_exec(self, file: str, args: list[str], env: dict[str, str]) -> None:
        """Record the `env` of an `os.execvpe` call, which replaces nothing.

        Args:
            file: The program.
            args: Its arguments.
            env: Its environment.
        """
        self.environments.append(dict(env))

    @pytest.mark.parametrize("drive", CHILD_ENV)
    def test_each_child_process_gets_exactly_the_npm_child_environment(self, drive: Callable[[Path], None]) -> None:
        """Each child process gets exactly the npm child environment.

        Args:
            drive: The function that runs the code under test over a valid model.
        """
        assert all(name in os.environ for name in SECRETS), "the secrets were not set in the caller's environment"

        drive(self.model)

        received = [sorted(environment) for environment in self.environments]
        expected = sorted(_npm.child_env())
        assert self.environments == [_npm.child_env()], (
            f"{getattr(drive, '__name__', drive)} started children with the variables {received}, "
            f"expected one with {expected}"
        )
