"""Specifies the one reader of tracked commands, over real `just` and shfmt: where each command is, what its words are."""

from pathlib import Path
from typing import cast

import pytest

from wise_ci import _commands
from wise_ci._testing.repo import FixtureRepo, Untracked

WORKFLOW = ".github/workflows/a.yml"


def workflow(steps: str, *, job: str = "", top: str = "") -> str:
    """Build a workflow file whose one job's steps are the given text.

    Args:
        steps: The step lines, each already indented six spaces under `steps:`.
        job: Lines placed in the job under `runs-on`, indented four spaces.
        top: Lines placed before `jobs:`, at the top level.

    Returns:
        The workflow's text; with no `job` or `top`, its first step is on line 5.
    """
    return f"on: push\n{top}jobs:\n  a:\n{job}    steps:\n{steps}"


class Reading:
    """A fixture repository the cases seed with tracked files and read through `_commands`.

    Attributes:
        repo: The fixture repository, committed empty before the case seeds it.
    """

    repo: FixtureRepo

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Create the fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    def read(self, files: dict[str, str | bytes | Untracked]) -> list[tuple[str, int, str, tuple[str | None, ...]]]:
        """Seed the files and read every command of the repository.

        Args:
            files: The files to seed, by path.

        Returns:
            Each command's path, line, kind and words, in the order `commands` gives them.
        """
        self.repo.seed(dict(files))
        return [(c.path, c.line, c.kind, c.words) for c in _commands.commands(self.repo.root)]


class TestCommands(Reading):
    """`commands` over each place a command is written: its path, line, kind and words."""

    @pytest.mark.parametrize(
        ("justfile", "expected"),
        [
            pytest.param("build:\n    uv lock\n", [("justfile", 2, "recipe", ("uv", "lock"))], id="a-recipe-line"),
            pytest.param(
                'build := "x"\nbuild:\n    uv lock\n',
                [("justfile", 3, "recipe", ("uv", "lock"))],
                id="a-variable-of-the-recipes-name-above-it-is-not-its-header",
            ),
            pytest.param("@build:\n    uv lock\n", [("justfile", 2, "recipe", ("uv", "lock"))], id="a-quiet-header"),
            pytest.param(
                "build:\n    echo a\n\n    uv lock\n",
                [("justfile", 2, "recipe", ("echo", "a")), ("justfile", 4, "recipe", ("uv", "lock"))],
                id="a-blank-body-line-is-counted",
            ),
        ],
    )
    def test_a_recipe_line_is_a_command_on_its_own_file_line(
        self, justfile: str, expected: list[tuple[str, int, str, tuple[str | None, ...]]]
    ) -> None:
        """Each line of a tracked justfile's recipe is a command of kind `recipe`, at its line in the file.

        Args:
            justfile: The justfile's text.
            expected: Each command's path, line, kind and words.
        """
        found = self.read({"justfile": justfile})

        assert found == expected, f"commands was {found}"

    @pytest.mark.parametrize("prefix", ["@", "-", "@-", "-@"])
    def test_a_just_line_prefix_is_not_part_of_the_first_word(self, prefix: str) -> None:
        """`@uv lock`, `-uv lock`, `@-uv lock` and `-@uv lock` each give one command, `uv lock`.

        Args:
            prefix: The prefix just's dump keeps on the recipe line.
        """
        found = self.read({"justfile": f"build:\n    {prefix}uv lock\n"})

        assert found == [("justfile", 2, "recipe", ("uv", "lock"))], f"commands was {found}"

    @pytest.mark.parametrize(
        ("run", "expected"),
        [
            pytest.param("run: uv lock", [(WORKFLOW, 5, "step", ("uv", "lock"))], id="a-plain-scalar-the-key-line"),
            pytest.param(
                "run: |\n          echo a\n          uv lock",
                [(WORKFLOW, 6, "step", ("echo", "a")), (WORKFLOW, 7, "step", ("uv", "lock"))],
                id="a-block-scalar-the-line-after-the-indicator",
            ),
        ],
    )
    def test_a_workflow_steps_run_text_is_commands_on_their_own_file_lines(
        self, run: str, expected: list[tuple[str, int, str, tuple[str | None, ...]]]
    ) -> None:
        """Each command of a step's `run:` is of kind `step`, at its line in the workflow file.

        Args:
            run: The step's `run:` as written, after `- `.
            expected: Each command's path, line, kind and words.
        """
        found = self.read({WORKFLOW: workflow(f"      - {run}\n")})

        assert found == expected, f"commands was {found}"

    @pytest.mark.parametrize(
        ("dockerfile", "line", "words"),
        [
            pytest.param("FROM node:24\nRUN npm install\n", 2, ("npm", "install"), id="a-run"),
            pytest.param(
                "FROM node:24\n\n# note \\\nRUN npm install\n", 4, ("npm", "install"), id="after-a-blank-and-a-comment"
            ),
            pytest.param(
                "FROM node:24\nRUN --mount=type=cache,target=/x npm install\n",
                2,
                ("npm", "install"),
                id="a-flag-before-the-command",
            ),
        ],
    )
    def test_a_shell_form_run_is_a_command_of_kind_run(
        self, dockerfile: str, line: int, words: tuple[str, ...]
    ) -> None:
        """A Dockerfile's `RUN` is one command, on the `RUN` line, its flags not among the words.

        Args:
            dockerfile: The Dockerfile's text.
            line: The `RUN` line.
            words: The command's words.
        """
        found = self.read({"Dockerfile": dockerfile})

        assert found == [("Dockerfile", line, "run", words)], f"commands was {found}"

    def test_a_composite_actions_run_step_is_a_command_of_kind_step_on_its_line(self) -> None:
        """A tracked `action.yml` whose `runs.steps` holds `run: uv lock` gives one `step` command at that line."""
        text = "runs:\n  using: composite\n  steps:\n    - run: uv lock\n      shell: bash\n"

        found = self.read({"action.yml": text})

        assert found == [("action.yml", 4, "step", ("uv", "lock"))], f"commands was {found}"

    def test_a_run_continued_with_a_backslash_puts_the_next_command_on_the_next_physical_line(self) -> None:
        """With a backslash continuation after `a and`, `a` is on the `RUN` line and `b` on the line after."""
        found = self.read({"Dockerfile": "FROM node:24\nRUN a && \\\n    b\n"})

        assert found == [("Dockerfile", 2, "run", ("a",)), ("Dockerfile", 3, "run", ("b",))], f"commands was {found}"

    def test_a_script_of_another_shell_gives_no_command(self) -> None:
        """A tracked extensionless `zsh` script is no shell file of the reader's, so `pip install x` is not read."""
        found = self.read({"tool": "#!/usr/bin/env zsh\npip install x\n"})

        assert found == [], f"commands was {found}"

    def test_a_shebang_recipe_gives_no_command(self) -> None:
        """A recipe whose body starts `#!/usr/bin/env bash` is a script of its own, so its lines are not read."""
        found = self.read({"justfile": "build:\n    #!/usr/bin/env bash\n    pip install x\n"})

        assert found == [], f"commands was {found}"

    def test_an_exec_form_run_gives_no_command(self) -> None:
        """`RUN ["npm", "install"]` is no shell text."""
        found = self.read({"Dockerfile": 'FROM node:24\nRUN ["npm", "install"]\n'})

        assert found == [], f"commands was {found}"

    def test_a_tracked_shell_file_is_commands_of_kind_script(self) -> None:
        """Each command of a tracked `.sh` file is of kind `script`, at its line in the file."""
        found = self.read({"build.sh": "#!/usr/bin/env bash\nuv lock\n"})

        assert found == [("build.sh", 2, "script", ("uv", "lock"))], f"commands was {found}"

    @pytest.mark.parametrize(
        "unread",
        [
            pytest.param('#!/bin/sh\n[[ -n "$1" ]]\n', id="a-sh-script-holding-a-bashism"),
            pytest.param(b"#!/bin/sh\n\xff\xfe\n", id="a-script-that-does-not-decode"),
        ],
    )
    def test_a_tracked_script_that_cannot_be_read_gives_no_command_and_raises_nothing(
        self, unread: str | bytes
    ) -> None:
        """Beside a parseable `#!/bin/sh` script holding `pip install x`, only that script's command is given.

        Args:
            unread: The text or bytes of a tracked script the reader cannot read.
        """
        found = self.read({"a-unread": unread, "b-plain": "#!/bin/sh\npip install x\n"})

        assert found == [("b-plain", 2, "script", ("pip", "install", "x"))], f"commands was {found}"

    def test_a_tracked_bats_file_gives_the_command_of_its_test_body_at_its_line(self) -> None:
        """An `@test` body is not bash, so shfmt reads the file under its own name; its command is of kind `script`."""
        found = self.read({"tests/run.bats": '@test "installs" {\n  pip install x\n}\n'})

        assert found == [("tests/run.bats", 2, "script", ("pip", "install", "x"))], f"commands was {found}"

    def test_commands_joined_by_and_give_one_each(self) -> None:
        """`uv lock && uv sync` is two commands."""
        found = self.read({"justfile": "build:\n    uv lock && uv sync\n"})

        assert found == [("justfile", 2, "recipe", ("uv", "lock")), ("justfile", 2, "recipe", ("uv", "sync"))], (
            f"commands was {found}"
        )

    def test_a_word_that_is_not_a_literal_is_none(self) -> None:
        """`$NPM install` is a command whose first word is `None`."""
        found = self.read({"justfile": "build:\n    $NPM install\n"})

        assert found == [("justfile", 2, "recipe", (None, "install"))], f"commands was {found}"

    def test_an_untracked_justfile_gives_no_command(self) -> None:
        """A justfile no commit tracks is not read."""
        found = self.read({"justfile": Untracked("build:\n    uv lock\n")})

        assert found == [], f"commands was {found}"

    @pytest.mark.parametrize(
        ("justfile", "placeholder"),
        [pytest.param('build x="1":\n    echo {{x}}\n    uv lock\n', "WISECI_JUST", id="a-just-interpolation")],
    )
    def test_a_just_interpolation_reads_as_a_literal_word_and_keeps_every_later_line(
        self, justfile: str, placeholder: str
    ) -> None:
        """`{{x}}` in a recipe is the literal word `WISECI_JUST`, and the next command keeps its line.

        Args:
            justfile: The justfile's text.
            placeholder: The word the interpolation reads as.
        """
        found = self.read({"justfile": justfile})

        assert found == [("justfile", 2, "recipe", ("echo", placeholder)), ("justfile", 3, "recipe", ("uv", "lock"))], (
            f"commands was {found}"
        )

    def test_an_actions_expression_reads_as_a_literal_word_and_keeps_every_later_line(self) -> None:
        """`${{ x }}` in a step is the literal word `WISECI_EXPR`, and the next command keeps its line."""
        steps = "      - run: |\n          echo ${{ github.sha }}\n          uv lock\n"

        found = self.read({WORKFLOW: workflow(steps)})

        assert found == [(WORKFLOW, 6, "step", ("echo", "WISECI_EXPR")), (WORKFLOW, 7, "step", ("uv", "lock"))], (
            f"commands was {found}"
        )


class TestEffectiveShell(Reading):
    """A step's `run:` is read only when its effective shell's first word's basename is `bash` or `sh`."""

    @pytest.mark.parametrize(
        ("steps", "job", "top"),
        [
            pytest.param("      - run: uv lock\n        shell: pwsh\n", "", "", id="the-steps-shell-is-pwsh"),
            pytest.param(
                "      - run: uv lock\n", "    defaults:\n      run:\n        shell: pwsh\n", "", id="job-default"
            ),
            pytest.param("      - run: uv lock\n", "", "defaults:\n  run:\n    shell: python\n", id="workflow-default"),
        ],
    )
    def test_a_step_under_another_shell_gives_no_command(self, steps: str, job: str, top: str) -> None:
        """A step whose effective shell is not `bash` or `sh` is outside every command rule.

        Args:
            steps: The step lines.
            job: Lines placed in the job.
            top: Lines placed at the workflow's top level.
        """
        found = self.read({WORKFLOW: workflow(steps, job=job, top=top)})

        assert found == [], f"commands was {found}"

    @pytest.mark.parametrize(
        "steps",
        [
            pytest.param("      - run: uv lock\n", id="no-shell-anywhere"),
            pytest.param("      - run: uv lock\n        shell: bash -e {0}\n", id="bash-with-flags"),
        ],
    )
    def test_a_step_under_bash_gives_its_commands(self, steps: str) -> None:
        """No `shell:` anywhere, or `bash -e {0}`, reads the step as bash.

        Args:
            steps: The step lines.
        """
        found = self.read({WORKFLOW: workflow(steps)})

        assert found == [(WORKFLOW, 5, "step", ("uv", "lock"))], f"commands was {found}"


class TestAssignments(Reading):
    """`assigns` of a command, and the clauses that are commands of their own."""

    @pytest.mark.parametrize(
        ("line", "words", "assigns"),
        [
            pytest.param("UV_PYTHON=3.12 uv run x", ("uv", "run", "x"), (("UV_PYTHON", "3.12"),), id="a-prefix"),
            pytest.param("UV_PYTHON=3.12", (), (("UV_PYTHON", "3.12"),), id="a-bare-assignment"),
            pytest.param("export X=1", ("export",), (("X", "1"),), id="export"),
            pytest.param("declare X=1", ("declare",), (("X", "1"),), id="declare"),
            pytest.param("UV_PYTHON=$V uv run x", ("uv", "run", "x"), (("UV_PYTHON", None),), id="a-non-literal-value"),
            pytest.param("X=(a b)", (), (("X", None),), id="an-array-value"),
        ],
    )
    def test_an_assignment_is_read_with_its_value_or_none(
        self, line: str, words: tuple[str, ...], assigns: tuple[tuple[str, str | None], ...]
    ) -> None:
        """A prefix assignment, a bare one and an `export` or `declare` clause give one command with its assignments.

        Args:
            line: The recipe line.
            words: The command's words.
            assigns: The command's assignments, a value that is not a literal `None`.
        """
        self.repo.seed({"justfile": f"build:\n    {line}\n"})

        found = [(c.words, c.assigns) for c in _commands.commands(self.repo.root)]

        assert found == [(words, assigns)], f"commands was {found}"


class TestUnparsed(Reading):
    """A body that cannot be read is named, never skipped."""

    @pytest.mark.parametrize(
        ("path", "text", "line"),
        [
            pytest.param("justfile", "build:\n    echo a\n    fi\n", 2, id="a-recipe"),
            pytest.param(WORKFLOW, workflow("      - run: |\n          echo a\n          fi\n"), 6, id="a-steps-run"),
            pytest.param("Dockerfile", "FROM node:24\nRUN echo a; fi\n", 2, id="a-dockerfile-run"),
            pytest.param("justfile", "build:\n    echo a\nbuild:\n    echo b\n", 1, id="a-justfile-just-refuses"),
            pytest.param(WORKFLOW, "jobs: [\n", 1, id="a-workflow-that-does-not-load"),
        ],
    )
    def test_a_body_shfmt_cannot_parse_raises_naming_its_path_and_first_text_line(
        self, path: str, text: str, line: int
    ) -> None:
        """A body of each kind holding a stray `fi` raises `Unparsed(<path>, <the body's first text line>)`.

        Args:
            path: The tracked file.
            text: Its text.
            line: The first text line of the body.
        """
        self.repo.seed({path: text})

        with pytest.raises(_commands.Unparsed) as raised:
            _commands.commands(self.repo.root)

        assert (raised.value.path, raised.value.line) == (path, line), f"Unparsed was {raised.value!r}"

    def test_a_dockerfile_that_does_not_decode_raises_unparsed_at_its_first_line(self) -> None:
        """Bytes that are not UTF-8 in a tracked `Dockerfile` give exactly `Unparsed("Dockerfile", 1)`."""
        self.repo.seed({"Dockerfile": b"FROM node:24\nRUN echo \xff\n"})

        with pytest.raises(_commands.Unparsed) as raised:
            _commands.commands(self.repo.root)

        assert (raised.value.path, raised.value.line) == ("Dockerfile", 1), f"Unparsed was {raised.value!r}"

    def test_an_actions_expression_spanning_two_lines_raises_unparsed_at_the_steps_first_text_line(self) -> None:
        """`${{ x` then `}}` on the next line cannot be replaced by a placeholder: `Unparsed(workflow, 6)`."""
        steps = "      - run: |\n          echo ${{ x\n            }}\n"
        self.repo.seed({WORKFLOW: workflow(steps)})

        with pytest.raises(_commands.Unparsed) as raised:
            _commands.commands(self.repo.root)

        assert (raised.value.path, raised.value.line) == (WORKFLOW, 6), f"Unparsed was {raised.value!r}"

    def test_a_justfile_that_imports_the_recipes_file_raises_unparsed_at_its_first_line(self) -> None:
        """The recipe is in `other.just`, so it has no header in the justfile: `Unparsed("justfile", 1)`."""
        self.repo.seed({"justfile": 'import "other.just"\n', "other.just": "build:\n    uv lock\n"})

        with pytest.raises(_commands.Unparsed) as raised:
            _commands.commands(self.repo.root)

        assert (raised.value.path, raised.value.line) == ("justfile", 1), f"Unparsed was {raised.value!r}"


class TestUnparsedPrinting:
    """`str(Unparsed)` is the one printed form every consumer prints."""

    @pytest.mark.parametrize(
        ("path", "line", "expected"),
        [pytest.param("justfile", 3, "not judged: justfile:3: does not parse", id="a-recipe-body")],
    )
    def test_an_unparsed_body_prints_as_a_not_judged_line_naming_its_file_and_line(
        self, path: str, line: int, expected: str
    ) -> None:
        """The text names the file and the line, whole.

        Args:
            path: The tracked file.
            line: The line the body starts on.
            expected: The printed form.
        """
        printed = str(_commands.Unparsed(path, line))

        assert printed == expected, f"printed {printed!r}, expected {expected!r}"


class TestBodies(Reading):
    """`bodies` over a recipe, a step and a shebang recipe."""

    def test_a_recipe_body_and_a_steps_run_text_each_come_with_their_tree(self) -> None:
        """Each body has its path, first text line, kind, no shebang, and shfmt's document of its text."""
        self.repo.seed(
            {
                "justfile": "build:\n    uv lock\n",
                WORKFLOW: workflow("      - run: |\n          uv sync\n          uv lock\n"),
            }
        )

        found = sorted(_commands.bodies(self.repo.root), key=lambda body: body.path)

        assert [(b.path, b.line, b.kind, b.shebang) for b in found] == [
            (WORKFLOW, 6, "step", False),
            ("justfile", 2, "recipe", False),
        ], f"bodies were {found}"
        statements = {b.path: len(cast("list[object]", b.tree["Stmts"])) for b in found}
        assert [b.tree["Type"] for b in found] == ["File", "File"], f"trees were {[b.tree for b in found]}"
        assert statements == {WORKFLOW: 2, "justfile": 1}, f"statements were {statements}"

    def test_a_recipe_with_no_body_gives_no_body(self) -> None:
        """A recipe whose header has nothing under it is no body; the next recipe's is the only one."""
        self.repo.seed({"justfile": "empty:\nbuild:\n    uv lock\n"})

        found = _commands.bodies(self.repo.root)

        assert [(b.path, b.line, b.kind, b.shebang) for b in found] == [("justfile", 3, "recipe", False)], (
            f"bodies were {found}"
        )

    def test_a_shebang_recipe_is_marked_and_has_an_empty_tree(self) -> None:
        """A recipe whose first line starts `#!` has `shebang` true and tree `{}`."""
        self.repo.seed({"justfile": "build:\n    #!/usr/bin/env bash\n    uv lock\n"})

        found = _commands.bodies(self.repo.root)

        assert [(b.path, b.line, b.kind, b.shebang, dict(b.tree)) for b in found] == [
            ("justfile", 2, "recipe", True, {})
        ], f"bodies were {found}"


class TestJustfiles(Reading):
    """`justfiles` reads each tracked justfile's `set shell`."""

    @pytest.mark.parametrize(
        ("text", "shell"),
        [
            pytest.param('set shell := ["bash", "-c"]\nbuild:\n    uv lock\n', ("bash", "-c"), id="set-shell"),
            pytest.param("build:\n    uv lock\n", None, id="none"),
        ],
    )
    def test_a_justfiles_set_shell_is_its_command_and_arguments_or_none(
        self, text: str, shell: tuple[str, ...] | None
    ) -> None:
        """`set shell := ["bash", "-c"]` gives `("bash", "-c")`; no setting gives `None`.

        Args:
            text: The justfile's text.
            shell: The expected shell.
        """
        self.repo.seed({"justfile": text})

        found = [(j.path, j.shell) for j in _commands.justfiles(self.repo.root)]

        assert found == [("justfile", shell)], f"justfiles were {found}"
