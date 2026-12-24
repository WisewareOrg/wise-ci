"""Specifies `run_files`: the tracked `.sh` files a tracked command runs, which SH-5 then holds to the `set` line.

A command runs a file when its first word's basename is `bash` or `sh` and it holds no `-c`, the file being its first
later word that starts with no `-` and does not follow `-o` or `-O`; or when its first word starts with `./`. The word
names a tracked path when it equals it, or when the path `posixpath.normpath` gives, joined to the directory of the
file holding the command, equals it.
"""

import pytest

from wise_ci._commands import Command
from wise_ci.shell import library

LIBRARY = "lib.sh"
TRACKED = (LIBRARY, "pipefail", "sub/run.sh")


def command(*words: str | None, path: str = "justfile") -> Command:
    """Build a command of a recipe, written in the file `path`.

    Args:
        *words: The command's words; None is a word that is not a literal.
        path: The file holding the command.

    Returns:
        The command.
    """
    return Command(path, 1, "recipe", words, ())


class TestRunFiles:
    """`run_files` over constructed commands and a tracked set."""

    @pytest.mark.parametrize(
        "run",
        [
            pytest.param(command("bash", LIBRARY), id="bash-file"),
            pytest.param(command("sh", "./lib.sh"), id="sh-dot-slash-file"),
            pytest.param(command("./lib.sh"), id="dot-slash-file"),
            pytest.param(
                command("bash", "../lib.sh", path="sub/run.sh"), id="a-parent-path-from-a-file-in-a-directory"
            ),
        ],
    )
    def test_a_command_running_a_tracked_file_names_it(self, run: Command) -> None:
        """The file a `bash`, `sh` or `./` command runs is in the result, its path resolved from the command's file.

        Args:
            run: The command.
        """
        found = library.run_files([run], TRACKED)

        assert found == frozenset({LIBRARY}), f"run_files was {set(found)}"

    @pytest.mark.parametrize(
        "run",
        [
            pytest.param(command("bash", "-c", "x", LIBRARY), id="a-command-string"),
            pytest.param(command("bash", "-o", "pipefail"), id="the-word-after-o-is-no-file"),
            pytest.param(command("bash", None), id="a-word-holding-a-variable"),
            pytest.param(command("source", LIBRARY), id="source"),
        ],
    )
    def test_a_command_that_runs_no_tracked_file_names_none(self, run: Command) -> None:
        """A `-c` command, an option's value, a variable word and `source` run no tracked file.

        Args:
            run: The command.
        """
        found = library.run_files([run], TRACKED)

        assert found == frozenset(), f"run_files was {set(found)}"
