"""Specifies the commands a tracked Python file spawns: the `subprocess`, `os` and `asyncio` spawning calls it holds."""

from pathlib import Path

import pytest

from wise_ci._testing.repo import FixtureRepo
from wise_ci.python_audit import spawns

SCRIPT = "tools/setup.py"
Read = list[tuple[str, int, str, tuple[str | None, ...]]]


class TestSpawns:
    """`spawns.commands` over a fixture repository tracking one Python file."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Create the fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    def read(self, text: str) -> Read:
        """Seed the one Python file and read every command it spawns.

        Args:
            text: The file's text.

        Returns:
            Each command's path, line, kind and words, in the order `commands` gives them.
        """
        self.repo.seed({SCRIPT: text})
        return [(c.path, c.line, c.kind, c.words) for c in spawns.commands(self.repo.root)]

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                'import subprocess\n\nsubprocess.run(["pip", "install", "."])\n',
                [(SCRIPT, 3, "script", ("pip", "install", "."))],
                id="a-run-of-a-list",
            ),
            pytest.param(
                'import subprocess\nimport sys\n\nsubprocess.check_call([sys.executable, "-m", "pip", "install", "./pkg"])\n',
                [(SCRIPT, 4, "script", ("python", "-m", "pip", "install", "./pkg"))],
                id="a-leading-sys-executable-is-python",
            ),
            pytest.param(
                'import subprocess\n\nsubprocess.run("pip install .", shell=True)\n',
                [(SCRIPT, 3, "script", ("pip", "install", "."))],
                id="a-string-constant-is-parsed",
            ),
            pytest.param(
                'import os\n\nos.system("cd x && pip install .")\n',
                [(SCRIPT, 3, "script", ("cd", "x")), (SCRIPT, 3, "script", ("pip", "install", "."))],
                id="an-os-system-string-yields-each-of-its-commands",
            ),
            pytest.param(
                'from subprocess import run\n\nrun(["pip", "install", "."])\n',
                [(SCRIPT, 3, "script", ("pip", "install", "."))],
                id="a-name-bound-by-from-subprocess-import",
            ),
            pytest.param(
                'import subprocess as sp\n\nsp.run(["pip", "install", "."])\n',
                [(SCRIPT, 3, "script", ("pip", "install", "."))],
                id="a-module-imported-under-an-alias",
            ),
            pytest.param(
                'from os import system\n\nsystem("pip install .")\n',
                [(SCRIPT, 3, "script", ("pip", "install", "."))],
                id="os-system-bound-by-from-os-import",
            ),
            pytest.param(
                'import subprocess\n\nsubprocess.run(("pip", "install", "."))\n',
                [(SCRIPT, 3, "script", ("pip", "install", "."))],
                id="a-tuple-of-words",
            ),
            pytest.param(
                'import subprocess\n\nsubprocess.run(args=["pip", "install", "."])\n',
                [(SCRIPT, 3, "script", ("pip", "install", "."))],
                id="the-args-keyword",
            ),
            pytest.param(
                'import os\n\nos.posix_spawn("/usr/bin/pip", ["pip", "install", "."], os.environ)\n',
                [(SCRIPT, 3, "script", ("pip", "install", "."))],
                id="a-posix-spawn-argument-list",
            ),
            pytest.param(
                'import os\n\nos.posix_spawnp("pip", ("pip", "install", "."), {})\n',
                [(SCRIPT, 3, "script", ("pip", "install", "."))],
                id="a-posix-spawnp-argument-tuple",
            ),
            pytest.param(
                "import asyncio\n\n\nasync def go():\n"
                '    await asyncio.create_subprocess_shell("cd x && pip install .")\n',
                [(SCRIPT, 5, "script", ("cd", "x")), (SCRIPT, 5, "script", ("pip", "install", "."))],
                id="an-asyncio-shell-string-yields-each-of-its-commands",
            ),
            pytest.param(
                "import asyncio\nimport sys\n\n\nasync def go():\n"
                '    await asyncio.create_subprocess_exec(sys.executable, "-m", "pip", "install", ".")\n',
                [(SCRIPT, 6, "script", ("python", "-m", "pip", "install", "."))],
                id="an-asyncio-exec-with-the-words-as-arguments",
            ),
            pytest.param(
                'import subprocess\n\nsubprocess.run(["uv", "lock", "--check"])\n',
                [(SCRIPT, 3, "script", ("uv", "lock", "--check"))],
                id="a-uv-lock-check",
            ),
        ],
    )
    def test_a_literal_call_is_a_command_of_kind_script_on_its_line(self, text: str, expected: Read) -> None:
        """A spawning call whose command is a list or tuple of string constants or one string constant is read whole.

        Args:
            text: The file's text.
            expected: The commands, each by path, line, kind and words.
        """
        found = self.read(text)

        assert found == expected, f"commands was {found}"

    def test_a_list_element_that_is_not_a_constant_is_a_none_word(self) -> None:
        """A name inside the list is a word that is not a literal, so `None`."""
        found = self.read('import subprocess\n\npkg = "x"\nsubprocess.run(["pip", "install", pkg])\n')

        assert found == [(SCRIPT, 4, "script", ("pip", "install", None))], f"commands was {found}"

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param("import subprocess\n\ncmd = []\nsubprocess.run(cmd)\n", id="a-first-argument-that-is-a-name"),
            pytest.param('print("pip install .")\n', id="a-call-that-is-not-a-spawn"),
            pytest.param(
                'from invoke import run\n\nrun(["pip", "install", "."])\n', id="a-name-bound-by-another-modules-import"
            ),
        ],
    )
    def test_a_call_whose_command_cannot_be_read_gives_no_command(self, text: str) -> None:
        """A first argument that is not a literal, and a call that spawns nothing, give no command.

        Args:
            text: The file's text.
        """
        found = self.read(text)

        assert found == [], f"commands was {found}"

    def test_a_file_that_does_not_parse_gives_no_command_and_the_next_file_is_still_read(self) -> None:
        """A tracked Python file with a syntax error is skipped; the commands of the file after it are read."""
        self.repo.seed(
            {"tools/a.py": "def (:\n", "tools/b.py": 'import subprocess\n\nsubprocess.run(["uv", "lock"])\n'}
        )

        found = [(c.path, c.line, c.kind, c.words) for c in spawns.commands(self.repo.root)]

        assert found == [("tools/b.py", 3, "script", ("uv", "lock"))], f"commands was {found}"
