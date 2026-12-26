"""Specifies the runner: verdicts, selection, what a child sees, CI reporting and discovery."""

import importlib
import itertools
import json
import os
import re
import sys
from collections.abc import Iterator, Mapping
from contextlib import ExitStack
from pathlib import Path
from typing import NamedTuple, cast

import pytest

from wise_ci import _runner
from wise_ci._testing.repo import FixtureRepo, compose

PASS = "return Verdict.PASSED"  # noqa: S105 -- source text of a mock check, not a credential
FAIL = "return Verdict.FAILED"
NOT_JUDGED = "return Verdict.NOT_JUDGED"
NOTHING_TO_JUDGE = "return Verdict.NOTHING_TO_JUDGE"
RETURN_NONE = "return None"
RAISE = 'raise RuntimeError("boom")'
KILL = "os.kill(os.getpid(), signal.SIGKILL)"
EXIT_9 = "sys.exit(9)"
EXIT_14 = "sys.exit(14)"
WRITE_MARKER_AND_FAIL = 'Path("marker").write_text("ran"); return Verdict.FAILED'

MOCK_HEADER = "import os\nimport signal\nimport sys\nfrom pathlib import Path\n\nfrom wise_ci._runner import Verdict\n"
VALID_CHECK = f"{MOCK_HEADER}\n\ndef main():\n    return Verdict.PASSED\n"
README = "A mock check.\n"
INIT = ""

_package_numbers = itertools.count()


class RunResult(NamedTuple):
    """What one in-process run of the runner did.

    Attributes:
        status: `main`'s return value, or the code of the `SystemExit` it raised.
        verdicts: Each check's words, from the table after the last `wise-ci: verdicts` line.
        output: Standard output.
        stderr: Standard error.
        summary: The step-summary file's text, or None when none was written.
    """

    status: int
    verdicts: dict[str, str]
    output: str
    stderr: str
    summary: str | None


class Row(NamedTuple):
    """One row of the verdicts-and-selection table.

    Attributes:
        mocks: The mock checks, as (name, body, github_api, readme).
        argv: The runner's arguments.
        ci: Whether the run is in CI.
        verdicts: The expected words per check.
        status: The expected exit status.
    """

    mocks: list[tuple[str, str, bool, bool]]
    argv: list[str]
    ci: bool
    verdicts: dict[str, str]
    status: int


class TestRunner:
    """The runner over mock checks written beside a fixture repository.

    Attributes:
        VERDICT_ROWS: The verdict and selection cases, one row each.
        DISCOVERY_ROWS: The discovery cases, one directory shape each.
    """

    @pytest.fixture(autouse=True)
    def setup(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> Iterator[None]:
        """Build the fixture repository and an empty mock package, and undo both after the case.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures the descriptors the children write to.

        Yields:
            None: Nothing; the case runs inside.
        """
        with ExitStack() as stack:
            self.monkeypatch = monkeypatch
            self.capfd = capfd
            self.repo = FixtureRepo(tmp_path / "repo")
            self.repo.commit()
            monkeypatch.chdir(self.repo.root)
            self.package = f"mockchecks_{next(_package_numbers)}"
            self.package_dir = tmp_path / self.package
            monkeypatch.syspath_prepend(str(tmp_path))
            monkeypatch.setenv("PYTHONPATH", str(tmp_path))
            self.summary_path = tmp_path / "step-summary.md"
            self.ci = {"GITHUB_ACTIONS": "true", "GITHUB_STEP_SUMMARY": str(self.summary_path)}
            stack.callback(lambda: [sys.modules.pop(m) for m in list(sys.modules) if m.split(".")[0] == self.package])
            self.write_tree({"__init__.py": INIT})
            yield

    def write_tree(self, tree: dict[str, str]) -> None:
        """Write files under the mock package.

        Args:
            tree: Each file's path under the package, and its text.
        """
        for path, text in tree.items():
            target = self.package_dir / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        importlib.invalidate_caches()

    def add_check(
        self,
        name: str,
        body: str,
        github_api: bool | None = None,
        codeql: dict[str, str] | None = None,
        file_set: list[str] | None = None,
        readme: bool = True,
        build: str | None = None,
    ) -> None:
        """Write a valid mock check whose `main` runs one line.

        Args:
            name: The check's directory name.
            body: The one line `main` runs.
            github_api: The `GITHUB_API` declaration, or None for none.
            codeql: The `CODEQL` declaration, or None for none.
            file_set: The paths `file_set()` returns when `codeql` is declared.
            readme: Whether the check has its README.
            build: The `CODEQL_BUILD` key, built by the real `_steps.build` with no tools, or None for none.
        """
        text = MOCK_HEADER
        if github_api is not None:
            text += f"\nGITHUB_API = {github_api}\n"
        if codeql is not None:
            text += f"\nCODEQL = {codeql!r}\n\n\ndef file_set():\n    return {file_set or []!r}\n"
        if build is not None:
            text += f"\nfrom functools import partial\n\nfrom wise_ci import _steps\n\nCODEQL_BUILD = {build!r}\n"
            text += "codeql_build = partial(_steps.build, CODEQL_BUILD, ())\n"
        text += f"\n\ndef main():\n    {body}\n"
        tree = {f"{name}/__init__.py": INIT, f"{name}/check.py": text}
        if readme:
            tree[f"{name}/README.md"] = README
        self.write_tree(tree)

    def run(
        self, *argv: str, cwd: Path | None = None, package: str | None = None, env: Mapping[str, str] | None = None
    ) -> RunResult:
        """Call the runner in-process and read what it did.

        Args:
            *argv: The runner's arguments.
            cwd: Where the run starts; the repository's root when None.
            package: The package to walk; the case's mock package when None.
            env: Variables set in `os.environ` for the call, none when None.

        Returns:
            The status, the verdict table, both streams and the step summary.
        """
        for name, value in (env or {}).items():
            self.monkeypatch.setenv(name, value)
        self.monkeypatch.chdir(cwd or self.repo.root)
        try:
            status = _runner.main(list(argv), package=package or self.package)
        except SystemExit as stop:
            status = cast("int", stop.code)
        captured = self.capfd.readouterr()
        summary = self.summary_path.read_text() if self.summary_path.exists() else None
        table = (
            captured.out.rsplit("wise-ci: verdicts\n", 1)[1].splitlines()
            if "wise-ci: verdicts\n" in captured.out
            else []
        )
        verdicts = {name: words for name, words in (line.split(None, 1) for line in table)}
        return RunResult(status, verdicts, captured.out, captured.err, summary)

    VERDICT_ROWS = [
        pytest.param(
            Row(
                [("pass_a", PASS, False, True), ("pass_b", NOTHING_TO_JUDGE, False, True)],
                [],
                False,
                {"pass_a": "passed", "pass_b": "nothing to judge"},
                0,
            ),
            id="row-2-pass-and-nothing-to-judge-exit-0",
        ),
        pytest.param(
            Row([("quiet", RETURN_NONE, False, True)], [], False, {"quiet": "not judged (exit 0)"}, 1),
            id="row-3-returns-none",
        ),
        pytest.param(
            Row(
                [("pass_a", PASS, False, True), ("raises", RAISE, False, True)],
                [],
                False,
                {"pass_a": "passed", "raises": "not judged (exit 1)"},
                1,
            ),
            id="row-4-raises-beside-a-pass",
        ),
        pytest.param(
            Row([("killed", KILL, False, True)], [], False, {"killed": "not judged (signal SIGKILL)"}, 1),
            id="row-5-kills-itself",
        ),
        pytest.param(
            Row([("nine", EXIT_9, False, True)], [], False, {"nine": "not judged (exit 9)"}, 1),
            id="row-6-exits-9",
        ),
        pytest.param(
            Row([("fourteen", EXIT_14, False, True)], [], False, {"fourteen": "not judged (exit 14)"}, 1),
            id="row-7-exits-14",
        ),
        pytest.param(
            Row(
                [("api", PASS, True, True), ("pass_a", PASS, False, True)],
                [],
                False,
                {"api": "not run (CI only)", "pass_a": "passed"},
                0,
            ),
            id="row-8-api-check-outside-ci",
        ),
        pytest.param(
            Row([("api", PASS, True, True)], [], True, {"api": "passed"}, 0),
            id="row-9-api-check-in-ci",
        ),
        pytest.param(
            Row(
                [("pass_a", PASS, False, True), ("pass_b", PASS, False, True)],
                ["pass_a"],
                False,
                {"pass_a": "passed"},
                0,
            ),
            id="row-10-named-check-only",
        ),
        pytest.param(
            Row([("pass_a", PASS, False, True)], ["pass_a", "pass_a"], False, {"pass_a": "passed"}, 0),
            id="row-11-name-repeated-runs-once",
        ),
        pytest.param(
            Row([("api", PASS, True, True)], ["api"], False, {"api": "not judged (CI only)"}, 1),
            id="row-14-api-check-named-outside-ci",
        ),
        pytest.param(
            Row(
                [("pass_a", PASS, False, True), ("broken", PASS, False, False)],
                [],
                False,
                {"broken": "not judged (no README.md)", "pass_a": "passed"},
                1,
            ),
            id="row-18-reported-entry-is-shown-and-fails-the-run",
        ),
        pytest.param(
            Row(
                [("pass_a", PASS, False, True), ("broken", PASS, False, False)],
                ["broken"],
                False,
                {"broken": "not judged (no README.md)"},
                1,
            ),
            id="row-19-reported-entry-named-is-selected",
        ),
    ]

    @pytest.mark.parametrize("row", VERDICT_ROWS)
    def test_verdicts_and_selection(self, row: Row) -> None:
        """Each row's mock checks and arguments give its verdict table and exit status.

        Args:
            row: The mock checks, the arguments, whether the run is in CI, and the expected verdicts and status.
        """
        for name, body, github_api, readme in row.mocks:
            self.add_check(name, body, github_api=github_api or None, readme=readme)

        result = self.run(*row.argv, env=self.ci if row.ci else None)

        assert result.verdicts == row.verdicts, f"verdict table {result.verdicts} differs from {row.verdicts}"
        assert result.status == row.status, f"exit status {result.status}, expected {row.status}"

    def test_each_verdict_shown_as_itself_in_name_order(self) -> None:
        """Each verdict is shown as itself in name order, under its header, and the checks after a failure run."""
        self.add_check("alpha_pass", PASS)
        self.add_check("b_fail", FAIL)
        self.add_check("c_notjudged", NOT_JUDGED)
        self.add_check("d_nothing", NOTHING_TO_JUDGE)

        result = self.run()

        table = result.output.rsplit("wise-ci: verdicts\n", 1)[1].splitlines()
        assert table == [
            "alpha_pass   passed",
            "b_fail       failed",
            "c_notjudged  not judged",
            "d_nothing    nothing to judge",
        ], f"verdict table lines were {table}"
        lines = result.output.splitlines()
        for name, words in result.verdicts.items():
            header, verdict = lines.index(f"wise-ci: {name}"), lines.index(f"wise-ci: {name}: {words}")
            assert header < verdict, f"{name}'s header at line {header} is not before its verdict line at {verdict}"
        assert result.status == 1, f"exit status {result.status}, expected 1 with a failed and a not judged check"

    @pytest.mark.parametrize(
        ("argv", "tree", "last_line"),
        [
            pytest.param(("nosuch",), {}, "wise-ci: error: not a check: nosuch", id="an unknown name"),
            pytest.param(
                ("_shared",),
                {"_shared/__init__.py": INIT},
                "wise-ci: error: not a check: _shared",
                id="a shared package",
            ),
            pytest.param(
                ("--codeql-matrix", "fail_a"),
                {},
                "wise-ci: error: argument CHECK: not allowed with argument --codeql-matrix",
                id="a check name with --codeql-matrix",
            ),
        ],
    )
    def test_a_refused_invocation_exits_2_before_anything_runs(
        self, argv: tuple[str, ...], tree: dict[str, str], last_line: str
    ) -> None:
        """An unknown name, a shared package or a check name beside `--codeql-matrix` exits 2 and runs nothing.

        Args:
            argv: The arguments given to the runner.
            tree: Any extra files written into the package.
            last_line: The line standard error ends with.
        """
        self.add_check("pass_a", PASS)
        self.add_check("fail_a", WRITE_MARKER_AND_FAIL)
        self.write_tree(tree)

        result = self.run(*argv, env=self.ci)

        assert result.status == 2, f"exit status {result.status}, expected argparse's usage error 2"
        assert result.stderr.rstrip().endswith(last_line), f"standard error was {result.stderr!r}"
        assert not (self.repo.root / "marker").exists(), "a check ran before the invocation was refused"
        assert result.output == "", f"standard output was {result.output!r}, expected no header or table"
        assert result.summary is None, "a step summary was written for a refused run"

    def test_a_package_with_no_check_fails_closed(self) -> None:
        """A package holding no check exits 1 with one line naming the package."""
        result = self.run()

        assert result.status == 1, f"exit status {result.status}, expected 1"
        assert result.stderr == f"wise-ci: no check found under {self.package}\n", (
            f"standard error was {result.stderr!r}"
        )
        assert "wise-ci: verdicts" not in result.output, "a verdict table was printed for no check"

    def matrix(self, result: RunResult) -> list[dict[str, str | bool]]:
        """Read the `include` list from the one `matrix=<JSON>` line a run printed.

        Args:
            result: The run.

        Returns:
            The `include` mappings, in the order printed.
        """
        lines = result.output.splitlines()
        assert len(lines) == 1 and lines[0].startswith("matrix="), f"output was not one matrix line: {lines}"
        return json.loads(lines[0].removeprefix("matrix="))["include"]

    def test_the_codeql_matrix_option_runs_no_check(self) -> None:
        """`--codeql-matrix` runs no check and prints no verdict."""
        self.add_check("fail_a", WRITE_MARKER_AND_FAIL)

        result = self.run("--codeql-matrix")

        assert result.status == 0, f"exit status {result.status}, expected 0"
        assert not (self.repo.root / "marker").exists(), "a check ran under --codeql-matrix"
        assert "wise-ci: fail_a" not in result.output, f"a verdict line was printed: {result.output!r}"
        assert result.verdicts == {}, f"a verdict table was printed: {result.verdicts}"

    def test_the_codeql_matrix_lists_each_declared_language_with_files_then_actions(self) -> None:
        """The matrix lists each declared language that has files, then `actions`."""
        self.add_check("a_lang", PASS, codeql={"language": "a", "build-mode": "none"}, file_set=["x.a"])
        self.add_check("b_lang", PASS, codeql={"language": "b", "build-mode": "none"}, file_set=[])
        self.add_check("c_lang", PASS, codeql={"language": "c", "build-mode": "none"}, file_set=["x.c"])
        self.add_check("plain", PASS)

        result = self.run("--codeql-matrix")

        include = self.matrix(result)
        assert include == [
            {"language": "a", "build-mode": "none"},
            {"language": "c", "build-mode": "none"},
            {"language": "actions", "build-mode": "none"},
        ], f"include was {include}"
        assert [list(leg) for leg in include] == [["language", "build-mode"]] * 3, f"key order was {include}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    @pytest.mark.parametrize(
        ("files", "leg"),
        [
            pytest.param({"module.py": ""}, {"language": "python", "build-mode": "none"}, id="python"),
            pytest.param(
                {"module.cpp": "", "wise-ci.toml": '[cpp]\ntest = ["make", "test"]\n'},
                {
                    "language": "c-cpp",
                    "build-mode": "none",
                    "config": (Path(_runner.__file__).parent / "cpp" / "codeql-config.yml").read_text(),
                    "manual": True,
                },
                id="cpp, its test command stated",
            ),
        ],
    )
    def test_a_real_declaration_reaches_the_matrix(self, files: dict[str, str], leg: dict[str, str | bool]) -> None:
        """A check's own declaration reaches the matrix through the real package, keys in order.

        Args:
            files: The files the repository tracks.
            leg: The language's expected leg.
        """
        for name, text in files.items():
            self.repo.write(name, text)
        self.repo.commit()

        result = self.run("--codeql-matrix", package=_runner.PACKAGE)

        include = self.matrix(result)
        assert include == [leg, {"language": "actions", "build-mode": "none"}], f"include was {include}"
        assert [list(each) for each in include] == [list(leg), ["language", "build-mode"]], f"key order was {include}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def test_the_workflow_reads_only_keys_the_matrix_emits(self) -> None:
        """Every `matrix.<key>` the shipped workflow reads is a key of a leg the real package emits."""
        self.repo.write("module.py", "")
        self.repo.write("module.cpp", "")
        self.repo.write("wise-ci.toml", '[cpp]\ntest = ["make", "test"]\n')
        self.repo.commit()
        workflow = Path(_runner.__file__).resolve().parents[1] / ".github" / "workflows" / "wise-ci.yml"

        emitted = {key for leg in self.matrix(self.run("--codeql-matrix", package=_runner.PACKAGE)) for key in leg}
        read = set(re.findall(r"(?<![\w.-])matrix\.([\w-]+)", workflow.read_text()))

        assert read, "the workflow reads no matrix key, so the comparison is vacuous"
        assert read <= emitted, f"the workflow reads {sorted(read - emitted)}, which no leg carries"

    def test_a_leg_whose_build_command_is_stated_is_marked_manual(self) -> None:
        """A leg whose build key the repository states is marked `manual`; one whose key is absent is not."""
        self.repo.write("wise-ci.toml", '[a]\ntest = ["make", "test"]\n')
        self.repo.commit()
        leg = {"language": "a", "build-mode": "none"}
        self.add_check("a_lang", PASS, codeql=leg, file_set=["x"], build="a.test")
        self.add_check("b_lang", PASS, codeql={**leg, "language": "b"}, file_set=["x"], build="b.test")

        include = self.matrix(self.run("--codeql-matrix"))

        assert include == [
            {"language": "a", "build-mode": "none", "manual": True},
            {"language": "b", "build-mode": "none"},
            {"language": "actions", "build-mode": "none"},
        ], f"include was {include}"

    def test_an_unreadable_wise_ci_toml_marks_the_built_leg_and_keeps_the_rest(self) -> None:
        """A `wise-ci.toml` that does not parse marks a leg with a build key `manual`, so its build fails alone."""
        self.repo.write("wise-ci.toml", "[a\n")
        self.repo.commit()
        self.add_check("a_lang", PASS, codeql={"language": "a", "build-mode": "none"}, file_set=["x"], build="a.test")
        self.add_check("b_lang", PASS, codeql={"language": "b", "build-mode": "none"}, file_set=["x"])

        result = self.run("--codeql-matrix")

        assert self.matrix(result) == [
            {"language": "a", "build-mode": "none", "manual": True},
            {"language": "b", "build-mode": "none"},
            {"language": "actions", "build-mode": "none"},
        ], f"output was {result.output}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def test_the_codeql_build_runs_the_stated_command_as_the_check_runs_it(self) -> None:
        """`--codeql-build` runs the stated command at the root, in the check's environment, and exits as it did.

        Started from a subdirectory with `GITHUB_TOKEN` set: the command runs at the root, without the token, with the
        caller's other variables and the check's tools' directories first on `PATH`; no check runs.
        """
        report = "import json, os; json.dump([os.getcwd(), 'GITHUB_TOKEN' in os.environ, os.environ.get('CALLER'),"
        report += " os.environ['PATH'].split(os.pathsep)[0]], open('built', 'w')); raise SystemExit(3)"
        self.repo.write("wise-ci.toml", f"[a]\ntest = {json.dumps([sys.executable, '-c', report])}\n")
        self.repo.write("sub/keep", "")
        self.repo.commit()
        self.add_check("a_lang", WRITE_MARKER_AND_FAIL, codeql={"language": "a", "build-mode": "none"}, build="a.test")

        result = self.run(
            "--codeql-build",
            "a",
            cwd=self.repo.root / "sub",
            env={"GITHUB_TOKEN": "t", "CALLER": "kept", "PATH": os.pathsep.join(["/absent", os.environ["PATH"]])},
        )

        assert result.status == 3, f"exit status {result.status}, expected the command's 3; stderr {result.stderr}"
        cwd, token, caller, first = json.loads((self.repo.root / "built").read_text())
        assert Path(cwd) == self.repo.root, f"the command ran in {cwd}, not the root"
        assert not token, "GITHUB_TOKEN reached the command"
        assert caller == "kept", f"the caller's variable reached the command as {caller!r}"
        assert first == str(Path(sys.executable).parent), f"PATH began with {first}, not the check's tools"
        assert not (self.repo.root / "marker").exists(), "a check ran under --codeql-build"
        assert result.verdicts == {}, f"a verdict table was printed: {result.verdicts}"

    @pytest.mark.parametrize(
        ("codeql", "build"),
        [
            pytest.param({"language": "a", "build-mode": "none"}, "a.test", id="the key is not stated"),
            pytest.param({"language": "a", "build-mode": "none"}, None, id="the leg names no build key"),
            pytest.param({"language": "z", "build-mode": "none"}, "a.test", id="no leg has the language"),
        ],
    )
    def test_the_codeql_build_with_no_stated_command_exits_2(self, codeql: dict[str, str], build: str | None) -> None:
        """`--codeql-build` for a language with no stated build command is refused and runs nothing.

        Args:
            codeql: The mock check's `CODEQL` declaration.
            build: The mock check's `CODEQL_BUILD`, or None for none.
        """
        self.add_check("a_lang", WRITE_MARKER_AND_FAIL, codeql=codeql, build=build)

        result = self.run("--codeql-build", "a")

        assert result.status == 2, f"exit status {result.status}, expected argparse's usage error 2"
        assert result.stderr.rstrip().endswith("wise-ci: error: no build command stated for a"), (
            f"standard error was {result.stderr!r}"
        )
        assert not (self.repo.root / "marker").exists(), "a check ran under --codeql-build"

    @pytest.mark.parametrize(
        ("github_api", "expected"),
        [
            pytest.param(True, "token=tok-123", id="row-1-declared-sees-the-token"),
            pytest.param(None, "token=None", id="row-2-undeclared-does-not"),
        ],
    )
    def test_a_child_sees_the_token_only_when_it_declares_the_api(self, github_api: bool | None, expected: str) -> None:
        """A child sees `GITHUB_TOKEN` only when it declares `GITHUB_API`.

        Args:
            github_api: The mock's `GITHUB_API` declaration, none when undeclared.
            expected: What the mock observed.
        """
        self.add_check(
            "observer", 'print("token=" + str(os.environ.get("GITHUB_TOKEN"))); return Verdict.PASSED', github_api
        )

        result = self.run(env={"GITHUB_TOKEN": "tok-123", **self.ci})

        assert expected in result.output.splitlines(), f"standard output was {result.output!r}"

    def test_a_child_does_not_import_from_the_working_directory(self) -> None:
        """A child does not import a module from the working directory."""
        self.repo.write("json.py", 'raise RuntimeError("the working directory was imported")\n')
        self.add_check("importer", "import json; return Verdict.PASSED")

        result = self.run()

        assert result.verdicts == {"importer": "passed"}, f"verdicts were {result.verdicts}"

    def test_a_child_starts_at_the_repository_root(self) -> None:
        """A child starts at the repository's root even when the runner starts below it."""
        self.repo.write("sub/file.txt", "x\n")
        self.add_check("locator", 'print("cwd=" + os.getcwd()); return Verdict.PASSED')

        result = self.run(cwd=self.repo.root / "sub")

        printed = next(line for line in result.output.splitlines() if line.startswith("cwd="))
        assert Path(printed.removeprefix("cwd=")).resolve() == self.repo.root.resolve(), f"child printed {printed}"

    def test_ci_groups_each_check_and_appends_its_summary_row(self) -> None:
        """In CI each check's output is grouped and its row is appended to the step summary."""
        self.add_check("a_pass", 'print("hello from a_pass"); return Verdict.PASSED')
        self.add_check(
            "b_reads",
            'summary = Path(os.environ["GITHUB_STEP_SUMMARY"]).read_text(); '
            'print("SUMMARY<<" + summary + ">>SUMMARY"); return Verdict.PASSED',
        )

        result = self.run(env=self.ci)

        lines = result.output.splitlines()
        group, hello, end = (
            lines.index(line) for line in ("::group::wise-ci: a_pass", "hello from a_pass", "::endgroup::")
        )
        assert group < hello < end, f"a_pass's output was not inside its group: {lines}"
        assert lines[end + 1] == "wise-ci: a_pass: passed", f"the verdict line did not follow the group: {lines}"
        assert "::group::wise-ci: b_reads" in lines, f"b_reads had no group title: {lines}"
        assert result.summary == ("| Check | Verdict |\n|---|---|\n| a_pass | passed |\n| b_reads | passed |\n"), (
            f"summary was {result.summary!r}"
        )
        seen = result.output.split("SUMMARY<<", 1)[1].split(">>SUMMARY", 1)[0]
        assert "| a_pass | passed |" in seen, f"a_pass's row was not in the summary when b_reads ran: {seen!r}"
        assert result.verdicts == {"a_pass": "passed", "b_reads": "passed"}, f"verdicts were {result.verdicts}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def test_outside_ci_there_are_no_groups_and_no_summary(self) -> None:
        """Outside CI there are no group markers and no step summary."""
        self.add_check("a_pass", PASS)

        result = self.run(env={"GITHUB_STEP_SUMMARY": str(self.summary_path)})

        assert "::group::" not in result.output, f"a log group was opened outside CI: {result.output!r}"
        assert "::endgroup::" not in result.output, f"a log group was closed outside CI: {result.output!r}"
        assert result.summary is None, f"a step summary was written outside CI: {result.summary!r}"

    DISCOVERY_ROWS = [
        pytest.param({"__pycache__/x.pyc": ""}, {}, {}, id="row-1-pycache-is-not-a-check"),
        pytest.param({"_shared/__init__.py": INIT}, {}, {}, id="row-2-underscore-directory-is-not-a-check"),
        pytest.param({"_helpers.py": ""}, {}, {}, id="row-3-underscore-module-is-not-a-check"),
        pytest.param(
            {"plain/__init__.py": INIT, "plain/check.py": VALID_CHECK, "plain/README.md": README},
            {"plain": False},
            {},
            id="row-4-check-without-github-api",
        ),
        pytest.param(
            {"nodir/check.py": 'raise ValueError("imported")\n', "nodir/README.md": README},
            {},
            {"nodir": "no __init__.py"},
            id="row-5-no-init-found-before-any-import",
        ),
        pytest.param(
            {
                "broken/__init__.py": INIT,
                "broken/check.py": 'raise ValueError("boom")\n',
                "broken/README.md": README,
            },
            {},
            {"broken": "check.py raised ValueError: boom"},
            id="row-6-check-raises-on-import",
        ),
        pytest.param(
            {"nocheck/__init__.py": INIT, "nocheck/README.md": README},
            {},
            {"nocheck": "no check.py"},
            id="row-7-no-check-py",
        ),
        pytest.param(
            {"nomain/__init__.py": INIT, "nomain/check.py": "X = 1\n", "nomain/README.md": README},
            {},
            {"nomain": "check.py has no callable main"},
            id="row-8-no-main",
        ),
        pytest.param(
            {
                "notbool/__init__.py": INIT,
                "notbool/check.py": f'{VALID_CHECK}\nGITHUB_API = "yes"\n',
                "notbool/README.md": README,
            },
            {},
            {"notbool": "GITHUB_API is not a bool"},
            id="row-9-github-api-not-a-bool",
        ),
        pytest.param(
            {
                "nofiles/__init__.py": INIT,
                "nofiles/check.py": f'{VALID_CHECK}\nCODEQL = {{"language": "x", "build-mode": "none"}}\n',
                "nofiles/README.md": README,
            },
            {},
            {"nofiles": "CODEQL without a callable file_set"},
            id="row-10-codeql-without-file-set",
        ),
        pytest.param(
            {
                "nobuild/__init__.py": INIT,
                "nobuild/check.py": f'{VALID_CHECK}\nCODEQL_BUILD = "x.test"\n',
                "nobuild/README.md": README,
            },
            {},
            {"nobuild": "CODEQL_BUILD without CODEQL and a callable codeql_build"},
            id="row-10b-codeql-build-without-codeql",
        ),
        pytest.param(
            {"noreadme/__init__.py": INIT, "noreadme/check.py": VALID_CHECK},
            {},
            {"noreadme": "no README.md"},
            id="row-11-no-readme",
        ),
        pytest.param({"eol.py": ""}, {}, {"eol.py": "not a check directory"}, id="row-12-module-file"),
        pytest.param(
            {
                "valid/__init__.py": INIT,
                "valid/check.py": VALID_CHECK,
                "valid/README.md": README,
                "broken/__init__.py": INIT,
                "broken/check.py": 'raise ValueError("boom")\n',
                "broken/README.md": README,
            },
            {"valid": False},
            {"broken": "check.py raised ValueError: boom"},
            id="row-14-a-valid-check-beside-a-broken-one",
        ),
    ]

    @pytest.mark.parametrize(("tree", "checks", "reported"), DISCOVERY_ROWS)
    def test_discovery(self, tree: dict[str, str], checks: dict[str, bool], reported: dict[str, str]) -> None:
        """Discovery finds a check, ignores a non-check or reports why an entry is broken.

        Args:
            tree: The files written under the package.
            checks: The checks found, each with its `GITHUB_API` flag.
            reported: The entries reported, each with its reason.
        """
        self.write_tree(tree)

        discovery = _runner.discover(self.package)

        assert {c.name: c.github_api for c in discovery.checks} == checks, f"checks found: {discovery.checks}"
        assert {r.name: r.reason for r in discovery.reported} == reported, f"entries reported: {discovery.reported}"

    @pytest.mark.usefixtures("npm_cache")
    def test_the_composed_valid_repository_passes_every_check(self) -> None:
        """The composed valid repository passes every check, and each `GITHUB_API` check is not run."""
        composed = compose(self.package_dir.parent / "composed")
        discovery = _runner.discover(_runner.PACKAGE)

        result = self.run(package=_runner.PACKAGE, cwd=composed.root)

        expected = {c.name: "not run (CI only)" if c.github_api else "passed" for c in discovery.checks}
        without_fixtures = [
            c.name for c in discovery.checks if not c.github_api and not (c.path / "fixtures.py").exists()
        ]
        assert result.status == 0, f"exit status {result.status}, verdicts {result.verdicts}"
        assert discovery.reported == (), f"discovery reported {discovery.reported}"
        assert without_fixtures == [], f"checks with no fixtures.py: {without_fixtures}"
        assert result.verdicts == expected, f"verdicts were {result.verdicts}, expected {expected}"
