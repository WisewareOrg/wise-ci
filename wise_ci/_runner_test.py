"""Specifies the runner: verdicts, selection, what a child sees, CI reporting and discovery."""

import errno
import importlib
import itertools
import json
import os
import sys
from collections.abc import Iterator, Mapping
from contextlib import ExitStack
from pathlib import Path
from typing import NamedTuple, cast

import pytest
import yaml

from wise_ci import _config, _runner, _testing
from wise_ci._testing import cpp_project
from wise_ci._testing.package_copy import package_copy, run_in_copy
from wise_ci._testing.repo import FixtureRepo, Link, compose
from wise_ci._testing.sarif import document
from wise_ci._testing.sarif import result as sarif_result
from wise_ci.cpp import fixtures
from wise_ci.go import environment as go_environment

PASSING_BODY = "return Verdict.PASSED"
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


FILE_ROW = "wise-ci.toml"
MARKER_FILE = "prepared"
PRINT_MARKER = 'print("prepare-marker")'
PRINT_ARGUMENTS = 'import json, sys\nprint("arguments=" + json.dumps(sys.argv[1:]))'
PRINT_WORKING_DIRECTORY = 'import os\nprint("cwd=" + os.getcwd())'
LEAKING_BODY = 'import os\nprint("token=" + str(os.environ.get("GITHUB_TOKEN")))'
WRITE_PREPARED_MARKER = f'from pathlib import Path\nPath("{MARKER_FILE}").write_text("ran")'
REWRITE_TWO_FILES = (
    'from pathlib import Path\nPath("z.txt").write_text("changed\\n")\nPath("a/b.txt").write_text("changed\\n")'
)
DELETE_TRACKED_FILE = 'from pathlib import Path\nPath("tracked.txt").unlink()'
LEAVE_ALONE = "pass"
REWRITE_EDITED_FILE = 'from pathlib import Path\nPath("edited.txt").write_text("rewritten\\n")'
RETARGET_LINK = 'import os\nos.remove("link")\nos.symlink("two.txt", "link")'
REPLACE_WITH_DIRECTORY = 'import os\nos.remove("tracked.txt")\nos.mkdir("tracked.txt")'
REWRITE_AND_EXIT_3 = 'import sys\nfrom pathlib import Path\nPath("z.txt").write_text("changed\\n")\nsys.exit(3)'
WRITE_UNTRACKED_FILE = 'from pathlib import Path\nPath("new.txt").write_text("new\\n")'
RUNNER_TEMP_UNSET = "codeql-sarif: RUNNER_TEMP is not set; this option runs in the CodeQL analysis job\n"
PRINT_PREPARED_MARKER = f'print("prepared=" + str(Path("{MARKER_FILE}").exists())); return Verdict.PASSED'


A_CONFIG = "queries:\n  - uses: codeql/example\npaths-ignore:\n  - gen\n"
RAISING_HOOK = (
    "def sarif_review(root, sarif):\n"
    "    from wise_ci._sarif import SarifError\n"
    "    raise SarifError({path!r}, 'cause')\n"
)
REVIEW_NO_SCOPE = "def sarif_review(root, sarif):\n    from wise_ci._sarif import Review\n    return Review(None, ())\n"
REVIEW_EMPTY_SCOPE = (
    "def sarif_review(root, sarif):\n"
    "    from wise_ci._sarif import Review, Scope\n"
    "    return Review(Scope('x/', frozenset()), ())\n"
)
CPP_FACTS = """import json
import sys
from pathlib import Path

import yaml

from wise_ci import _runner

check = next(found for found in _runner.discover("wise_ci").checks if found.name == "cpp")
shipped = yaml.safe_load((check.path / "codeql-config.yml").read_text(encoding="utf-8"))
files = sorted(check.file_set(Path(sys.argv[1])))
print(json.dumps({"shipped": shipped, "files": files, "directory": str(check.path)}))
"""
RUN_RUNNER = "import sys\n\nfrom wise_ci import _runner\n\nsys.exit(_runner.main(sys.argv[1:]))\n"
EXTRACTED = "cpp/diagnostics/successfully-extracted-files"
NOT_EXTRACTED_SOURCE = f"{cpp_project.DIRECTORY}/src/clean.c"
FPRIME_RULE = "wise-ci/fprime/implicit-this"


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
        GO_BUILD_FILES: The files of a Go module a CodeQL build runs over.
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
        sarif_review: str | None = None,
    ) -> None:
        """Write a valid mock check whose `main` runs one line.

        Args:
            name: The check's directory name.
            body: The one line `main` runs.
            github_api: The `GITHUB_API` declaration, or None for none.
            codeql: The `CODEQL` declaration, or None for none.
            file_set: The paths `file_set(root)` returns when `codeql` is declared and the file exists under the root.
            readme: Whether the check has its README.
            sarif_review: The source of a `sarif_review` function written after `file_set`, or None for none.
        """
        text = MOCK_HEADER
        if github_api is not None:
            text += f"\nGITHUB_API = {github_api}\n"
        if codeql is not None:
            text += (
                f"\nCODEQL = {codeql!r}\n\n\ndef file_set(root):\n"
                f"    return [path for path in {file_set or []!r} if (root / path).is_file()]\n"
            )
        if sarif_review is not None:
            text += f"\n\n{sarif_review}"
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
                [("pass_a", PASSING_BODY, False, True), ("pass_b", NOTHING_TO_JUDGE, False, True)],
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
                [("pass_a", PASSING_BODY, False, True), ("raises", RAISE, False, True)],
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
                [("api", PASSING_BODY, True, True), ("pass_a", PASSING_BODY, False, True)],
                [],
                False,
                {"api": "not run (CI only)", "pass_a": "passed"},
                0,
            ),
            id="row-8-api-check-outside-ci",
        ),
        pytest.param(
            Row([("api", PASSING_BODY, True, True)], [], True, {"api": "passed"}, 0),
            id="row-9-api-check-in-ci",
        ),
        pytest.param(
            Row(
                [("pass_a", PASSING_BODY, False, True), ("pass_b", PASSING_BODY, False, True)],
                ["pass_a"],
                False,
                {"pass_a": "passed"},
                0,
            ),
            id="row-10-named-check-only",
        ),
        pytest.param(
            Row([("pass_a", PASSING_BODY, False, True)], ["pass_a", "pass_a"], False, {"pass_a": "passed"}, 0),
            id="row-11-name-repeated-runs-once",
        ),
        pytest.param(
            Row([("api", PASSING_BODY, True, True)], ["api"], False, {"api": "not judged (CI only)"}, 1),
            id="row-14-api-check-named-outside-ci",
        ),
        pytest.param(
            Row(
                [("pass_a", PASSING_BODY, False, True), ("broken", PASSING_BODY, False, False)],
                [],
                False,
                {"broken": "not judged (no README.md)", "pass_a": "passed"},
                1,
            ),
            id="row-18-reported-entry-is-shown-and-fails-the-run",
        ),
        pytest.param(
            Row(
                [("pass_a", PASSING_BODY, False, True), ("broken", PASSING_BODY, False, False)],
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
        self.add_check("alpha_pass", PASSING_BODY)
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
            pytest.param(
                ("--codeql-go-build", "fail_a"),
                {},
                "wise-ci: error: argument CHECK: not allowed with argument --codeql-go-build",
                id="a check name with --codeql-go-build",
            ),
        ],
    )
    def test_a_refused_invocation_exits_2_before_anything_runs(
        self, argv: tuple[str, ...], tree: dict[str, str], last_line: str
    ) -> None:
        """An unknown name, a shared package or a check name beside `--codeql-matrix` or `--codeql-go-build` exits 2.

        Args:
            argv: The arguments given to the runner.
            tree: Any extra files written into the package.
            last_line: The line standard error ends with.
        """
        self.add_check("pass_a", PASSING_BODY)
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

    def matrix(self, result: RunResult) -> list[dict[str, str]]:
        """Read the `include` list from the `matrix=<JSON>` line a run printed, which a `config=<JSON object>` line follows.

        Args:
            result: The run.

        Returns:
            The `include` mappings, in the order printed.
        """
        lines = result.output.splitlines()
        assert len(lines) == 2, f"output was not a matrix line and a config line: {lines}"
        assert lines[0].startswith("matrix="), f"the first line was not the matrix: {lines}"
        assert isinstance(self.config(result), dict), f"the config line was not a JSON object: {lines}"
        return json.loads(lines[0].removeprefix("matrix="))["include"]

    def config(self, result: RunResult) -> dict[str, str]:
        """Read the language-to-configuration object from the `config=<JSON object>` line a run printed.

        Args:
            result: The run.

        Returns:
            Each language and its configuration's text.
        """
        lines = result.output.splitlines()
        assert len(lines) == 2 and lines[1].startswith("config="), f"output was not a config line second: {lines}"
        return json.loads(lines[1].removeprefix("config="))

    def add_language_checks(self) -> None:
        """Track `x.a` and `x.c`; add `a_lang` and `c_lang` (each with a file), `b_lang` (none) and `plain`."""
        self.repo.write("x.a", "")
        self.repo.write("x.c", "")
        self.add_check("a_lang", PASSING_BODY, codeql={"language": "a", "build-mode": "none"}, file_set=["x.a"])
        self.add_check("b_lang", PASSING_BODY, codeql={"language": "b", "build-mode": "none"}, file_set=["x.b"])
        self.add_check("c_lang", PASSING_BODY, codeql={"language": "c", "build-mode": "none"}, file_set=["x.c"])
        self.add_check("plain", PASSING_BODY)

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
        self.add_language_checks()

        result = self.run("--codeql-matrix")

        include = self.matrix(result)
        assert include == [
            {"language": "a", "build-mode": "none"},
            {"language": "c", "build-mode": "none"},
            {"language": "actions", "build-mode": "none"},
        ], f"include was {include}"
        assert [list(leg) for leg in include] == [["language", "build-mode"]] * 3, f"key order was {include}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def add_configured_checks(self, *, with_empty_b: bool = False, only_c: bool = False) -> None:
        """Track `x.a` and `x.c`; add `a_lang` with a configuration and `c_lang` with none, and optionally `b_lang`.

        Args:
            with_empty_b: Whether to add `b_lang`, which has a configuration and no file.
            only_c: Whether to add `c_lang` alone.
        """
        self.repo.write("x.a", "")
        self.repo.write("x.c", "")
        if not only_c:
            self.add_check("a_lang", PASSING_BODY, codeql={"language": "a", "build-mode": "none"}, file_set=["x.a"])
            self.write_tree({"a_lang/codeql-config.yml": A_CONFIG})
        if with_empty_b:
            self.add_check("b_lang", PASSING_BODY, codeql={"language": "b", "build-mode": "none"}, file_set=["x.b"])
            self.write_tree({"b_lang/codeql-config.yml": A_CONFIG})
        self.add_check("c_lang", PASSING_BODY, codeql={"language": "c", "build-mode": "none"}, file_set=["x.c"])

    def test_the_config_line_holds_a_key_for_every_leg_and_the_shipped_file_with_its_paths(self) -> None:
        """`config` has the keys `a` and `c`; `c` is empty, and `a`'s text is its file with `paths` its file set."""
        self.add_configured_checks()

        config = self.config(self.run("--codeql-matrix"))

        assert sorted(config) == ["a", "c"], f"config keys were {sorted(config)}"
        assert config["c"] == "", f"c was {config['c']!r}"
        assert yaml.safe_load(config["a"]) == {**yaml.safe_load(A_CONFIG), "paths": ["x.a"]}, f"a was {config['a']!r}"

    def test_a_language_with_no_file_has_no_key_in_the_config_line(self) -> None:
        """`b_lang` ships a configuration but tracks no file, so it has no leg and no key."""
        self.add_configured_checks(with_empty_b=True)

        config = self.config(self.run("--codeql-matrix"))

        assert "b" not in config, f"config keys were {sorted(config)}"

    def test_the_config_line_of_one_check_with_no_configuration_is_exactly_its_empty_value(self) -> None:
        """Only `c_lang`: the line is `config={"c": ""}`."""
        self.add_configured_checks(only_c=True)

        result = self.run("--codeql-matrix")

        assert result.output.splitlines()[1] == 'config={"c": ""}', f"output was {result.output!r}"

    def test_the_real_cpp_check_from_a_package_copy_ships_its_configuration_and_its_queries_pack(self) -> None:
        """The copy under the root's ignored `.venv` gives `c-cpp`; its `config` is the shipped file plus the pack."""
        self.repo.write(".gitignore", ".venv/\n")
        self.repo.write("tracked.c", "")
        self.repo.commit()
        self.repo.write("untracked.c", "", tracked=False)
        site = self.repo.root / ".venv" / "lib" / "site-packages"
        package_copy(site)
        found = run_in_copy(site, CPP_FACTS, str(self.repo.root))
        assert found.returncode == 0, f"reading the copy's cpp check exited {found.returncode}: {found.stderr[-500:]!r}"
        facts = json.loads(found.stdout)
        pack = Path(facts["directory"]).resolve() / "queries"

        run = run_in_copy(site, RUN_RUNNER, "--codeql-matrix")

        lines = run.stdout.splitlines()
        assert run.returncode == 0, f"exit status {run.returncode}, standard error {run.stderr!r}"
        assert {"language": "c-cpp", "build-mode": "none"} in json.loads(lines[0].removeprefix("matrix="))["include"], (
            f"output was {lines}"
        )
        queries = [*facts["shipped"]["queries"], {"uses": f"./{pack.relative_to(self.repo.root.resolve()).as_posix()}"}]
        expected = {
            **{key: value for key, value in facts["shipped"].items() if key != "paths"},
            "queries": queries,
            "paths": facts["files"],
        }
        config = yaml.safe_load(json.loads(lines[1].removeprefix("config="))["c-cpp"])
        assert config == expected, f"c-cpp's configuration was {config}, expected {expected}"
        assert facts["files"] == ["tracked.c"], f"the check's file set was {facts['files']}"

    def test_a_check_shipping_a_queries_pack_outside_the_root_is_refused(self) -> None:
        """A check with a file and a `queries/` directory outside the repository root fails the matrix, naming it."""
        self.repo.write("x.q", "")
        self.add_check("q_lang", PASSING_BODY, codeql={"language": "q", "build-mode": "none"}, file_set=["x.q"])
        self.write_tree({"q_lang/codeql-config.yml": A_CONFIG, "q_lang/queries/qlpack.yml": "name: q\n"})

        result = self.run("--codeql-matrix")

        assert result.stderr == "wise-ci: q_lang: queries/ is outside the repository root\n", (
            f"standard error was {result.stderr!r}"
        )
        assert result.status == 1, f"exit status {result.status}, expected 1"

    @pytest.mark.parametrize("real", [False, True], ids=["a-mock-with-no-file", "the-real-package-with-no-c-file"])
    def test_a_check_with_no_file_is_not_composed_so_its_queries_pack_is_not_read(self, real: bool) -> None:
        """A check whose file set is empty has no leg and no key, though its `queries/` is outside the root.

        Args:
            real: Whether the package is the real `wise_ci` over a repository tracking no C or C++ file.
        """
        if real:
            self.repo.write("module.py", "")
            self.repo.commit()
        else:
            self.add_check("q_lang", PASSING_BODY, codeql={"language": "q", "build-mode": "none"}, file_set=[])
            self.write_tree({"q_lang/codeql-config.yml": A_CONFIG, "q_lang/queries/qlpack.yml": "name: q\n"})

        result = self.run("--codeql-matrix", package=_runner.PACKAGE if real else None)

        assert result.status == 0, f"exit status {result.status}, standard error {result.stderr!r}"
        assert not {"q", "c-cpp"} & set(self.config(result)), f"config keys were {sorted(self.config(result))}"

    def test_the_codeql_matrix_reads_each_file_set_from_the_root_whatever_the_start(self) -> None:
        """Started in a subdirectory, `--codeql-matrix` lists the same legs as from the root."""
        self.add_language_checks()
        self.repo.write("sub/file.txt", "x\n")
        from_root = self.matrix(self.run("--codeql-matrix"))

        from_subdirectory = self.matrix(self.run("--codeql-matrix", cwd=self.repo.root / "sub"))

        assert from_subdirectory == from_root, f"include was {from_subdirectory}, from the root {from_root}"

    def test_the_real_python_declaration_reaches_the_matrix(self) -> None:
        """`python`'s own declaration reaches the matrix through the real package."""
        self.repo.write("module.py", "")
        self.repo.commit()

        result = self.run("--codeql-matrix", package=_runner.PACKAGE)

        include = self.matrix(result)
        assert include == [
            {"language": "python", "build-mode": "none"},
            {"language": "actions", "build-mode": "none"},
        ], f"include was {include}"
        assert [list(leg) for leg in include] == [["language", "build-mode"]] * 2, f"key order was {include}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def test_the_real_go_declaration_reaches_the_matrix_as_a_manual_build(self) -> None:
        """`go`'s own declaration reaches the matrix through the real package, with `build-mode` `manual`."""
        self.repo.write("gosrc/go.mod", "module example.com/gosrc\n\ngo 1.26\n")
        self.repo.write("gosrc/a.go", "// Package gosrc is a seed.\npackage gosrc\n")
        self.repo.commit()

        result = self.run("--codeql-matrix", package=_runner.PACKAGE)

        include = self.matrix(result)
        assert include == [
            {"language": "go", "build-mode": "manual"},
            {"language": "actions", "build-mode": "none"},
        ], f"include was {include}"
        assert [list(leg) for leg in include] == [["language", "build-mode"]] * 2, f"key order was {include}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def test_the_real_typescript_declaration_reaches_the_matrix_with_no_build(self) -> None:
        """`typescript`'s own declaration reaches the matrix through the real package, as `javascript-typescript`."""
        self.repo.write("tssrc/package.json", '{"name": "tssrc", "private": true}\n')
        self.repo.write("tssrc/tsconfig.json", "{}\n")
        self.repo.write("tssrc/a.ts", "export const a = 1;\n")
        self.repo.commit()

        result = self.run("--codeql-matrix", package=_runner.PACKAGE)

        include = self.matrix(result)
        assert include == [
            {"language": "javascript-typescript", "build-mode": "none"},
            {"language": "actions", "build-mode": "none"},
        ], f"include was {include}"
        assert [list(leg) for leg in include] == [["language", "build-mode"]] * 2, f"key order was {include}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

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
        self.add_check("a_pass", PASSING_BODY)

        result = self.run(env={"GITHUB_STEP_SUMMARY": str(self.summary_path)})

        assert "::group::" not in result.output, f"a log group was opened outside CI: {result.output!r}"
        assert "::endgroup::" not in result.output, f"a log group was closed outside CI: {result.output!r}"
        assert result.summary is None, f"a step summary was written outside CI: {result.summary!r}"

    def write_config(self, text: str) -> None:
        """Write and stage `wise-ci.toml` at the repository's root.

        Args:
            text: The file's content.
        """
        self.repo.write("wise-ci.toml", text)

    def use_prepare(self, source: str, *arguments: str) -> None:
        """Write a Python program into the repository and declare it as the prepare, committed.

        Args:
            source: The program's text.
            *arguments: The arguments the prepare passes it after its path.
        """
        self.repo.write("prepare.py", source)
        argv = [sys.executable, "prepare.py", *arguments]
        self.repo.declare_key("environment", "prepare", argv)
        self.repo.commit()

    def add_a_and_z_checks(self, a_body: str = PASSING_BODY) -> None:
        """Add the two mock checks the file row's cases run beside, named so neither's place is its name's.

        Args:
            a_body: The line `a_check`'s `main` runs.
        """
        self.add_check("a_check", a_body)
        self.add_check("z_check", PASSING_BODY)

    def test_without_a_tracked_file_there_is_no_file_row(self) -> None:
        """A repository tracking no `wise-ci.toml` gets no row for it, and both checks run."""
        self.add_a_and_z_checks()

        result = self.run(env=self.ci)

        assert result.verdicts == {"a_check": "passed", "z_check": "passed"}, f"verdicts were {result.verdicts}"
        assert FILE_ROW not in result.output, f"the file row appeared in the output: {result.output!r}"
        assert result.summary is not None and FILE_ROW not in result.summary, f"summary was {result.summary!r}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def test_a_valid_file_with_no_prepare_is_a_passed_row_printed_first(self) -> None:
        """A valid file with no prepare is a `passed` row, first in the table, printed like a check's."""
        self.write_config("[environment]\n")
        self.add_a_and_z_checks()

        result = self.run(env=self.ci)

        lines = result.output.splitlines()
        assert list(result.verdicts) == [FILE_ROW, "a_check", "z_check"], f"table order was {list(result.verdicts)}"
        assert result.verdicts[FILE_ROW] == "passed", f"the file row's words were {result.verdicts[FILE_ROW]!r}"
        assert f"::group::wise-ci: {FILE_ROW}" in lines, f"the file row had no group header: {lines}"
        assert f"wise-ci: {FILE_ROW}: passed" in lines, f"the file row had no verdict line: {lines}"
        assert result.summary == (
            f"| Check | Verdict |\n|---|---|\n| {FILE_ROW} | passed |\n| a_check | passed |\n| z_check | passed |\n"
        ), f"summary was {result.summary!r}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def test_an_invalid_file_is_a_not_judged_row_with_the_readers_message(self) -> None:
        """An invalid file's row reads `not judged (<message>)` with the reader's own message; checks still run."""
        self.write_config("[environment]\n\nprepare ==\n")
        self.add_a_and_z_checks()
        with pytest.raises(_config.ConfigError) as refused:
            _config.read(self.repo.root)

        result = self.run()

        assert result.verdicts.get(FILE_ROW) == f"not judged ({refused.value})", f"verdicts were {result.verdicts}"
        assert result.verdicts["a_check"] == "passed", f"a_check did not run: {result.verdicts}"
        assert result.verdicts["z_check"] == "passed", f"z_check did not run: {result.verdicts}"
        assert result.status == 1, f"exit status {result.status}, expected 1"

    def test_a_prepare_that_exits_0_is_passed_and_its_output_is_the_rows(self) -> None:
        """A prepare exiting 0 is `passed`, and what it prints lies between the row's header and its verdict line."""
        self.use_prepare(PRINT_MARKER)
        self.add_a_and_z_checks()

        result = self.run()

        lines = result.output.splitlines()
        wanted = (f"wise-ci: {FILE_ROW}", "prepare-marker", f"wise-ci: {FILE_ROW}: passed")
        assert all(line in lines for line in wanted), (
            f"the header, the marker and the verdict line were not all in {lines}"
        )
        header, marker, verdict = (lines.index(line) for line in wanted)
        assert header < marker < verdict, f"the prepare's line was not between header and verdict: {lines}"
        assert result.verdicts[FILE_ROW] == "passed", f"the file row's words were {result.verdicts[FILE_ROW]!r}"

    @pytest.mark.parametrize(
        ("source", "words"),
        [
            pytest.param("import sys\nsys.exit(3)", "failed (exit 3)", id="row-5-exits-3"),
            pytest.param(
                "import os, signal\nos.kill(os.getpid(), signal.SIGTERM)", "failed (signal SIGTERM)", id="row-6-sigterm"
            ),
        ],
    )
    def test_a_prepare_that_does_not_exit_0_fails_the_row_and_the_run(self, source: str, words: str) -> None:
        """A prepare exiting nonzero or killed by a signal fails the row; both checks run; the run exits 1.

        Args:
            source: The prepare program's text.
            words: The row's expected words.
        """
        self.use_prepare(source)
        self.add_a_and_z_checks()

        result = self.run()

        assert result.verdicts == {FILE_ROW: words, "a_check": "passed", "z_check": "passed"}, (
            f"verdicts were {result.verdicts}, expected the row {words!r} and both checks passed"
        )
        assert result.status == 1, f"exit status {result.status}, expected 1 with both checks passed"

    def test_a_prepare_that_cannot_start_names_the_exception(self) -> None:
        """A prepare whose program does not exist fails with `cannot start: FileNotFoundError: `."""
        self.write_config('[environment]\nprepare = ["/nonexistent/prepare-program"]\n')
        self.add_a_and_z_checks()

        result = self.run()

        words = result.verdicts.get(FILE_ROW, "")
        assert words.startswith("failed (cannot start: FileNotFoundError: "), f"verdicts were {result.verdicts}"
        assert result.status == 1, f"exit status {result.status}, expected 1"

    def test_each_prepare_element_is_one_literal_argument(self) -> None:
        """Shell syntax in a prepare element reaches the program as the literal text, and nothing runs it."""
        self.use_prepare(PRINT_ARGUMENTS, "a;b", "$(touch x)", "*")
        self.add_a_and_z_checks()

        result = self.run()

        assert f"arguments={json.dumps(['a;b', '$(touch x)', '*'])}" in result.output.splitlines(), (
            f"standard output was {result.output!r}"
        )
        assert not (self.repo.root / "x").exists(), "a command substitution in a prepare element ran"

    def test_the_prepare_runs_at_the_repository_root(self) -> None:
        """The prepare starts at the repository's root even when the runner starts below it."""
        self.repo.write("sub/file.txt", "x\n")
        self.use_prepare(PRINT_WORKING_DIRECTORY)
        self.add_a_and_z_checks()

        result = self.run(cwd=self.repo.root / "sub")

        printed = next(line for line in result.output.splitlines() if line.startswith("cwd="))
        assert Path(printed.removeprefix("cwd=")).resolve() == self.repo.root.resolve(), f"prepare printed {printed}"

    def test_the_prepare_does_not_see_the_token(self) -> None:
        """`GITHUB_TOKEN` in the runner's environment does not reach the prepare."""
        self.use_prepare(LEAKING_BODY)
        self.add_a_and_z_checks()

        result = self.run(env={"GITHUB_TOKEN": "tok-123", **self.ci})

        assert "token=None" in result.output.splitlines(), f"standard output was {result.output!r}"

    def test_the_prepare_runs_before_the_checks(self) -> None:
        """What the prepare writes is there when a check starts."""
        self.use_prepare(WRITE_PREPARED_MARKER)
        self.add_a_and_z_checks(PRINT_PREPARED_MARKER)

        result = self.run()

        assert "prepared=True" in result.output.splitlines(), f"standard output was {result.output!r}"

    def test_a_selection_still_prints_the_row_and_runs_the_prepare(self) -> None:
        """Naming one check still prints the file row and runs the prepare."""
        self.use_prepare(WRITE_PREPARED_MARKER)
        self.add_a_and_z_checks()

        result = self.run("a_check")

        assert result.verdicts == {FILE_ROW: "passed", "a_check": "passed"}, f"verdicts were {result.verdicts}"
        assert (self.repo.root / MARKER_FILE).exists(), "the prepare did not run on a selection"

    def test_the_codeql_matrix_reads_no_file_and_runs_no_prepare(self) -> None:
        """`--codeql-matrix` over an invalid file with a prepare exits 0, prints its line only and runs nothing."""
        self.repo.write("prepare.py", WRITE_PREPARED_MARKER)
        self.write_config(f'[environment]\nprepare = [{json.dumps(sys.executable)}, "prepare.py"]\nbogus = 1\n')
        self.add_a_and_z_checks()

        result = self.run("--codeql-matrix")

        assert self.matrix(result) == [{"language": "actions", "build-mode": "none"}], f"output was {result.output!r}"
        assert result.verdicts == {}, f"a verdict table was printed: {result.verdicts}"
        assert not (self.repo.root / MARKER_FILE).exists(), "the prepare ran under --codeql-matrix"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    @pytest.mark.parametrize(
        ("source", "words"),
        [
            pytest.param(
                REWRITE_TWO_FILES,
                "failed (the prepare changed tracked files: a/b.txt, z.txt)",
                id="row-14-rewrites-two-tracked-files",
            ),
            pytest.param(
                DELETE_TRACKED_FILE,
                "failed (the prepare changed tracked files: tracked.txt)",
                id="row-15-deletes-a-tracked-file",
            ),
            pytest.param(LEAVE_ALONE, "passed", id="row-17-a-file-edited-before-the-run-is-not-the-prepares"),
            pytest.param(
                REWRITE_EDITED_FILE,
                "failed (the prepare changed tracked files: edited.txt)",
                id="row-18-rewrites-the-file-edited-before-the-run",
            ),
            pytest.param(
                RETARGET_LINK,
                "failed (the prepare changed tracked files: link)",
                id="row-19-retargets-a-symlink-to-equal-bytes",
            ),
            pytest.param(
                REPLACE_WITH_DIRECTORY,
                "failed (the prepare changed tracked files: tracked.txt)",
                id="row-20-replaces-a-file-with-a-directory",
            ),
            pytest.param(REWRITE_AND_EXIT_3, "failed (exit 3)", id="row-21-a-rewrite-and-exit-3-is-only-exit-3"),
        ],
    )
    def test_the_prepares_changes_to_tracked_files_fail_the_row(self, source: str, words: str) -> None:
        """A prepare that changes what git tracks fails the row naming each path; an earlier edit is not its change.

        Args:
            source: The prepare program's text.
            words: The file row's expected words.
        """
        self.repo.seed(
            {
                "a/b.txt": "original\n",
                "z.txt": "original\n",
                "tracked.txt": "original\n",
                "edited.txt": "original\n",
                "one.txt": "same bytes\n",
                "two.txt": "same bytes\n",
                "link": Link("one.txt"),
            }
        )
        self.use_prepare(source)
        (self.repo.root / "edited.txt").write_text("edited before the run\n")
        self.add_a_and_z_checks()

        result = self.run()

        assert result.verdicts.get(FILE_ROW) == words, f"the file row's words were {result.verdicts.get(FILE_ROW)!r}"
        assert result.status == (0 if words == "passed" else 1), f"exit status {result.status}"

    def test_a_prepare_that_writes_an_untracked_file_passes(self) -> None:
        """A prepare that leaves an untracked file behind passes the row."""
        self.use_prepare(WRITE_UNTRACKED_FILE)
        self.add_a_and_z_checks()

        result = self.run()

        assert result.verdicts[FILE_ROW] == "passed", f"the file row's words were {result.verdicts[FILE_ROW]!r}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def run_prepare_option(self) -> tuple[RunResult, list[str]]:
        """Run `--prepare` over two passing mock checks.

        Returns:
            The run, and its output and error lines together.
        """
        self.add_a_and_z_checks()
        result = self.run("--prepare")
        return result, (result.output + result.stderr).splitlines()

    def test_the_prepare_option_runs_the_prepare_and_the_file_row_alone(self) -> None:
        """`--prepare` runs the prepare and prints the file row, and runs no check."""
        self.use_prepare(WRITE_PREPARED_MARKER)

        result, lines = self.run_prepare_option()

        assert f"wise-ci: {FILE_ROW}: passed" in lines, f"output was {lines}"
        assert (self.repo.root / MARKER_FILE).exists(), "the prepare did not run"
        assert not any("a_check" in line or "z_check" in line for line in lines), f"a check ran: {lines}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def test_the_prepare_option_fails_on_a_failing_prepare(self) -> None:
        """`--prepare` with a prepare exiting 3 prints `failed (exit 3)` and exits 1."""
        self.use_prepare("import sys\nsys.exit(3)")

        result, lines = self.run_prepare_option()

        assert f"wise-ci: {FILE_ROW}: failed (exit 3)" in lines, f"output was {lines}"
        assert result.status == 1, f"exit status {result.status}, expected 1"

    def test_the_prepare_option_prints_nothing_without_a_tracked_file(self) -> None:
        """`--prepare` with no tracked `wise-ci.toml` prints nothing, runs no check and exits 0."""
        result, _ = self.run_prepare_option()

        assert (result.output, result.stderr) == ("", ""), f"output was {result.output!r}, error {result.stderr!r}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def test_the_prepare_option_passes_a_file_with_no_prepare(self) -> None:
        """`--prepare` over a valid file with no prepare prints a passed row alone and exits 0."""
        self.write_config("[environment]\n")

        result, lines = self.run_prepare_option()

        assert f"wise-ci: {FILE_ROW}: passed" in lines, f"output was {lines}"
        assert not any("a_check" in line for line in lines), f"a check ran: {lines}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def test_the_prepare_option_reports_a_file_that_does_not_parse(self) -> None:
        """`--prepare` over a file that does not parse prints the not judged row alone and exits 1."""
        self.write_config("[environment]\n\nprepare ==\n")
        with pytest.raises(_config.ConfigError) as refused:
            _config.read(self.repo.root)

        result, lines = self.run_prepare_option()

        assert f"wise-ci: {FILE_ROW}: not judged ({refused.value})" in lines, f"output was {lines}"
        assert not any("a_check" in line for line in lines), f"a check ran: {lines}"
        assert result.status == 1, f"exit status {result.status}, expected 1"

    def write_sarif(self, text: str, stem: str = "actions") -> Path:
        """Write a `.sarif` file where `--codeql-sarif` reads it under a case-owned `RUNNER_TEMP`.

        Args:
            text: The file's content.
            stem: The file's name without its suffix.

        Returns:
            The file's path.
        """
        path = self.package_dir.parent / "runner-temp" / _runner.SARIF_DIRECTORY / f"{stem}.sarif"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def run_codeql_sarif(self, cwd: Path | None = None, package: str | None = None) -> RunResult:
        """Run `--codeql-sarif` with `RUNNER_TEMP` naming the case's directory.

        Args:
            cwd: Where the run starts, the root when None.
            package: The package to walk, the case's mock package when None.

        Returns:
            The run.
        """
        return self.run(
            "--codeql-sarif",
            cwd=cwd,
            package=package,
            env={"RUNNER_TEMP": str(self.package_dir.parent / "runner-temp")},
        )

    @pytest.mark.parametrize("from_subdirectory", [False, True], ids=["relative-uri", "file-uri-from-a-subdirectory"])
    def test_the_codeql_sarif_option_drops_results_in_untracked_files(self, from_subdirectory: bool) -> None:
        """`--codeql-sarif` rewrites `actions.sarif` without its untracked results and prints their count.

        Args:
            from_subdirectory: Whether the results are `file:` URIs under the root and the run starts below it.
        """
        self.repo.write("src/tracked.py", "x\n")
        self.repo.write("src/untracked.py", "x\n", tracked=False)
        base = f"file://{self.repo.root}/" if from_subdirectory else ""
        kept = sarif_result(f"{base}src/tracked.py", "kept")
        path = self.write_sarif(json.dumps(document([kept, sarif_result(f"{base}src/untracked.py", "gone")])))

        result = self.run_codeql_sarif(cwd=self.repo.root / "src" if from_subdirectory else None)

        assert json.loads(path.read_text()) == document([kept]), f"the rewritten file was {path.read_text()!r}"
        count = f"codeql-sarif: {path}: 1 results in untracked files dropped"
        assert count in result.output.splitlines(), f"standard output was {result.output!r}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    def test_the_codeql_sarif_option_refuses_a_file_that_is_not_json(self) -> None:
        """A file that is not JSON is named with its cause, left as it was, and the run exits 1."""
        path = self.write_sarif("{not json")

        result = self.run_codeql_sarif()

        assert any(line.startswith(f"codeql-sarif: {path}: ") for line in result.stderr.splitlines()), (
            f"standard error was {result.stderr!r}"
        )
        assert path.read_text() == "{not json", f"the file became {path.read_text()!r}"
        assert result.status == 1, f"exit status {result.status}, expected 1"

    @pytest.mark.parametrize(
        ("stem", "accepted"),
        [
            pytest.param("cpp", True, id="cpp-is-the-c-cpp-analysis"),
            pytest.param("javascript", True, id="javascript-is-the-javascript-typescript-analysis"),
            pytest.param("go", True, id="go-is-its-own-stem"),
            pytest.param("c", False, id="c-is-no-analysis"),
            pytest.param("x", False, id="x-is-no-analysis"),
        ],
    )
    def test_a_sarif_file_is_matched_to_the_check_whose_analysis_it_is(self, stem: str, accepted: bool) -> None:
        """`cpp.sarif`, `javascript.sarif` and `go.sarif` are accepted; any other stem is refused unread.

        Args:
            stem: The file's name without its suffix.
            accepted: Whether a mock check declares the analysis.
        """
        for name, language in (("cpp_lang", "c-cpp"), ("ts_lang", "javascript-typescript"), ("go_lang", "go")):
            self.add_check(name, PASSING_BODY, codeql={"language": language, "build-mode": "none"}, file_set=[])
        text = json.dumps(document([]))
        path = self.write_sarif(text, stem)

        result = self.run_codeql_sarif()

        refusal = f"codeql-sarif: {path}: no check declares this analysis"
        assert (refusal in result.stderr.splitlines()) == (not accepted), f"standard error was {result.stderr!r}"
        assert result.status == (0 if accepted else 1), f"exit status {result.status}"
        if not accepted:
            assert path.read_text() == text, f"the file became {path.read_text()!r}"

    def test_every_sarif_file_that_is_not_json_is_named(self) -> None:
        """Two files that are not JSON are each named with their cause, and the run exits 1."""
        for name, language in (("a_lang", "a"), ("b_lang", "b")):
            self.add_check(name, PASSING_BODY, codeql={"language": language, "build-mode": "none"}, file_set=[])
        paths = [self.write_sarif("{not json", stem) for stem in ("a", "b")]

        result = self.run_codeql_sarif()

        lines = result.stderr.splitlines()
        for path in paths:
            named = [line for line in lines if line.startswith(f"codeql-sarif: {path}: ")]
            assert named, f"standard error did not name {path}: {result.stderr!r}"
            assert "no check declares" not in named[0], f"{path} was refused as no check's: {named}"
        assert result.status == 1, f"exit status {result.status}, expected 1"

    @pytest.mark.parametrize(
        ("hook", "counts"),
        [
            pytest.param(None, [], id="no-hook"),
            pytest.param(REVIEW_NO_SCOPE, ["0 files not analysed"], id="a-hook-with-no-scope-and-no-file"),
            pytest.param(
                REVIEW_EMPTY_SCOPE,
                ["0 results outside x/ scope dropped", "0 files not analysed"],
                id="a-hook-with-a-scope-and-no-file",
            ),
        ],
    )
    def test_each_edit_a_check_has_runs_and_prints_its_count_in_order(
        self, hook: str | None, counts: list[str]
    ) -> None:
        """Untracked results are always dropped; a scope drops only when the hook returns one; a hook adds its files.

        Args:
            hook: The mock check's `sarif_review` source, or None for none.
            counts: The count lines after the untracked one, each after `codeql-sarif: <path>: `.
        """
        self.repo.write("src/tracked.py", "x\n")
        self.repo.write("src/untracked.py", "x\n", tracked=False)
        self.add_check(
            "a_lang", PASSING_BODY, codeql={"language": "a", "build-mode": "none"}, file_set=[], sarif_review=hook
        )
        kept = sarif_result("src/tracked.py", "kept")
        path = self.write_sarif(json.dumps(document([kept, sarif_result("src/untracked.py", "gone")])), "a")

        result = self.run_codeql_sarif()

        assert json.loads(path.read_text()) == document([kept]), f"the rewritten file was {path.read_text()!r}"
        expected = [f"codeql-sarif: {path}: {count}" for count in ["1 results in untracked files dropped", *counts]]
        assert result.output.splitlines() == expected, f"standard output was {result.output!r}"
        assert result.status == 0, f"exit status {result.status}, expected 0"

    @pytest.mark.parametrize(
        ("raised", "line"),
        [
            pytest.param("the-path", "codeql-sarif: the-path: cause\n", id="row-9-a-refusal-with-a-path"),
            pytest.param(None, "codeql-sarif: cause\n", id="row-15-a-refusal-with-no-path"),
        ],
    )
    def test_a_review_hooks_refusal_is_printed_and_leaves_the_file_as_it_was(
        self, raised: str | None, line: str
    ) -> None:
        """The hook's `SarifError` reaches standard error as its words, with its path only when it has one.

        Args:
            raised: The path the hook's `SarifError` holds, or None.
            line: The one line standard error is.
        """
        self.add_check(
            "a_lang",
            PASSING_BODY,
            codeql={"language": "a", "build-mode": "none"},
            file_set=[],
            sarif_review=RAISING_HOOK.format(path=raised),
        )
        text = json.dumps(document([]))
        path = self.write_sarif(text, "a")

        result = self.run_codeql_sarif()

        assert result.stderr == line, f"standard error was {result.stderr!r}"
        assert path.read_text() == text, f"the file became {path.read_text()!r}"
        assert result.status == 1, f"exit status {result.status}, expected 1"

    def test_the_cpp_hook_drops_flight_results_outside_flight_code_and_adds_the_unextracted_file(self) -> None:
        """Over the prepared builder, an F´ result in test code goes, the flight unit's stays, a file is unextracted."""
        fixtures.build_valid(self.repo)
        cpp_project.assert_toolchain()
        self.repo.commit()
        cpp_project.Compiled(self.repo).prepare()
        self.capfd.readouterr()
        _testing.set_environ(self.monkeypatch, self.repo.env)
        extracted = [
            name
            for name in cpp_project.FILES
            if name.endswith((".c", ".cpp", ".h", ".hpp")) and name != NOT_EXTRACTED_SOURCE
        ]
        sarif = document(
            [
                sarif_result(cpp_project.FLIGHT_UNIT, FPRIME_RULE),
                sarif_result(f"{cpp_project.DIRECTORY}/test/foo_test.cpp", FPRIME_RULE),
            ]
        )
        sarif["runs"][0]["invocations"][0]["toolExecutionNotifications"] = [
            {"descriptor": {"id": EXTRACTED}, "locations": [{"physicalLocation": {"artifactLocation": {"uri": name}}}]}
            for name in extracted
        ]
        path = self.write_sarif(json.dumps(sarif), "cpp")

        result = self.run_codeql_sarif(package=_runner.PACKAGE)

        kept = sorted(
            (found["ruleId"], found["locations"][0]["physicalLocation"]["artifactLocation"]["uri"])
            for found in json.loads(path.read_text())["runs"][0]["results"]
        )
        assert kept == sorted(
            [(FPRIME_RULE, cpp_project.FLIGHT_UNIT), ("wise-ci/cpp/not-extracted", NOT_EXTRACTED_SOURCE)]
        ), f"the results were {kept}"
        assert result.output.splitlines() == [
            f"codeql-sarif: {path}: 0 results in untracked files dropped",
            f"codeql-sarif: {path}: 1 results outside wise-ci/fprime/ scope dropped",
            f"codeql-sarif: {path}: 1 files not analysed",
        ], f"standard output was {result.output!r}"
        assert result.status == 0, f"exit status {result.status}, standard error {result.stderr!r}"

    @pytest.mark.parametrize(
        "runner_temp",
        [pytest.param(None, id="unset"), pytest.param("", id="empty")],
    )
    def test_the_codeql_sarif_option_needs_runner_temp(self, runner_temp: str | None) -> None:
        """An unset or empty `RUNNER_TEMP` is refused with one line, and no file is read.

        Args:
            runner_temp: The variable's value, or None when unset.
        """
        path = self.repo.root / _runner.SARIF_DIRECTORY / "actions.sarif"
        path.parent.mkdir()
        path.write_text("{not json")

        result = self.run("--codeql-sarif", env=None if runner_temp is None else {"RUNNER_TEMP": runner_temp})

        assert result.stderr == RUNNER_TEMP_UNSET, f"standard error was {result.stderr!r}"
        assert str(path) not in result.stderr + result.output, f"the file was read: {result.stderr!r}"
        assert path.read_text() == "{not json", f"the file became {path.read_text()!r}"
        assert result.status == 1, f"exit status {result.status}, expected 1"

    def test_the_codeql_matrix_option_appends_its_lines_to_github_output(self) -> None:
        """`--codeql-matrix` appends exactly the lines it prints, each ending in a newline, to the file."""
        output_file = self.package_dir.parent / "github-output"
        output_file.write_text("existing=1\n")
        self.add_a_and_z_checks()

        result = self.run("--codeql-matrix", env={"GITHUB_OUTPUT": str(output_file)})

        assert result.output.startswith("matrix=") and result.output.endswith("\n"), f"output was {result.output!r}"
        assert output_file.read_text() == "existing=1\n" + result.output, f"the file held {output_file.read_text()!r}"

    @pytest.mark.parametrize(
        "github_output",
        [pytest.param(None, id="unset"), pytest.param("", id="empty")],
    )
    def test_the_codeql_matrix_option_only_prints_without_github_output(self, github_output: str | None) -> None:
        """With `GITHUB_OUTPUT` unset or empty the option prints its lines and creates no file.

        Args:
            github_output: The variable's value, or None when unset.
        """
        self.add_a_and_z_checks()
        tmp_path = self.package_dir.parent
        before = (sorted(os.listdir(self.repo.root)), sorted(os.listdir(tmp_path)))

        result = self.run("--codeql-matrix", env=None if github_output is None else {"GITHUB_OUTPUT": github_output})

        assert result.output.startswith("matrix="), f"output was {result.output!r}"
        assert (sorted(os.listdir(self.repo.root)), sorted(os.listdir(tmp_path))) == before, "a file was created"

    def test_the_codeql_matrix_option_names_an_unwritable_github_output(self) -> None:
        """A `GITHUB_OUTPUT` under a directory that does not exist is named with the OS's message; the run exits 1."""
        target = self.package_dir.parent / "no-such-directory" / "output"
        self.add_a_and_z_checks()

        result = self.run("--codeql-matrix", env={"GITHUB_OUTPUT": str(target)})

        expected = f"wise-ci: --codeql-matrix: cannot write GITHUB_OUTPUT {target}: {os.strerror(errno.ENOENT)}"
        assert expected in result.stderr, f"standard error was {result.stderr!r}"
        assert result.status == 1, f"exit status {result.status}, expected 1"

    GO_BUILD_FILES = {
        "gosrc/go.mod": "module example.com/gosrc\n\ngo 1.26\n",
        "gosrc/a.go": "// Package gosrc is a seed.\npackage gosrc\n",
        "gosrc/sub/go.mod": "module example.com/gosrc/sub\n\ngo 1.26\n",
        "gosrc/sub/b.go": "// Package sub is a seed.\npackage sub\n",
    }

    def put_mock_go_first_on_path(self) -> Path:
        """Write the mock `go` and put its directory first on the `PATH`.

        The mock appends one JSON line (its arguments after `go`, its working directory and the environment it was
        started with, read from `/proc/self/environ`) to a record file, then exits with the status the file
        `exit-status` in its working directory holds, or 0. It is reached only by a lookup on the `PATH`, as the
        CodeQL tracer's wrapper is.

        Returns:
            The record file.
        """
        directory = self.package_dir.parent / "mock-go"
        directory.mkdir()
        record = directory / "record.jsonl"
        mock = directory / "go"
        mock.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\nfrom pathlib import Path\n"
            "raw = Path('/proc/self/environ').read_bytes().decode().split('\\0')\n"
            "environment = dict(item.split('=', 1) for item in raw if item)\n"
            f"with open({str(record)!r}, 'a') as handle:\n"
            "    handle.write(json.dumps({'argv': ['go', *sys.argv[1:]], 'cwd': os.getcwd(), 'env': environment}) + '\\n')\n"
            "status = Path('exit-status')\n"
            "sys.exit(int(status.read_text()) if status.exists() else 0)\n"
        )
        mock.chmod(0o755)
        self.monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ['PATH']}")
        return record

    @staticmethod
    def recorded_calls(record: Path) -> list[dict[str, object]]:
        """Read the calls the mock `go` recorded.

        Args:
            record: The record file.

        Returns:
            Each call's `argv`, `cwd` and `env`, in order; none when the mock was never reached.
        """
        return [json.loads(line) for line in record.read_text().splitlines()] if record.exists() else []

    @pytest.mark.parametrize(
        ("files", "directories", "printed"),
        [
            pytest.param(
                GO_BUILD_FILES,
                ["gosrc", "gosrc/sub"],
                ["codeql-go-build: gosrc: passed", "codeql-go-build: gosrc/sub: passed"],
                id="two-nested-modules",
            ),
            pytest.param(
                {
                    "go.mod": "module example.com/root\n\ngo 1.26\n",
                    "a.go": "// Package root is a seed.\npackage root\n",
                },
                ["."],
                ["codeql-go-build: .: passed"],
                id="the-root-module",
            ),
        ],
    )
    def test_codeql_go_build_builds_each_module_from_its_own_directory_with_a_bare_go(
        self, files: dict[str, str], directories: list[str], printed: list[str]
    ) -> None:
        """Each module's call is `go build ./...` from its directory, in layout order, by a lookup on the `PATH`.

        Args:
            files: The files the repository tracks.
            directories: Each module's directory, in the order `layout` gives them.
            printed: The lines standard output holds.
        """
        self.repo.seed(files)
        self.repo.commit()
        record = self.put_mock_go_first_on_path()

        result = self.run("--codeql-go-build")

        calls = self.recorded_calls(record)
        assert [call["argv"] for call in calls] == [["go", "build", "./..."]] * len(directories), f"calls were {calls}"
        assert [Path(str(call["cwd"])).resolve() for call in calls] == [
            (self.repo.root / directory).resolve() for directory in directories
        ], f"working directories were {[call['cwd'] for call in calls]}"
        assert result.output.splitlines() == printed, f"standard output was {result.output!r}"
        assert result.status == 0, f"exit status {result.status}, expected 0; standard error {result.stderr!r}"

    def test_codeql_go_build_runs_under_the_go_environment_with_cgo_off_and_the_tracers_variables_kept(self) -> None:
        """Each call's environment is `child_env()` over the caller's plus `CGO_ENABLED=0`; `CODEQL_*`, `LD_PRELOAD` stay."""
        self.repo.seed(self.GO_BUILD_FILES)
        self.repo.commit()
        record = self.put_mock_go_first_on_path()
        caller = {"CODEQL_X": "1", "LD_PRELOAD": "/nonexistent/tracer.so", "GOFLAGS": "-tags=x"}
        for name, value in caller.items():
            self.monkeypatch.setenv(name, value)
        self.monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
        expected = {**go_environment.child_env(), "CGO_ENABLED": "0"}

        self.run("--codeql-go-build")

        calls = self.recorded_calls(record)
        environments = [cast("dict[str, str]", call["env"]) for call in calls]
        assert len(environments) == 2, f"calls were {calls}"
        assert [env == expected for env in environments] == [True, True], f"environments were {environments}"
        assert [(env["CODEQL_X"], env["LD_PRELOAD"]) for env in environments] == [
            ("1", "/nonexistent/tracer.so")
        ] * 2, "the tracer's variables did not reach the child"

    def test_a_module_that_fails_to_build_fails_the_run_after_every_module_is_built(self) -> None:
        """The first module's call exits 2: its failure is named on standard error, the second is still built, exit 1."""
        self.repo.seed(self.GO_BUILD_FILES)
        self.repo.commit()
        record = self.put_mock_go_first_on_path()
        (self.repo.root / "gosrc" / "exit-status").write_text("2")

        result = self.run("--codeql-go-build")

        calls = self.recorded_calls(record)
        assert len(calls) == 2, f"calls were {calls}"
        assert result.output.splitlines() == ["codeql-go-build: gosrc/sub: passed"], (
            f"standard output was {result.output!r}"
        )
        assert "codeql-go-build: gosrc: failed (exit 2)" in result.stderr.splitlines(), (
            f"standard error was {result.stderr!r}"
        )
        assert result.status == 1, f"exit status {result.status}, expected 1"

    def test_codeql_go_build_with_no_tracked_go_mod_exits_1_and_builds_nothing(self) -> None:
        """No tracked `go.mod`: one line on standard error, no call, exit 1."""
        record = self.put_mock_go_first_on_path()

        result = self.run("--codeql-go-build")

        line = "codeql-go-build: no tracked go.mod, so nothing is built for the analysis"
        assert result.stderr.splitlines() == [line], f"standard error was {result.stderr!r}"
        assert self.recorded_calls(record) == [], "a module was built"
        assert result.status == 1, f"exit status {result.status}, expected 1"

    def test_codeql_go_build_names_each_module_whose_go_cannot_be_started(self) -> None:
        """With no `go` on the `PATH` every module reads `cannot start go` with the system's message; exit 1."""
        self.repo.seed(self.GO_BUILD_FILES)
        self.repo.commit()
        self.monkeypatch.setenv("PATH", _testing.isolated_path(self.package_dir.parent / "git-only", ["git"]))

        result = self.run("--codeql-go-build")

        message = os.strerror(errno.ENOENT)
        lines = result.stderr.splitlines()
        for directory in ("gosrc", "gosrc/sub"):
            line = f"codeql-go-build: {directory}: cannot start go: {message}"
            assert line in lines, f"standard error was {result.stderr!r}"
        assert result.status == 1, f"exit status {result.status}, expected 1"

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
            {"noreadme/__init__.py": INIT, "noreadme/check.py": VALID_CHECK},
            {},
            {"noreadme": "no README.md"},
            id="row-11-no-readme",
        ),
        pytest.param(
            {
                "noquery/__init__.py": INIT,
                "noquery/check.py": VALID_CHECK,
                "noquery/README.md": README,
                "noquery/codeql-config.yml": "paths: []\n",
            },
            {},
            {"noquery": "codeql-config.yml without CODEQL"},
            id="row-15-codeql-config-without-codeql",
        ),
        pytest.param(
            {
                "badhook/__init__.py": INIT,
                "badhook/check.py": f"{VALID_CHECK}\nCODEQL = {{'language': 'x', 'build-mode': 'none'}}\n"
                "\n\ndef file_set(root):\n    return []\n\n\nsarif_review = 'x'\n",
                "badhook/README.md": README,
            },
            {},
            {"badhook": "sarif_review is not callable"},
            id="row-16-a-hook-that-is-not-callable",
        ),
        pytest.param(
            {
                "nocodeql/__init__.py": INIT,
                "nocodeql/check.py": f"{VALID_CHECK}\n\ndef sarif_review(root, sarif):\n    return None\n",
                "nocodeql/README.md": README,
            },
            {},
            {"nocodeql": "sarif_review without CODEQL"},
            id="row-17-a-hook-with-no-codeql",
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
        """The composed repository passes its `wise-ci.toml` row and every check; each `GITHUB_API` check is not run."""
        composed = compose(self.package_dir.parent / "composed")
        discovery = _runner.discover(_runner.PACKAGE)

        result = self.run(package=_runner.PACKAGE, cwd=composed.root)

        expected = {FILE_ROW: "passed"} | {
            c.name: "not run (CI only)" if c.github_api else "passed" for c in discovery.checks
        }
        without_fixtures = [
            c.name for c in discovery.checks if not c.github_api and not (c.path / "fixtures.py").exists()
        ]
        assert result.status == 0, f"exit status {result.status}, verdicts {result.verdicts}"
        assert discovery.reported == (), f"discovery reported {discovery.reported}"
        assert without_fixtures == [], f"checks with no fixtures.py: {without_fixtures}"
        assert result.verdicts == expected, f"verdicts were {result.verdicts}, expected {expected}"


class TestCodeqlConfig:
    """`_runner.codeql_config(check, root)` over constructed checks, read as YAML."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Keep the case's directories: the check's and the repository's root.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.check_dir = tmp_path / "check"
        self.check_dir.mkdir()
        self.root = tmp_path / "root"
        self.root.mkdir()

    def compose(self, shipped: str | None, files: list[str]) -> dict[str, object] | None:
        """Compose the configuration of a check shipping the given file and holding the given file set.

        Args:
            shipped: The text of the check's `codeql-config.yml`, or None for none.
            files: The paths the check's `file_set` returns.

        Returns:
            The composed text read as YAML, or None.
        """
        if shipped is not None:
            (self.check_dir / "codeql-config.yml").write_text(shipped, encoding="utf-8")
        check = _runner.Check(
            "lang", self.check_dir, False, {"language": "l", "build-mode": "none"}, lambda _root: files
        )
        text = _runner.codeql_config(check, self.root)
        return None if text is None else yaml.safe_load(text)

    def test_a_check_shipping_no_configuration_gives_none(self) -> None:
        """No `codeql-config.yml` means no configuration."""
        found = self.compose(None, ["b.l", "a.l"])

        assert found is None, f"codeql_config returned {found!r}"

    def test_a_shipped_file_with_no_paths_gets_the_file_set_sorted(self) -> None:
        """The shipped data is kept and `paths` is the file set, sorted."""
        found = self.compose(A_CONFIG, ["b.l", "a.l"])

        assert found == {**yaml.safe_load(A_CONFIG), "paths": ["a.l", "b.l"]}, f"codeql_config returned {found!r}"

    def test_a_shipped_paths_key_is_replaced_never_merged(self) -> None:
        """A shipped `paths: [x]` gives `paths` the file set sorted."""
        found = self.compose("paths:\n  - x\n", ["b.l", "a.l"])

        assert found == {"paths": ["a.l", "b.l"]}, f"codeql_config returned {found!r}"

    def test_a_check_directory_holding_queries_gets_one_more_entry_naming_it_from_the_root(self) -> None:
        """The shipped `queries` entries are followed by `uses: ./<the directory relative to the root>/queries`."""
        self.check_dir = self.root / "site" / "lang"
        (self.check_dir / "queries").mkdir(parents=True)

        found = self.compose(A_CONFIG, ["a.l"])

        shipped = yaml.safe_load(A_CONFIG)
        expected = {**shipped, "queries": [*shipped["queries"], {"uses": "./site/lang/queries"}], "paths": ["a.l"]}
        assert found == expected, f"codeql_config returned {found!r}"

    def test_a_check_directory_holding_no_queries_keeps_the_shipped_entries(self) -> None:
        """No `queries/` beside the check leaves `queries` as shipped."""
        self.check_dir = self.root / "site" / "lang"
        self.check_dir.mkdir(parents=True)

        found = self.compose(A_CONFIG, ["a.l"])

        assert found == {**yaml.safe_load(A_CONFIG), "paths": ["a.l"]}, f"codeql_config returned {found!r}"
