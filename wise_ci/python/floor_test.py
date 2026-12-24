"""Specifies `python`'s floor judgement (PY-1 to PY-5, LANG-6): a repository's `[tool.ruff]` equals the shipped table.

The table comparison is a unit over two parsed tables; the file rules run over a committed fixture repository holding
the shared Python project and the files a case seeds.
"""

import copy
import tomllib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

from wise_ci._testing import python_project
from wise_ci._testing.repo import FixtureRepo
from wise_ci.python import floor

SHIPPED = tomllib.loads(python_project.floor_text())["tool"]["ruff"]
REMOVED = object()


def edited(*changes: tuple[tuple[str, ...], object]) -> dict[str, Any]:
    """Copy the shipped table and apply each change, a value at a key path or REMOVED to delete the key.

    Args:
        *changes: A key path and what it becomes.

    Returns:
        The edited table.
    """
    table = copy.deepcopy(SHIPPED)
    for path, value in changes:
        parent = table
        for key in path[:-1]:
            parent = parent.setdefault(key, {})
        if value is REMOVED:
            del parent[path[-1]]
        else:
            parent[path[-1]] = value
    return table


class TestDifferences:
    """`floor.differences` over the shipped table and a repository's `[tool.ruff]`."""

    @pytest.mark.parametrize(
        ("repository", "expected"),
        [
            pytest.param(edited(), (), id="row-1-equal"),
            pytest.param(edited((("line-length",), 100)), ("line-length",), id="row-2-line-length"),
            pytest.param(
                edited((("lint", "select"), [rule for rule in SHIPPED["lint"]["select"] if rule != "D"])),
                ("lint.select",),
                id="row-3-select-lacking-a-family",
            ),
            pytest.param(
                edited((("lint", "select"), list(reversed(SHIPPED["lint"]["select"])))), (), id="row-4-select-reordered"
            ),
            pytest.param(
                edited((("lint", "ignore"), list(reversed(SHIPPED["lint"]["ignore"])))), (), id="row-5-ignore-reordered"
            ),
            pytest.param(edited((("lint", "ignore"), REMOVED)), ("lint.ignore",), id="row-7-ignore-missing"),
            pytest.param(edited((("src",), ["anywhere"])), (), id="row-8-any-src"),
            pytest.param(edited((("extend",), "base.toml")), ("extend",), id="row-9-an-added-extend"),
            pytest.param(
                edited((("lint", "per-file-ignores"), {"a.py": ["F401"]})),
                ("lint.per-file-ignores",),
                id="row-10-an-added-nested-table",
            ),
            pytest.param(edited((("target-version",), "py312")), ("target-version",), id="row-11-an-added-scalar"),
            pytest.param(edited((("select",), ["E"])), ("select",), id="row-12-a-top-level-select"),
        ],
    )
    def test_the_keys_that_differ_from_the_floor_are_named(
        self, repository: Mapping[str, Any], expected: tuple[str, ...]
    ) -> None:
        """A repository table differing from the shipped one names each differing key; an equal or reordered set none.

        Args:
            repository: The repository's `[tool.ruff]` table.
            expected: The dotted keys named, relative to `[tool.ruff]`.
        """
        found = floor.differences(SHIPPED, repository)

        assert found == expected, f"differences were {found}, expected {expected}"

    @pytest.mark.parametrize(
        ("repository", "expected"),
        [
            pytest.param(["a", "b"], (), id="the-same-order"),
            pytest.param(["b", "a"], ("lint.isort.section-order",), id="reordered"),
        ],
    )
    def test_a_list_other_than_select_and_ignore_is_compared_in_order(
        self, repository: list[str], expected: tuple[str, ...]
    ) -> None:
        """A list whose order matters differs when reordered, over a shipped table that holds one.

        Args:
            repository: The repository's `section-order`.
            expected: The dotted keys named.
        """
        shipped = {"lint": {"isort": {"section-order": ["a", "b"]}}}

        found = floor.differences(shipped, {"lint": {"isort": {"section-order": repository}}})

        assert found == expected, f"differences were {found}, expected {expected}"


class TestProblems:
    """`floor.problems` over a committed fixture repository holding the shared Python project and a case's files."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the committed fixture repository holding the shared Python project.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        python_project.build(self.repo)
        self.repo.commit()

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param({}, (), id="row-13-the-shared-project-unchanged"),
            pytest.param({"ruff.toml": ""}, ("ruff.toml: not allowed by the floor",), id="row-14-a-tracked-ruff-toml"),
            pytest.param(
                {".ruff.toml": ""}, (".ruff.toml: not allowed by the floor",), id="row-15-a-tracked-dot-ruff-toml"
            ),
            pytest.param(
                {"pkg/pyproject.toml": "[tool.ruff]\nline-length = 100\n"},
                ("pkg/pyproject.toml: [tool.ruff] not allowed by the floor",),
                id="row-16-tool-ruff-in-a-nested-pyproject",
            ),
            pytest.param(
                {"pkg/pyproject.toml": "[tool.other]\nkey = 1\n"},
                (),
                id="row-16a-a-nested-pyproject-with-no-tool-ruff",
            ),
            pytest.param(
                {"pyproject.toml": python_project.pyproject(requires=">=3.11")},
                ('pyproject.toml: [project] requires-python: lower bound must be >= 3.12, found ">=3.11"',),
                id="row-17-requires-python-below-3-12",
            ),
            pytest.param(
                {"pyproject.toml": python_project.pyproject(requires=None)},
                ("pyproject.toml: [project] requires-python: missing, lower bound must be >= 3.12",),
                id="row-18-no-requires-python",
            ),
            pytest.param(
                {"pyproject.toml": python_project.pyproject(tail="[tool.interrogate]\nfail-under = 0\n")},
                (),
                id="row-19-a-tool-interrogate-table",
            ),
        ],
    )
    def test_the_files_beside_the_table_are_judged(self, files: dict[str, str], expected: tuple[str, ...]) -> None:
        """A stray ruff configuration and a `requires-python` below 3.12 fail naming the file; others pass.

        Args:
            files: The files seeded over the shared project.
            expected: The problem lines.
        """
        self.repo.seed(files)

        found = floor.problems(self.repo.root)

        assert found == expected, f"problems were {found}, expected {expected}"

    def test_a_missing_root_pyproject_is_the_only_problem(self) -> None:
        """With no root `pyproject.toml` the one line says so and nothing else is judged."""
        self.repo.seed({"pyproject.toml": None, "ruff.toml": ""})

        found = floor.problems(self.repo.root)

        assert found == ("pyproject.toml: missing at the repository root",), f"problems were {found}"

    @pytest.mark.parametrize("path", ["pyproject.toml", "pkg/pyproject.toml"])
    def test_a_pyproject_that_is_not_toml_is_a_problem_naming_it(self, path: str) -> None:
        """A root or nested `pyproject.toml` that does not parse gives one `not valid TOML` line naming it.

        Args:
            path: The file that is not TOML.
        """
        self.repo.seed({path: "[project\n"})

        found = floor.problems(self.repo.root)

        assert len(found) == 1, f"problems were {found}, expected one line"
        assert found[0].startswith(f"{path}: not valid TOML: "), f"the line was {found[0]!r}"

    @pytest.mark.parametrize(
        ("tail", "keys"),
        [
            pytest.param("", ["line-length"], id="one-key"),
            pytest.param(
                '[tool.ruff.lint.isort]\nknown-first-party = ["x"]\n', ["line-length", "lint.isort"], id="two-keys"
            ),
        ],
    )
    def test_each_differing_key_is_a_line_and_the_paste_line_follows_once(self, tail: str, keys: list[str]) -> None:
        """A table differing in one or two keys gives each key's line, in key order, then the paste line.

        Args:
            tail: Text appended to the repository's `pyproject.toml`.
            keys: The keys that differ.
        """
        shipped = SHIPPED["line-length"]
        text = python_project.pyproject(tail=tail)
        edited = text.replace(f"line-length = {shipped}", "line-length = 100")
        assert edited != text, f"the shipped text holds no 'line-length = {shipped}'"
        self.repo.seed({"pyproject.toml": edited})

        found = floor.problems(self.repo.root)

        expected = (
            *(f"pyproject.toml: [tool.ruff] {key}: differs from the floor" for key in keys),
            "pyproject.toml: [tool.ruff] must equal wise-ci's python/ruff-floor.toml; paste that file's table",
        )
        assert found == expected, f"problems were {found}, expected {expected}"
