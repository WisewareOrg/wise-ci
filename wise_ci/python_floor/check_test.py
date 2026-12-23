"""Specifies `python_floor`, the org Python floor, and its output interface.

The README and ADR 0002 rev 2 state them: the exact allowlist for `[tool.ruff]`, the three absent tables, the
`requires-python` lower bound, the root pyproject.toml a repository tracking `.py` must have, no tracked side
configuration (`ruff.toml`, `.ruff.toml`, `ty.toml`, a non-root `[tool.ruff]` or `[tool.ty]`), one standard error
line per violation in a fixed order and form, the pass line, and nothing to judge when no `.py` is tracked.

Every case launches the check as the runner does, against the valid repository of `fixtures.build_valid` committed
to a real git repository, with the one overlay the case writes. Nothing defective is committed to this repository.
"""

from pathlib import Path
from typing import Any, NamedTuple

import pytest

from wise_checks._testing import python_project
from wise_checks._testing.repo import FixtureRepo, Run
from wise_checks.python_floor import fixtures

PASS_LINE = "python_floor: pyproject.toml meets the floor."
NO_PYTHON_LINE = "python_floor: no Python — no tracked .py files."
SELECT_EXPECTED = "E, F, W, I, UP, B, SIM, D, D417"
SELECT_RULES = SELECT_EXPECTED.split(", ")
SELECT_PREFIX = f"pyproject.toml: [tool.ruff.lint] select: expected {SELECT_EXPECTED} (any order), found "
MODULE_TEXT = '"""Docstring."""\n'


class Violation(NamedTuple):
    """A `pyproject.toml` turned by one knob, and the one line it must produce.

    Attributes:
        knobs: The renderer's arguments.
        line: The expected standard error line.
    """

    knobs: dict[str, Any]
    line: str


class NonRoot(NamedTuple):
    """A `pyproject.toml` below the root, and the lines each must produce.

    Attributes:
        text: The nested pyproject.toml text.
        lines: The expected standard error lines, each a prefix of the real line.
    """

    text: str
    lines: list[str]


def lines(text: str) -> list[str]:
    """Split text into its non-blank lines.

    Args:
        text: The text.

    Returns:
        The lines with content.
    """
    return [line for line in text.splitlines() if line.strip()]


CONFORMANT = {
    "src is any value": {"src": '"."'},
    "src is any list": {"src": '["a", "b"]'},
    "requires-python above the floor": {"requires": ">=3.13"},
    "requires-python with an upper bound": {"requires": ">=3.12,<4"},
    "select in another order": {"select": list(reversed(SELECT_RULES))},
    "select with a duplicate": {"select": [*SELECT_RULES, "E"]},
    "other tool tables are not the floor's concern": {
        "tail": '[tool.pytest.ini_options]\naddopts = ["-q"]\n\n[tool.uv]\npackage = false\n'
    },
}


VIOLATIONS = {
    "line-length differs": Violation(
        {"line_length": 100}, "pyproject.toml: [tool.ruff] line-length: expected 120, found 100"
    ),
    "extra ruff key target-version": Violation(
        {"ruff_extra": 'target-version = "py312"\n'},
        "pyproject.toml: [tool.ruff] target-version: not allowed by the floor",
    ),
    "extra ruff key exclude": Violation(
        {"ruff_extra": 'exclude = ["x"]\n'}, "pyproject.toml: [tool.ruff] exclude: not allowed by the floor"
    ),
    "extra ruff lint key ignore": Violation(
        {"lint_extra": 'ignore = ["E501"]\n'}, "pyproject.toml: [tool.ruff.lint] ignore: not allowed by the floor"
    ),
    "extra ruff pydocstyle key": Violation(
        {"pydocstyle_extra": 'ignore-decorators = ["x"]\n'},
        "pyproject.toml: [tool.ruff.lint.pydocstyle] ignore-decorators: not allowed by the floor",
    ),
    "ruff format table": Violation(
        {"tail": '[tool.ruff.format]\nquote-style = "single"\n'},
        "pyproject.toml: [tool.ruff.format] quote-style: not allowed by the floor",
    ),
    "pydocstyle convention differs": Violation(
        {"convention": "numpy"},
        'pyproject.toml: [tool.ruff.lint.pydocstyle] convention: expected "google", found "numpy"',
    ),
    "tool.ty present": Violation({"tail": "[tool.ty]\n"}, "pyproject.toml: [tool.ty] must be absent"),
    "tool.interrogate present, however many keys": Violation(
        {"tail": "[tool.interrogate]\nfail-under = 100\nverbose = 2\n"},
        "pyproject.toml: [tool.interrogate] must be absent",
    ),
    "tool.pydoclint present": Violation(
        {"tail": '[tool.pydoclint]\nstyle = "google"\n'}, "pyproject.toml: [tool.pydoclint] must be absent"
    ),
    "requires-python below 3.12": Violation(
        {"requires": ">=3.11"},
        'pyproject.toml: [project] requires-python: lower bound must be >= 3.12, found ">=3.11"',
    ),
    "requires-python far below 3.12": Violation(
        {"requires": ">=3.9"},
        'pyproject.toml: [project] requires-python: lower bound must be >= 3.12, found ">=3.9"',
    ),
    "requires-python absent": Violation(
        {"requires": None}, "pyproject.toml: [project] requires-python: missing, lower bound must be >= 3.12"
    ),
}


STRAY_FILES = {
    "ruff.toml": 'lint.ignore = ["ALL"]\n',
    ".ruff.toml": "line-length = 88\n",
    "ty.toml": '[rules]\ninvalid-explicit-return = "ignore"\n',
    "sub/ruff.toml": 'format.exclude = ["*"]\n',
    "sub/ty.toml": "[rules]\n",
}


NON_ROOT = {
    "ruff": NonRoot("[tool.ruff]\nline-length = 88\n", ["sub/pyproject.toml: [tool.ruff] not allowed by the floor"]),
    "ty": NonRoot("[tool.ty.rules]\n", ["sub/pyproject.toml: [tool.ty] not allowed by the floor"]),
    "both": NonRoot(
        "[tool.ruff]\n[tool.ty]\n",
        [
            "sub/pyproject.toml: [tool.ruff] not allowed by the floor",
            "sub/pyproject.toml: [tool.ty] not allowed by the floor",
        ],
    ),
    "unparseable": NonRoot("[project\n", ["sub/pyproject.toml: not valid TOML: "]),
}


class TestPythonFloor:
    """`python_floor` launched over the valid repository, plus the overlay a case writes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        self.repo.commit()

    def write_pyproject(self, **knobs: Any) -> None:
        """Write the root `pyproject.toml` with the given knobs turned.

        Args:
            **knobs: The renderer's arguments.
        """
        self.repo.write(python_project.PYPROJECT, python_project.pyproject(**knobs))

    def assert_fails_with(self, run: Run, expected: list[str]) -> None:
        """Assert a run failed with exactly these standard error lines and no standard output.

        Args:
            run: The launched check.
            expected: The standard error lines, in order.
        """
        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert lines(run.output) == [], f"standard output was {run.output!r}, expected none"
        assert lines(run.stderr) == expected, f"standard error was {lines(run.stderr)!r}, expected {expected!r}"

    def assert_nothing_to_judge(self, run: Run) -> None:
        """Assert a run had nothing to judge, printing only the no-Python line.

        Args:
            run: The launched check.
        """
        assert run.verdict == "nothing to judge", f"verdict was {run.verdict!r}, expected 'nothing to judge'"
        assert lines(run.output) == [NO_PYTHON_LINE], f"standard output was {run.output!r}"
        assert lines(run.stderr) == [], f"standard error was {run.stderr!r}, expected none"

    def assert_passes(self, run: Run) -> None:
        """Assert a run passed, printing only the pass line.

        Args:
            run: The launched check.
        """
        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'; stderr:\n{run.stderr}"
        assert lines(run.output) == [PASS_LINE], f"standard output was {run.output!r}"
        assert lines(run.stderr) == [], f"standard error was {run.stderr!r}, expected none"

    def test_valid_repository_passes_with_the_pass_line(self) -> None:
        """The valid repository passes with the pass line and nothing on standard error."""
        run = self.repo.launch("python_floor")

        self.assert_passes(run)

    @pytest.mark.parametrize("knobs", CONFORMANT.values(), ids=CONFORMANT.keys())
    def test_conformant_pyproject_passes_with_the_pass_line(self, knobs: dict[str, Any]) -> None:
        """A conformant pyproject.toml passes with the pass line and nothing on standard error.

        Args:
            knobs: The renderer's arguments.
        """
        self.write_pyproject(**knobs)

        run = self.repo.launch("python_floor")

        self.assert_passes(run)

    @pytest.mark.parametrize("violation", VIOLATIONS.values(), ids=VIOLATIONS.keys())
    def test_each_violation_is_exactly_one_stderr_line(self, violation: Violation) -> None:
        """Each single violation is exactly one standard error line and the verdict failed.

        Args:
            violation: The knobs to turn and the line they must produce.
        """
        self.write_pyproject(**violation.knobs)

        run = self.repo.launch("python_floor")

        self.assert_fails_with(run, [violation.line])

    @pytest.mark.parametrize(
        "select", [SELECT_RULES[:-1], [*SELECT_RULES, "C90"]], ids=["lacks D417", "has an extra rule"]
    )
    def test_select_that_differs_as_a_set_fails(self, select: list[str]) -> None:
        """A `select` that differs from the required set, however ordered, is one violation line.

        Args:
            select: The `select` list written to the pyproject.toml.
        """
        self.write_pyproject(select=select)

        run = self.repo.launch("python_floor")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert lines(run.output) == [], f"standard output was {run.output!r}, expected none"
        found = lines(run.stderr)
        assert len(found) == 1, f"standard error held {len(found)} lines, expected one: {found!r}"
        assert found[0].startswith(SELECT_PREFIX), f"the line {found[0]!r} does not start {SELECT_PREFIX!r}"

    def test_absent_ruff_table_is_one_missing_line_per_required_leaf(self) -> None:
        """An absent `[tool.ruff]` reports each required leaf as missing."""
        self.write_pyproject(ruff=False)

        run = self.repo.launch("python_floor")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert lines(run.output) == [], f"standard output was {run.output!r}, expected none"
        found = lines(run.stderr)
        assert len(found) == 3, f"standard error held {len(found)} lines, expected three: {found!r}"
        assert found[0] == "pyproject.toml: [tool.ruff] line-length: missing, expected 120", f"first line: {found[0]!r}"
        select_missing = "pyproject.toml: [tool.ruff.lint] select: missing, expected "
        assert found[1].startswith(select_missing), f"second line {found[1]!r} does not start {select_missing!r}"
        convention_missing = "pyproject.toml: [tool.ruff.lint.pydocstyle] convention: missing, expected "
        assert found[2].startswith(convention_missing), f"third line {found[2]!r} does not start {convention_missing!r}"

    def test_several_violations_are_one_line_each_in_the_fixed_order(self) -> None:
        """Several violations print one line each, in the fixed order."""
        self.write_pyproject(
            line_length=100, convention="numpy", requires=">=3.11", tail="[tool.ty]\n\n[tool.interrogate]\n"
        )

        run = self.repo.launch("python_floor")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert lines(run.output) == [], f"standard output was {run.output!r}, expected none"
        found = lines(run.stderr)
        assert found[:3] == [
            'pyproject.toml: [project] requires-python: lower bound must be >= 3.12, found ">=3.11"',
            "pyproject.toml: [tool.ruff] line-length: expected 120, found 100",
            'pyproject.toml: [tool.ruff.lint.pydocstyle] convention: expected "google", found "numpy"',
        ], f"the first three lines were {found[:3]!r}"
        assert sorted(found[3:]) == [
            "pyproject.toml: [tool.interrogate] must be absent",
            "pyproject.toml: [tool.ty] must be absent",
        ], f"the remaining lines were {found[3:]!r}"

    def test_unparseable_pyproject_is_one_line(self) -> None:
        """An unparseable pyproject.toml is one line."""
        self.repo.write(python_project.PYPROJECT, "[project\nname = \n")

        run = self.repo.launch("python_floor")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert lines(run.output) == [], f"standard output was {run.output!r}, expected none"
        found = lines(run.stderr)
        assert len(found) == 1, f"standard error held {len(found)} lines, expected one: {found!r}"
        assert found[0].startswith("pyproject.toml: not valid TOML: "), f"the line was {found[0]!r}"

    def test_tracked_python_without_a_root_pyproject_fails(self) -> None:
        """Tracked Python without a root pyproject.toml fails."""
        self.repo.remove(python_project.PYPROJECT)

        run = self.repo.launch("python_floor")

        self.assert_fails_with(run, ["pyproject.toml: missing at the repository root, but 1 tracked .py file(s)"])

    def test_a_pyproject_below_the_root_is_not_the_root_pyproject(self) -> None:
        """A pyproject.toml below the root does not stand in for the root one."""
        self.repo.remove(python_project.PYPROJECT)
        self.repo.remove(python_project.MODULE)
        self.repo.write("pkg/module.py", MODULE_TEXT)
        self.repo.write("pkg/other.py", MODULE_TEXT)
        self.repo.write("pkg/pyproject.toml", python_project.pyproject(ruff=False))

        run = self.repo.launch("python_floor")

        self.assert_fails_with(run, ["pyproject.toml: missing at the repository root, but 2 tracked .py file(s)"])

    def test_no_tracked_python_has_nothing_to_judge(self) -> None:
        """A repository with no tracked Python has nothing to judge, with no root pyproject.toml either."""
        self.repo.remove(python_project.PYPROJECT)
        self.repo.remove(python_project.MODULE)

        run = self.repo.launch("python_floor")

        self.assert_nothing_to_judge(run)

    def test_untracked_python_is_not_python(self) -> None:
        """An untracked `.py` file is not Python."""
        self.repo.remove(python_project.PYPROJECT)
        self.repo.remove(python_project.MODULE)
        self.repo.write("loose.py", MODULE_TEXT, tracked=False)
        status = self.repo.run("git", "status", "--porcelain")
        assert "?? loose.py" in status, f"git does not report loose.py untracked: {status!r}"

        run = self.repo.launch("python_floor")

        self.assert_nothing_to_judge(run)

    def test_without_tracked_python_the_pyproject_is_not_read(self) -> None:
        """Without tracked Python the pyproject.toml is not read."""
        self.repo.remove(python_project.MODULE)
        self.write_pyproject(line_length=100, tail="[tool.ty]\n")

        run = self.repo.launch("python_floor")

        self.assert_nothing_to_judge(run)

    def test_the_readme_states_the_floor_values(self) -> None:
        """The README carries every value the module enforces, so a constant cannot change unseen."""
        from wise_checks.python_floor import check

        readme = (Path(check.__file__).parent / "README.md").read_text()

        for value in (
            f"line-length = {check.LINE_LENGTH}",
            ", ".join(check.SELECT),
            f'"{check.CONVENTION}"',
            ".".join(map(str, check.MIN_PYTHON)),
        ):
            assert value in readme, f"the README does not state {value!r}"

    @pytest.mark.parametrize("path", STRAY_FILES, ids=STRAY_FILES.keys())
    def test_a_tracked_side_configuration_file_is_one_violation(self, path: str) -> None:
        """A tracked ruff or ty configuration file, at any depth, fails the floor on its own line.

        Args:
            path: The configuration file's tracked path.
        """
        self.repo.write(path, STRAY_FILES[path])

        run = self.repo.launch("python_floor")

        self.assert_fails_with(run, [f"{path}: not allowed by the floor"])

    def test_side_configuration_cannot_bypass_an_otherwise_passing_floor(self) -> None:
        """A conformant root pyproject.toml plus a ruff.toml ignoring every rule and a ty.toml ignoring a rule fails."""
        self.repo.write("ruff.toml", STRAY_FILES["ruff.toml"])
        self.repo.write("ty.toml", STRAY_FILES["ty.toml"])

        run = self.repo.launch("python_floor")

        self.assert_fails_with(run, ["ruff.toml: not allowed by the floor", "ty.toml: not allowed by the floor"])

    @pytest.mark.parametrize("nested", NON_ROOT.values(), ids=NON_ROOT.keys())
    def test_a_non_root_pyproject_may_not_configure_ruff_or_ty(self, nested: NonRoot) -> None:
        """A pyproject.toml below the root fails on `[tool.ruff]` or `[tool.ty]` and on invalid TOML.

        Args:
            nested: The nested pyproject.toml text and the line prefixes it must produce.
        """
        self.repo.write("sub/pyproject.toml", nested.text)

        run = self.repo.launch("python_floor")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert lines(run.output) == [], f"standard output was {run.output!r}, expected none"
        found = lines(run.stderr)
        assert len(found) == len(nested.lines), f"standard error held {found!r}, expected {len(nested.lines)} lines"
        for line, prefix in zip(found, nested.lines, strict=True):
            assert line.startswith(prefix), f"the line {line!r} does not start {prefix!r}"

    def test_a_non_root_pyproject_configuring_another_tool_passes(self) -> None:
        """Other tools' tables in a pyproject.toml below the root are not the floor's concern."""
        self.repo.write("sub/pyproject.toml", "[tool.pytest.ini_options]\naddopts = []\n")

        run = self.repo.launch("python_floor")

        self.assert_passes(run)
