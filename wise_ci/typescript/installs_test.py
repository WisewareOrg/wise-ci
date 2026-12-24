"""Specifies which commands install a Node project's packages by something other than `npm ci` (TS-7)."""

import pytest

from wise_ci._commands import Command
from wise_ci.typescript import installs


def command(*words: str | None) -> Command:
    """Build a recipe command at line 1 with no prefix assignment.

    Args:
        *words: Its words, a word that is not a literal `None`.

    Returns:
        The command.
    """
    return Command("justfile", 1, "recipe", words, ())


class TestFails:
    """`fails` over constructed commands."""

    @pytest.mark.parametrize(
        "words",
        [
            pytest.param(("npm", "install"), id="npm-install"),
            pytest.param(("npm", "i"), id="npm-i"),
            pytest.param(("npm", "add"), id="npm-add"),
            pytest.param(("yarn",), id="yarn"),
            pytest.param(("yarn", "install"), id="yarn-install"),
            pytest.param(("yarn", "add"), id="yarn-add"),
            pytest.param(("pnpm", "install"), id="pnpm-install"),
            pytest.param(("pnpm", "i"), id="pnpm-i"),
            pytest.param(("pnpm", "add"), id="pnpm-add"),
            pytest.param(("bun", "install"), id="bun-install"),
            pytest.param(("bun", "add"), id="bun-add"),
        ],
    )
    def test_each_install_form_fails(self, words: tuple[str, ...]) -> None:
        """Each form of an install by npm, yarn, pnpm or bun fails.

        Args:
            words: The command's words.
        """
        assert installs.fails(command(*words)), f"{words} did not fail"

    def test_a_global_install_fails_too(self) -> None:
        """No rule carves out `npm install -g`."""
        assert installs.fails(command("npm", "install", "-g", "left-pad")), "`npm install -g` did not fail"

    @pytest.mark.parametrize(
        "words",
        [
            pytest.param(("npm", "ci"), id="npm-ci"),
            pytest.param(("npm", "test"), id="npm-test"),
            pytest.param(("echo", "npm install"), id="an-argument-of-echo"),
            pytest.param((None, "install"), id="a-first-word-that-is-not-a-literal"),
        ],
    )
    def test_a_command_that_installs_nothing_passes(self, words: tuple[str | None, ...]) -> None:
        """`npm ci`, `npm test`, a quoted command and a first word that cannot be read pass.

        Args:
            words: The command's words.
        """
        assert not installs.fails(command(*words)), f"{words} failed"
