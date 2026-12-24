"""Specifies what a command does to a Python project's lock: changing it, installing development packages, installing it.

The rows build `Command`s directly, so `_commands`' reading of each place a command is written is not in the arrange.
"""

from typing import Literal

import pytest

from wise_ci._commands import Command
from wise_ci.python_audit.commands import Project, changes_lock, installs_dev, installs_project

PROJECTS = (Project("pkg", "wise-ci"), Project(".", "proj"))
Kind = Literal["recipe", "step", "run", "script"]


def command(*words: str | None, kind: Kind = "recipe", path: str = "justfile") -> Command:
    """Build a command at line 1 with no prefix assignment.

    Args:
        *words: Its words, a word that is not a literal `None`.
        kind: Where it is written.
        path: The file it is written in.

    Returns:
        The command.
    """
    return Command(path, 1, kind, words, ())


class TestChangesLock:
    """PY-6: a command that changes the lock is one that locks without `--check`, adds, removes or upgrades."""

    @pytest.mark.parametrize(
        "words",
        [
            pytest.param(("uv", "lock"), id="uv-lock"),
            pytest.param(("uv", "add", "x"), id="uv-add"),
            pytest.param(("uv", "remove", "x"), id="uv-remove"),
            pytest.param(("uv", "sync", "--upgrade"), id="uv-sync-upgrade"),
            pytest.param(("uv", "lock", "-U"), id="uv-lock-short-upgrade"),
            pytest.param(("uv", "sync", "--upgrade-package", "x"), id="uv-sync-upgrade-package"),
            pytest.param(("uv", "sync", "-P", "x"), id="uv-sync-short-upgrade-package"),
            pytest.param(("uv", "sync", "--upgrade-package=x"), id="uv-sync-upgrade-package-with-an-equals-sign"),
        ],
    )
    def test_a_command_that_changes_the_lock_is_one(self, words: tuple[str, ...]) -> None:
        """Each command that rewrites the lock is read as changing it.

        Args:
            words: The command's words.
        """
        assert changes_lock(command(*words)), f"{words} was not read as changing the lock"

    @pytest.mark.parametrize(
        "words",
        [
            pytest.param(("uv", "lock", "--check"), id="uv-lock-check"),
            pytest.param(("uv", "sync", "--locked"), id="uv-sync-locked"),
            pytest.param(("echo", "uv lock --upgrade"), id="an-argument-of-echo"),
            pytest.param((None, "lock"), id="a-first-word-that-is-not-a-literal"),
        ],
    )
    def test_a_command_that_leaves_the_lock_alone_is_not_one(self, words: tuple[str | None, ...]) -> None:
        """A check, a locked sync, a quoted command and a first word that cannot be read leave the lock alone.

        Args:
            words: The command's words.
        """
        assert not changes_lock(command(*words)), f"{words} was read as changing the lock"


class TestInstallsDev:
    """PY-10: the container installs the development group only through a `run` command that does not omit it."""

    @pytest.mark.parametrize(
        ("kind", "words", "expected"),
        [
            pytest.param("run", ("uv", "sync", "--locked"), True, id="a-run-line-syncing-with-the-dev-group"),
            pytest.param("run", ("uv", "sync", "--locked", "--no-dev"), False, id="a-run-line-omitting-it"),
            pytest.param("recipe", ("uv", "sync", "--locked"), False, id="a-recipe-is-not-the-container"),
        ],
    )
    def test_only_a_run_line_syncing_without_no_dev_installs_the_dev_group(
        self, kind: Kind, words: tuple[str, ...], expected: bool
    ) -> None:
        """A `RUN` line holding `uv sync` and no `--no-dev` installs the development group, any other kind does not.

        Args:
            kind: Where the command is written.
            words: The command's words.
            expected: Whether it installs the development group.
        """
        found = installs_dev(command(*words, kind=kind))

        assert found is expected, f"installs_dev of {kind} {words} was {found}, expected {expected}"


class TestInstallsProject:
    """A command that installs a tracked uv project by `pip` or `uv pip` bypasses its lock."""

    @pytest.mark.parametrize(
        "words",
        [
            pytest.param(("pip", "install", "./pkg"), id="pip"),
            pytest.param(("pip3", "install", "./pkg"), id="pip3"),
            pytest.param(("python", "-m", "pip", "install", "./pkg"), id="python-m-pip"),
            pytest.param(("python3", "-m", "pip", "install", "./pkg"), id="python3-m-pip"),
            pytest.param(("uv", "pip", "install", "-e", "./pkg"), id="an-editable-install"),
            pytest.param(("pip", "install", "--editable", "./pkg"), id="the-long-editable-flag"),
            pytest.param(("pip", "install", "--editable=./pkg"), id="the-long-editable-flag-with-an-equals-sign"),
            pytest.param(("pip", "install", "--no-deps", "./pkg"), id="a-flag-with-no-value-before-the-target"),
            pytest.param(
                ("pip", "install", "--requirement=requirements.txt", "./pkg"), id="an-equals-option-before-the-target"
            ),
            pytest.param(("uv", "pip", "install", "./pkg[notebook]"), id="a-path-with-extras"),
            pytest.param(("uv", "pip", "install", "Wise_CI"), id="the-name-normalised-as-pep-503-does"),
            pytest.param(("uv", "pip", "install", "wise-ci @ git+file://x"), id="a-requirement-at-a-url"),
            pytest.param(("uv", "pip", "install", None), id="a-target-that-is-not-a-literal"),
        ],
    )
    def test_a_recipe_installing_the_project_is_one(self, words: tuple[str | None, ...]) -> None:
        """Each form of the install, in a recipe, names the project by its path, its name or an unreadable word.

        Args:
            words: The command's words.
        """
        assert installs_project(command(*words), PROJECTS), f"{words} was not read as installing the project"

    @pytest.mark.parametrize(
        "words",
        [
            pytest.param(("uv", "pip", "install", "ruff"), id="another-package"),
            pytest.param(("echo", "pip install ./pkg"), id="an-argument-of-echo"),
            pytest.param(("pip", "install", "-r", "requirements.txt"), id="an-options-value-is-no-target"),
            pytest.param(
                ("pip", "install", "--requirement", "requirements.txt"), id="a-long-options-value-is-no-target"
            ),
            pytest.param(("pip", "install", "../other"), id="a-path-resolving-to-no-tracked-project"),
        ],
    )
    def test_a_recipe_installing_something_else_is_not_one(self, words: tuple[str, ...]) -> None:
        """Another package, a quoted command, an option's value and a path to no tracked project are not installs.

        Args:
            words: The command's words.
        """
        assert not installs_project(command(*words), PROJECTS), f"{words} was read as installing the project"

    @pytest.mark.parametrize(
        "words",
        [
            pytest.param(("pip", "install", "."), id="the-root-from-the-root"),
            pytest.param(("uv", "pip", "install", "-e", "."), id="an-editable-root"),
            pytest.param(("python3", "-m", "pip", "install", "./pkg"), id="a-nested-project-from-the-root"),
            pytest.param(("pip", "install", "proj"), id="a-name"),
        ],
    )
    def test_a_shell_script_installing_the_project_is_one(self, words: tuple[str, ...]) -> None:
        """A tracked script's install is read from the repository root, as a recipe's is.

        Args:
            words: The command's words.
        """
        found = installs_project(command(*words, kind="script", path="scripts/setup.sh"), PROJECTS)

        assert found, f"{words} in a script was not read as installing the project"

    def test_a_script_is_read_from_its_own_directory_too(self) -> None:
        """`..` in `pkg/scripts/setup.sh` is `pkg` from the script's directory, though nothing from the root."""
        found = installs_project(command("pip", "install", "..", kind="script", path="pkg/scripts/setup.sh"), PROJECTS)

        assert found, "`pip install ..` in pkg/scripts/setup.sh was not read as installing pkg"

    @pytest.mark.parametrize(
        "words",
        [
            pytest.param(("pip", "install", "ruff"), id="another-package"),
            pytest.param(("echo", "pip install ."), id="an-argument-of-echo"),
            pytest.param(("uv", "sync", "--locked"), id="a-locked-sync"),
        ],
    )
    def test_a_script_that_installs_nothing_of_the_project_is_not_one(self, words: tuple[str, ...]) -> None:
        """Another package, a quoted command and a locked sync in a script are not installs of the project.

        Args:
            words: The command's words.
        """
        found = installs_project(command(*words, kind="script", path="scripts/setup.sh"), PROJECTS)

        assert not found, f"{words} in a script was read as installing the project"
