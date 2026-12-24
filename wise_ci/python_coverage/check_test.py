"""Specifies `python_coverage`: the repository's own tests, run measured, must reach all of its product code.

The parts run in the order `locations`, `tests`, `skips`, `system tier`, `reach`, each under a `python_coverage:
<name>` header; `locations` stops the check when the repository's statement is unusable. `reach` is coverage.py's own
report over the product code, so a row finds its seed's file in that report: its coverage and its missing lines and
branches. Every unreached seed is its own file, so a row reads its own result and no other. The valid repository is
the shared Python project plus a system tier (`fixtures.build_valid`); the tree of seeds is built once and launched
once, and a row that edits a root or shared file, the environment or `wise-ci.toml` keeps its own launch.
"""

import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import python_project, wiring
from wise_ci._testing.repo import FixtureRepo, Run, render_toml
from wise_ci.python_coverage import check, fixtures

CHECK = "python_coverage"
PARTS = ("locations", "tests", "skips", "system tier", "reach")
RUN_NOT_REACHED_LINE = "not read: the run did not reach its tests"
NO_PRODUCT_LINE = (
    "python_coverage: no product Python — every tracked Python file is test code, a stub or under [tests] system."
)
LEDGER_DID_NOT_RUN_LINE = "not judged: the removal ledger did not run"
LEDGER = "wise_ci.python_coverage.ledger"
CONFIG_FILE = "wise-ci.toml"
REPORT_ROW = re.compile(r"^(?P<name>\S+)\s+\d+\s+\d+\s+\d+\s+\d+\s+(?P<cover>\d+%)\s*(?P<missing>.*?)\s*$")


class Reached(NamedTuple):
    """What coverage.py's report says of one file.

    Attributes:
        cover: The Cover column, such as `0%`.
        missing: The Missing column, such as `7` or `4->6`.
    """

    cover: str
    missing: str


class Seed(NamedTuple):
    """One unreached product file, with what the report must say of it.

    Attributes:
        rule: The requirement the seed holds.
        path: The seed's file.
        text: The seed's text.
        cover: The Cover column it must show, or None when only its missing text is held.
        missing: The Missing column it must show, or None when only its coverage is held.
        companion: A second file the same row must show at the same coverage, or None.
    """

    rule: str
    path: str
    text: str
    cover: str | None
    missing: str | None
    companion: str | None = None


class Status(NamedTuple):
    """One row of the run's own status table.

    Attributes:
        files: The files the row writes, a path mapped to its text, or to None to remove it.
        code: pytest's exit status, as the `tests` part reports it.
        tests: `failed` (the line `pytest exited <code>`), `passed` (no such line) or `not judged`.
        skips: `clean` (nothing printed), `not read` (the not-read line).
        verdict: The check's verdict.
    """

    files: Mapping[str, str | None]
    code: int
    tests: str
    skips: str
    verdict: str


def line_of(text: str, marker: str) -> int:
    """Find the 1-based number of the first line of a text that holds a marker.

    Args:
        text: The text.
        marker: The text the line holds.

    Returns:
        The line's number.
    """
    return next(number for number, line in enumerate(text.splitlines(), start=1) if marker in line)


def report_rows(section: str) -> dict[str, Reached]:
    """Read the file rows of coverage.py's report.

    Args:
        section: The `reach` section.

    Returns:
        Each file's row by its name, the total row left out.
    """
    rows = {}
    for line in section.splitlines():
        found = REPORT_ROW.match(line)
        if found and found["name"] != "TOTAL":
            rows[found["name"]] = Reached(found["cover"], found["missing"])
    return rows


def hook(source: str) -> str:
    """Append a hook to the shared project's `conftest.py`.

    Args:
        source: The hook's source.

    Returns:
        The `conftest.py` text.
    """
    return f"{python_project.CONFTEST_TEXT}\n\n{source}"


ORPHAN_TEXT = '''"""A module no test imports."""

VALUE = 1
'''
UNUSED_LINE_TEXT = '''"""A function a test calls, beside one no test calls."""


def used() -> int:
    """Return one.

    Returns:
        One.
    """
    return 1


def unused() -> int:
    """Return two.

    Returns:
        Two.
    """
    return 2  # unreached
'''
UNUSED_LINE_TEST_TEXT = '''"""Calls the function of `unused_line` that a test calls."""

import unused_line


def test_used_returns_one() -> None:
    """The called function returns one."""
    assert unused_line.used() == 1
'''
ONE_WAY_TEXT = '''"""A branch a test takes one way."""


def maybe(flag: bool) -> int:
    """Return one when flagged, else zero.

    Args:
        flag: Whether to return one.

    Returns:
        The number.
    """
    value = 0
    if flag:  # one way
        value = 1
    return value
'''
PRAGMA_COVER_TEXT = '''"""An unreached line carrying the pragma that would exclude it."""


def used() -> int:
    """Return one.

    Returns:
        One.
    """
    return 1


def unused() -> int:
    """Return two.

    Returns:
        Two.
    """
    return 2  # pragma: no cover
'''
PRAGMA_BRANCH_TEXT = '''"""A branch taken one way, carrying the pragma that would exclude it."""


def maybe(flag: bool) -> int:
    """Return one when flagged, else zero.

    Args:
        flag: Whether to return one.

    Returns:
        The number.
    """
    value = 0
    if flag:  # pragma: no branch
        value = 1
    return value
'''
LONE_STUB_TEXT = '''"""A lone stub body under an untaken branch."""


def pick(flag: bool) -> int:
    """Return one, doing nothing more when flagged.

    Args:
        flag: Whether to do nothing more.

    Returns:
        One.
    """
    if flag:
        ...
    return 1
'''
SUPPORT_TEXT = '''"""A helper named for no test word, with a branch only a failing test would run."""


def need(value: int) -> int:
    """Return a value that is not negative.

    Args:
        value: The value.

    Returns:
        The value.

    Raises:
        ValueError: The value is negative.
    """
    if value < 0:
        raise ValueError(value)  # only a failing test
    return value
'''
Y_TEXT = '''"""A module that only `checks.py` would test."""


def one() -> int:
    """Return one.

    Returns:
        One.
    """
    return 1
'''
CHECKS_TEXT = '''"""A test of `y`, in a file named for no test."""

import y


def test_one_is_one() -> None:
    """The module returns one."""
    assert y.one() == 1
'''
UNRUN_SCRIPT_TEXT = '''#!/usr/bin/env python3
"""A script no test runs."""

print("unrun")
'''
TREE_TEST_TEXT = '''"""Calls each module of the tree the one way its seed leaves reached."""

import lone_stub
import one_way
import pragma_branch
import pragma_cover
import support
import unused_line


def test_each_module_is_called_the_one_way() -> None:
    """Each called function returns one."""
    assert unused_line.used() == 1
    assert one_way.maybe(True) == 1
    assert pragma_branch.maybe(True) == 1
    assert pragma_cover.used() == 1
    assert lone_stub.pick(False) == 1
    assert support.need(1) == 1
'''
HELPER_TEXT = '''"""A test helper with a branch only a failing test would run."""


def check(value: int) -> None:
    """Fail when the value is not one.

    Args:
        value: The value.

    Raises:
        AssertionError: The value is not one.
    """
    if value != 1:
        raise AssertionError(value)
'''
HELPER_TEST_TEXT = '''"""Calls the helper with the value that passes."""

import {module}


def test_the_helper_accepts_one() -> None:
    """The helper does not raise for one."""
    {module}.check(1)
'''
CONFTEST_HELPER = '''def uncalled_helper(value: int) -> int:
    """Return the value, or zero when it is not one.

    Args:
        value: The value.

    Returns:
        The value or zero.
    """
    if value == 1:
        return value
    return 0
'''

TREE = (
    Seed("TST-15", "orphan.py", ORPHAN_TEXT, "0%", None),
    Seed("TST-15", "unused_line.py", UNUSED_LINE_TEXT, None, str(line_of(UNUSED_LINE_TEXT, "# unreached"))),
    Seed(
        "PY-7",
        "one_way.py",
        ONE_WAY_TEXT,
        None,
        f"{line_of(ONE_WAY_TEXT, '# one way')}->{line_of(ONE_WAY_TEXT, 'return value')}",
    ),
    Seed(
        "LANG-5",
        "pragma_cover.py",
        PRAGMA_COVER_TEXT,
        None,
        str(line_of(PRAGMA_COVER_TEXT, "# pragma: no cover")),
    ),
    Seed(
        "LANG-5",
        "pragma_branch.py",
        PRAGMA_BRANCH_TEXT,
        None,
        f"{line_of(PRAGMA_BRANCH_TEXT, '# pragma: no branch')}->{line_of(PRAGMA_BRANCH_TEXT, 'return value')}",
    ),
    Seed("LANG-5", "lone_stub.py", LONE_STUB_TEXT, None, str(line_of(LONE_STUB_TEXT, "        ..."))),
    Seed("LANG-17", "support.py", SUPPORT_TEXT, None, str(line_of(SUPPORT_TEXT, "# only a failing test"))),
    Seed("PY-7", "checks.py", CHECKS_TEXT, "0%", None, companion="y.py"),
    Seed("shebang", "bin/unrun", UNRUN_SCRIPT_TEXT, "0%", None),
)
# Files the tree holds that are test code by name: nothing of them is reported, whatever branch a test never runs.
TREE_TEST_CODE = {
    "tests/helpers.py": HELPER_TEXT,
    "tests/helpers_test.py": HELPER_TEST_TEXT.format(module="helpers"),
    "labgrid_mock.py": HELPER_TEXT,
    "labgrid_test.py": HELPER_TEST_TEXT.format(module="labgrid_mock"),
    "conftest.py": hook(CONFTEST_HELPER),
}
UNREPORTED = (
    pytest.param("tests/helpers.py", id="a-path-word-directory"),
    pytest.param("labgrid_mock.py", id="a-mock-by-name"),
    pytest.param("conftest.py", id="the-frameworks-file"),
)

SKIPS = {
    "skip_marker_test.py": (
        'import pytest\n\n\n@pytest.mark.skip(reason="x")\ndef test_marked() -> None:\n    """Skipped."""\n',
        "skip_marker_test::test_marked",
    ),
    "skip_param_test.py": (
        "import pytest\n\n\n"
        '@pytest.mark.parametrize("n", [1, pytest.param(2, marks=pytest.mark.skip)])\n'
        'def test_p(n: int) -> None:\n    """One case is skipped."""\n    assert n\n',
        "skip_param_test::test_p[2]",
    ),
    "skip_imperative_test.py": (
        'import pytest\n\n\ndef test_imperative() -> None:\n    """Skips itself."""\n    pytest.skip("x")\n',
        "skip_imperative_test::test_imperative",
    ),
    "skip_module_test.py": ('import pytest\n\npytest.skip("x", allow_module_level=True)\n', "skip_module_test"),
    "skip_importorskip_test.py": ('import pytest\n\npytest.importorskip("nonesuch")\n', "skip_importorskip_test"),
}
FAILING_TEST = 'def test_fails() -> None:\n    """Fails."""\n    assert 1 == 2\n'
XFAIL_TEST = (
    'import pytest\n\n\n@pytest.mark.xfail\ndef test_broken() -> None:\n    """Expected to fail, and does."""\n'
    "    assert 1 == 2\n"
)
UNREGISTERED_MARKER_TEST = (
    "import pytest\n\n\n@pytest.mark.nonesuch\n"
    'def test_marked() -> None:\n    """Carries a marker nothing registers."""\n'
)
SESSION_START_RAISES = hook('def pytest_sessionstart(session):\n    raise RuntimeError("session start")\n')
EXIT_6 = hook("def pytest_sessionstart(session):\n    import os\n\n    os._exit(6)\n")
SIGKILL = hook(
    "def pytest_sessionstart(session):\n    import os\n    import signal\n\n    os.kill(os.getpid(), signal.SIGKILL)\n"
)
NOT_XML_REPORT = hook('def pytest_unconfigure(config):\n    open(config.option.xmlpath, "w").write("not xml")\n')
REMOVES_ONE_CASE = hook(
    "def pytest_collection_modifyitems(items):\n"
    '    items[:] = [item for item in items if item.name != "test_add_returns_the_sum"]\n'
)
REMOVED_NODEID = "clean_test.py::test_add_returns_the_sum"
UNREGISTERS_LEDGER = hook(
    "import pytest\n\n\n"
    "@pytest.hookimpl(trylast=True)\n"
    "def pytest_configure(config):\n"
    "    manager = config.pluginmanager\n"
    "    for plugin in list(manager.get_plugins()):\n"
    f'        if getattr(plugin, "__name__", None) == "{LEDGER}" or type(plugin).__module__ == "{LEDGER}":\n'
    "            manager.unregister(plugin)\n"
)

STATUSES = [
    pytest.param(Status({"failing_test.py": FAILING_TEST}, 1, "failed", "clean", "failed"), id="1-a-failing-test"),
    pytest.param(Status({"broken_test.py": "import nonesuch\n"}, 2, "failed", "not read", "failed"), id="2-collection"),
    pytest.param(
        Status({"marker_test.py": UNREGISTERED_MARKER_TEST}, 2, "failed", "not read", "failed"),
        id="2-an-unregistered-marker",
    ),
    pytest.param(
        Status({"conftest.py": SESSION_START_RAISES}, 3, "failed", "not read", "failed"),
        id="3-a-session-start-hook-that-raises",
    ),
    pytest.param(
        Status({"pytest.ini": "[pytest]\nnonesuch = 1\n"}, 4, "failed", "not read", "failed"),
        id="4-an-unknown-ini-option",
    ),
    pytest.param(
        Status({"conftest.py": "import nonesuch\n"}, 4, "failed", "not read", "failed"),
        id="4-a-conftest-that-fails-to-import",
    ),
    pytest.param(
        Status(
            {python_project.UNIT_TEST: None, python_project.INTEGRATION_TEST: None}, 5, "failed", "not read", "failed"
        ),
        id="5-no-tests-collected",
    ),
    pytest.param(Status({"xfail_test.py": XFAIL_TEST}, 1, "failed", "clean", "failed"), id="1-an-xfail-broken-test"),
    pytest.param(
        Status({"conftest.py": EXIT_6}, 6, "not judged", "not read", "not judged"),
        id="6-a-session-hook-that-exits-6",
    ),
    pytest.param(
        Status({"conftest.py": SIGKILL}, -9, "not judged", "not read", "not judged"),
        id="-9-a-session-hook-that-kills-its-process",
    ),
]


def observed(run: Run) -> dict[str, list[str]]:
    """Split a run's output into each part's lines.

    Args:
        run: The run.

    Returns:
        Each part's lines by part name.
    """
    return {part: text.strip("\n").splitlines() for part, text in _testing.sections(run.output, CHECK).items()}


class TestCoverage:
    """`python_coverage` launched over the valid repository, plus the files and environment a case gives it."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid repository, its `wise-ci.toml` written from the builder's declarations.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        self.repo.commit()

    def reach_of(self, run: Run) -> dict[str, Reached]:
        """Read the report rows in a run's `reach` section.

        Args:
            run: The run.

        Returns:
            Each reported file's row by its name.
        """
        return report_rows(_testing.sections(run.output, CHECK).get("reach", ""))

    def test_valid_repository_passes_with_every_part_in_order(self) -> None:
        """Every part prints under its own header, in order, and the verdict is passed."""
        run = self.repo.launch(CHECK)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"output:\n{run.output}"

    def test_a_repositorys_coverage_settings_govern_nothing(self) -> None:
        """A repository's `fail_under` and `exclude_lines` leave its unreached line reported."""
        self.repo.write("unused_line.py", UNUSED_LINE_TEXT)
        self.repo.write("unused_line_test.py", UNUSED_LINE_TEST_TEXT)
        repository_settings = '[tool.coverage.report]\nfail_under = 50\nexclude_lines = ["return 2"]\n'
        self.repo.write(python_project.PYPROJECT, python_project.pyproject(tail=repository_settings))

        run = self.repo.launch(CHECK)

        reached = self.reach_of(run).get("unused_line.py")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}"
        assert reached is not None, f"no row for unused_line.py; output:\n{run.output}"
        assert reached.missing == str(line_of(UNUSED_LINE_TEXT, "# unreached")), f"row was {reached}"

    def test_the_test_postfix_is_the_checks_own_whatever_the_repository_says(self) -> None:
        """With `python_files = test_*.py` in the repository, `test_x.py` stays uncollected and `x.py` unreached."""
        value = (
            '"""A module whose line only test_x.py reaches."""\n\n\ndef value() -> int:\n    """Return one.\n\n'
            '    Returns:\n        One.\n    """\n    return 1  # only test_x\n'
        )
        beside = (
            '"""Imports `x` so that only its line is left unreached."""\n\nimport x\n\n\n'
            'def test_imports() -> None:\n    """The module imports."""\n    assert x.__name__ == "x"\n'
        )
        called = (
            '"""Calls `x`."""\n\nimport x\n\n\ndef test_value() -> None:\n    """The line is reached."""\n'
            "    assert x.value() == 1\n"
        )
        self.repo.write("x.py", value)
        self.repo.write("x_test.py", beside)
        self.repo.write("test_x.py", called)
        self.repo.write(
            python_project.PYPROJECT, python_project.pyproject(tail='[tool.pytest]\npython_files = ["test_*.py"]\n')
        )

        run = self.repo.launch(CHECK)

        reached = self.reach_of(run)
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}"
        assert "x.py" in reached, f"no row for x.py: {reached}"
        assert reached["x.py"].missing == str(line_of(value, "# only test_x")), f"rows were {reached}"
        assert "test_x.py" not in reached, f"test_x.py was reported: {reached}"
        assert reached.get("clean.py", Reached("", "")).cover == "100%", f"clean.py was {reached.get('clean.py')}"

    def test_testpaths_narrowed_to_leave_a_directory_out_leave_its_product_unreached(self) -> None:
        """A repository's `testpaths` that leaves the root tests out leaves what they reach unreached."""
        self.repo.write("only/only_test.py", 'def test_only() -> None:\n    """Runs alone."""\n    assert True\n')
        self.repo.write(
            python_project.PYPROJECT, python_project.pyproject(tail='[tool.pytest]\ntestpaths = ["only"]\n')
        )

        run = self.repo.launch(CHECK)

        reached = self.reach_of(run)
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}"
        assert reached.get("clean.py", Reached("", "")).cover == "0%", f"rows were {reached}"

    def test_a_stated_product_location_keeps_its_product_and_the_postfix_wins_over_it(self) -> None:
        """Under `[tests] product-code`, `fixtures/plugin.py` is measured and `fixtures/plugin_test.py` is test code."""
        plugin_test = (
            '"""Tests the plugin, with a branch it never takes."""\n\nimport plugin\n\n\n'
            'def test_plugin() -> None:\n    """The called function returns one."""\n    value = plugin.used()\n'
            "    if value != 1:\n        raise AssertionError(value)\n"
        )
        self.repo.write("fixtures/plugin.py", UNUSED_LINE_TEXT)
        self.repo.write("fixtures/plugin_test.py", plugin_test)
        locations = [fixtures.SYSTEM_TESTS, fixtures.BROWSER_TESTS]
        self.repo.write(CONFIG_FILE, render_toml({"tests": {"system": locations, "product-code": ["fixtures"]}}))

        run = self.repo.launch(CHECK)

        reached = self.reach_of(run)
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}"
        assert "fixtures/plugin.py" in reached, f"rows were {reached}"
        assert reached["fixtures/plugin.py"].missing == str(line_of(UNUSED_LINE_TEXT, "# unreached")), (
            f"rows were {reached}"
        )
        assert "fixtures/plugin_test.py" not in reached, f"the postfix did not win: {reached}"

    def test_a_repository_whose_only_python_is_its_system_tests_has_nothing_to_judge(self) -> None:
        """With every tracked Python file under `[tests] system` there is no product Python: no run, one line."""
        only = FixtureRepo(self.tmp_path / "system-only" / "repo")
        only.declare_system(fixtures.SYSTEM_TESTS)
        only.write(fixtures.SYSTEM_CONFTEST, fixtures.SYSTEM_CONFTEST_TEXT)
        only.write(fixtures.SYSTEM_TEST, fixtures.SYSTEM_TEST_TEXT)
        only.commit()

        run = only.launch(CHECK)

        found = _testing.sections(run.output, CHECK)
        assert run.verdict == "nothing to judge", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert NO_PRODUCT_LINE in run.output.splitlines(), f"output was:\n{run.output}"
        assert {"tests", "skips", "system tier", "reach"}.isdisjoint(found), f"parts printed were {list(found)!r}"


@pytest.fixture(scope="class")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """Build and commit the valid repository with every seed and the test that calls them, and launch once.

    Args:
        tmp_path_factory: The session's temporary directory factory.

    Returns:
        The one launch.
    """
    repo = FixtureRepo(tmp_path_factory.mktemp("reach-tree") / "repo")
    fixtures.build_valid(repo)
    repo.seed({seed.path: seed.text for seed in TREE})
    repo.seed({"y.py": Y_TEXT, "tree_test.py": TREE_TEST_TEXT, **TREE_TEST_CODE})
    repo.commit()
    return repo.launch(CHECK)


class TestReachTree:
    """`python_coverage` launched once over the valid repository and every unreached seed of `TREE`."""

    @pytest.mark.parametrize("seed", TREE, ids=lambda seed: f"{seed.rule}-{seed.path}")
    def test_an_unreached_seed_is_reported_in_the_reach_section(self, tree: Run, seed: Seed) -> None:
        """A seed's file is in coverage.py's report, with the coverage or the missing text its shape gives.

        Args:
            tree: The one launch.
            seed: The row.
        """
        reached = report_rows(_testing.sections(tree.output, CHECK).get("reach", ""))

        assert tree.verdict == "failed", f"verdict was {tree.verdict!r}; output:\n{tree.output}\n{tree.stderr}"
        assert seed.path in reached, f"{seed.path} is not in the report: {reached}"
        if seed.cover is not None:
            assert reached[seed.path].cover == seed.cover, f"{seed.path} was {reached[seed.path]}"
        if seed.missing is not None:
            assert reached[seed.path].missing == seed.missing, f"{seed.path} was {reached[seed.path]}"
        if seed.companion is not None:
            assert reached.get(seed.companion, Reached("", "")).cover == seed.cover, f"rows were {reached}"

    @pytest.mark.parametrize("path", UNREPORTED)
    def test_a_file_that_is_test_code_by_name_is_not_in_the_report(self, tree: Run, path: str) -> None:
        """Test code is in no population: its unreached branch is not reported, though a failing test would run it.

        Args:
            tree: The one launch.
            path: The test-code file.
        """
        reached = report_rows(_testing.sections(tree.output, CHECK).get("reach", ""))

        assert path not in reached, f"{path} was reported: {reached}"
        assert reached, f"the report holds no row at all; output:\n{tree.output}"


@pytest.fixture(scope="class")
def skips_tree(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """Build the valid repository with one file per way of skipping, and launch once.

    Args:
        tmp_path_factory: The session's temporary directory factory.

    Returns:
        The one launch.
    """
    repo = FixtureRepo(tmp_path_factory.mktemp("skips-tree") / "repo")
    fixtures.build_valid(repo)
    repo.seed({path: text for path, (text, _name) in SKIPS.items()})
    repo.commit()
    return repo.launch(CHECK)


class TestRunStatus:
    """What pytest's own exit status and report make of the `tests` and `skips` parts, apart from reach."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        self.repo.commit()

    @pytest.mark.parametrize(
        "name",
        [pytest.param(name, id=path) for path, (_text, name) in SKIPS.items()],
    )
    def test_a_skipped_case_is_named_under_skips(self, skips_tree: Run, name: str) -> None:
        """Each way of skipping prints `<case>: skipped`, the case named as the JUnit report names it.

        Args:
            skips_tree: The one launch.
            name: The case's name.
        """
        found = observed(skips_tree)

        assert skips_tree.verdict == "failed", f"verdict was {skips_tree.verdict!r}; output:\n{skips_tree.output}"
        assert not [line for line in found["tests"] if line.startswith(("pytest exited", "not judged"))], (
            f"tests was {found['tests']}"
        )
        assert f"{name}: skipped" in found["skips"], f"skips was {found['skips']}"

    @pytest.mark.parametrize("status", STATUSES)
    def test_pytests_status_decides_the_tests_part_and_whether_skips_is_read(self, status: Status) -> None:
        """Each status of the table gives its `tests` line, its `skips` outcome and its verdict.

        Args:
            status: The row.
        """
        self.repo.seed(status.files)

        run = self.repo.launch(CHECK)

        found = observed(run)
        tests = found["tests"]
        assert run.verdict == status.verdict, f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        if status.tests == "failed":
            assert f"pytest exited {status.code}" in tests, f"tests was {tests}"
        elif status.tests == "not judged":
            assert tests == [f"not judged: pytest exited {status.code}"], f"tests was {tests}"
        else:
            assert not [line for line in tests if line.startswith(("pytest exited", "not judged"))], (
                f"tests was {tests}"
            )
        if status.skips == "clean":
            assert found["skips"] == [], f"skips was {found['skips']}"
        else:
            assert RUN_NOT_REACHED_LINE in found["skips"], f"skips was {found['skips']}"

    def test_a_case_removed_by_a_hook_fails_the_tests_part_naming_it(self) -> None:
        """A `conftest.py` hook that removes a collected case leaves a ledger line naming it, and the run fails."""
        self.repo.write("conftest.py", REMOVES_ONE_CASE)

        run = self.repo.launch(CHECK)

        found = observed(run)
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert f"{REMOVED_NODEID}: collected but not run" in found["tests"], f"tests was {found['tests']}"
        assert found["skips"] == [], f"skips was {found['skips']}"

    def test_a_conftest_that_unregisters_the_ledger_is_not_judged(self) -> None:
        """With the ledger unregistered the report holds no ledger property, and `skips` is not judged."""
        self.repo.write("conftest.py", UNREGISTERS_LEDGER)

        run = self.repo.launch(CHECK)

        found = observed(run)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert LEDGER_DID_NOT_RUN_LINE in found["skips"], f"skips was {found['skips']}"
        assert not [line for line in found["tests"] if line.startswith("pytest exited")], f"tests was {found['tests']}"


class TestEnvironment:
    """Nothing in the repository's configuration or the environment narrows the run or leaks into it."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        self.repo.commit()

    def assert_passes(self, **env: str) -> None:
        """Launch the check under the environment and assert it passes.

        Args:
            **env: Variables set over the repository's environment.
        """
        run = self.repo.launch(CHECK, **env)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_addopts_in_the_repository_are_cleared(self) -> None:
        """A repository's `addopts` that deselects a test narrows nothing."""
        deselect = '[tool.pytest]\naddopts = ["--deselect", "clean_test.py::test_add_returns_the_sum"]\n'
        self.repo.write(python_project.PYPROJECT, python_project.pyproject(tail=deselect))

        self.assert_passes()

    def test_pytest_addopts_in_the_environment_is_removed(self) -> None:
        """`PYTEST_ADDOPTS` selecting nothing narrows nothing."""
        self.assert_passes(PYTEST_ADDOPTS="-k nothing")

    def test_a_coverage_file_set_outside_leaves_a_childs_line_reached(self) -> None:
        """`COVERAGE_FILE` set outside is replaced, so the line only a child reaches is still reached."""
        self.assert_passes(COVERAGE_FILE=str(self.tmp_path / "outside" / "data"))

    def test_a_github_token_in_the_environment_is_removed(self) -> None:
        """`GITHUB_TOKEN` set outside is not in the measured run, whose shared test asserts it is absent."""
        self.assert_passes(**{"GITHUB_TOKEN": "a-token"})


class TestSystemTier:
    """The system tier stays out of the measured run, and a file of it that runs anyway fails.

    Attributes:
        SYSTEM_ONLY: A product module only the system tier calls.
        SYSTEM_TEST: A system-tier test that reaches it.
        IGNORE_NOTHING: A hook that ignores no collected path.
        IMPORTS_SYSTEM: A product module importing from the system tier.
        IMPORTS_SYSTEM_TEST: The test that reaches it.
    """

    SYSTEM_ONLY = (
        '"""A product module only the system tier calls."""\n\n\ndef reached() -> int:\n'
        '    """Return one.\n\n    Returns:\n        One.\n    """\n    return 1\n'
    )
    SYSTEM_TEST = (
        '"""A system-tier test that reaches a product module."""\n\nimport system_only\n\n\n'
        'def test_the_tier_reaches_the_product(tier: str) -> None:\n    """The tier calls the module.\n\n'
        '    Args:\n        tier: The tier\'s name.\n    """\n'
        '    assert (tier, system_only.reached()) == ("system", 1)\n'
    )
    IGNORE_NOTHING = "def pytest_ignore_collect(collection_path):\n    return False\n"
    IMPORTS_SYSTEM = (
        '"""A product module that imports from the system tier."""\n\nfrom tests.system import tier_test\n\n'
        "NAME = tier_test.__name__\n"
    )
    IMPORTS_SYSTEM_TEST = (
        '"""Imports the module that imports the system tier."""\n\nimport imports_system\n\n\n'
        'def test_the_module_imports() -> None:\n    """The module is importable."""\n    assert imports_system.NAME\n'
    )

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        self.repo.commit()

    def test_a_system_test_that_would_reach_a_line_is_not_collected_and_the_run_fails_on_it(self) -> None:
        """The product line only the system tier reaches is reported unreached."""
        self.repo.write("system_only.py", self.SYSTEM_ONLY)
        self.repo.write(fixtures.SYSTEM_TEST, self.SYSTEM_TEST)

        run = self.repo.launch(CHECK)

        reached = report_rows(_testing.sections(run.output, CHECK).get("reach", ""))
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert reached.get("system_only.py", Reached("", "")).cover == "0%", f"rows were {reached}"

    def test_an_empty_system_list_measures_the_system_looking_test(self) -> None:
        """With `system = []` the same test runs measured, so the line it reaches is reached and the run passes."""
        self.repo.write("system_only.py", self.SYSTEM_ONLY)
        self.repo.write(fixtures.SYSTEM_TEST, self.SYSTEM_TEST)
        self.repo.write(CONFIG_FILE, render_toml({"tests": {"system": []}}))

        run = self.repo.launch(CHECK)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_conftest_that_forces_collection_fails_naming_each_system_file_that_ran(self) -> None:
        """A `pytest_ignore_collect` returning False collects the tier, so each of its files that ran is named."""
        self.repo.write("conftest.py", hook(self.IGNORE_NOTHING))

        run = self.repo.launch(CHECK)

        tier = observed(run)["system tier"]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        for path in (fixtures.SYSTEM_TEST, fixtures.SYSTEM_CONFTEST):
            assert f"{path}: a system-tier file ran in the measured run" in tier, f"system tier was {tier}"

    def test_a_product_module_importing_from_the_system_tier_fails_naming_the_file(self) -> None:
        """Importing a file of the tier from product code runs its lines in the measured run."""
        self.repo.write("imports_system.py", self.IMPORTS_SYSTEM)
        self.repo.write("imports_system_test.py", self.IMPORTS_SYSTEM_TEST)

        run = self.repo.launch(CHECK)

        tier = observed(run)["system tier"]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        line = f"{fixtures.SYSTEM_TEST}: a system-tier file ran in the measured run"
        assert line in tier, f"system tier was {tier}"

    def test_a_combine_that_exits_non_zero_is_not_judged_and_reach_is_not_run(self) -> None:
        """A run that leaves no coverage data makes `coverage combine` exit 1: `system tier` says so, no `reach`."""
        self.repo.write("conftest.py", hook("def pytest_unconfigure(config):\n    import os\n\n    os._exit(0)\n"))
        self.repo.remove(python_project.INTEGRATION_TEST)

        run = self.repo.launch(CHECK)

        found = observed(run)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert found["system tier"] == ["not judged: coverage combine exited 1"], f"system tier was {found}"
        assert "reach" not in found, f"parts printed were {list(found)!r}"


class TestStatusTable:
    """`coverage report`'s "not judged" side, with no repository: the tool is mocked and answers one status."""

    def test_a_coverage_report_that_exits_1_is_not_judged_naming_its_status(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Status 1 of `coverage report` makes the reach part not judged, with the status printed.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capsys: Captures what the check prints.
        """

        def answer(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            """Exit 1 for every command.

            Args:
                command: The command.
                **_kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            return subprocess.CompletedProcess(command, 1)

        monkeypatch.setattr(subprocess, "run", answer)

        verdict = check.reach(("module.py",), tmp_path / "data")

        printed = capsys.readouterr().out.splitlines()
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}, expected NOT_JUDGED"
        assert "not judged: coverage exited 1" in printed, f"standard output was {printed}"


class TestWiring(
    wiring.ConfigWiring,
    wiring.JunitWiring,
    wiring.AbsentLocation,
    wiring.CoverageKeys,
    wiring.UntouchedTree,
    wiring.NothingToJudge,
):
    """The shapes every coverage check carries, instantiated for `python_coverage`.

    Attributes:
        CHECK: The check's name.
        NOTHING_LINE: The line printed with nothing to judge; the check prints none.
        JUNIT_PART: The part that reads the JUnit report.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    NOTHING_LINE = None
    JUNIT_PART = "skips"
    build_valid = staticmethod(fixtures.build_valid)

    def unparseable_report(self) -> None:
        """Arrange a session hook that overwrites the JUnit report with text that is not XML."""
        self.repo.write("conftest.py", NOT_XML_REPORT)
