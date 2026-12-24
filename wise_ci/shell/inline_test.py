"""Specifies `failures`: SH-7's read of the shell in one recipe or step body, from the body's shfmt tree.

A body passes only when every top-level statement is a plain command: a command whose words are literals or quoted
literals and carry no assignment, or two plain commands joined by `&&`. Anything else fails, naming the repository's
line and the form that failed. `WISECI_JUST` and `WISECI_EXPR` stand for a just interpolation and an Actions
expression, and are literals.
"""

from collections.abc import Callable, Mapping

import pytest

from wise_ci._commands import Body
from wise_ci.shell import inline

Tree = Callable[[str, str], Mapping[str, object]]
BODY_LINE = 7
HOLDER = "justfile"


def body(tree: Tree, text: str) -> Body:
    """Build a recipe's body from its text, as `_commands.bodies` does.

    Args:
        tree: The pinned shfmt's reading of a text.
        text: The recipe's lines, after just's interpolations and Actions expressions are replaced.

    Returns:
        The body, its first line at `BODY_LINE` of the file.
    """
    return Body(HOLDER, BODY_LINE, "recipe", False, tree(text, "bash"))


def second_line(form: str) -> tuple[tuple[int, str], ...]:
    """Give the one failure of a statement written on the body's second line.

    Args:
        form: The form that failed.

    Returns:
        The failure, at the repository's line of the body's second line.
    """
    return ((BODY_LINE + 1, form),)


class TestFailures:
    """`failures` over a body whose first line is a plain command and whose second is the statement under test."""

    @pytest.mark.parametrize(
        "statement",
        [
            pytest.param("echo $x", id="a-variable"),
            pytest.param("echo ${x:-y}", id="a-parameter-expansion"),
            pytest.param("echo $(date)", id="a-command-substitution"),
            pytest.param("echo $((1 + 2))", id="an-arithmetic-substitution"),
            pytest.param("diff <(a) <(b)", id="a-process-substitution"),
            pytest.param("X=1 make", id="a-prefix-assignment"),
            pytest.param("export X=1", id="a-declaration-clause"),
            pytest.param("let x=1", id="a-let-clause"),
            pytest.param("echo hi > $f", id="a-redirection-to-a-variable"),
        ],
    )
    def test_a_word_that_is_not_a_literal_is_a_variable(self, tree: Tree, statement: str) -> None:
        """A variable, an expansion, a substitution, an assignment or a redirection to a variable fails as `a variable`.

        Args:
            tree: The pinned shfmt's reading of a text.
            statement: The statement on the body's second line.
        """
        found = inline.failures(body(tree, f"true\n{statement}\n"))

        assert found == second_line("a variable"), f"failures was {found} for {statement!r}"

    @pytest.mark.parametrize(
        ("heredoc", "expected"),
        [
            pytest.param(
                "cat <<EOF\n$x\nEOF\n", second_line("a variable"), id="an-unquoted-heredoc-holding-a-variable"
            ),
            pytest.param("cat <<EOF\nplain text\nEOF\n", (), id="an-unquoted-literal-heredoc"),
            pytest.param("cat <<'EOF'\n$x\nEOF\n", (), id="a-quoted-heredoc-holding-a-variable"),
        ],
    )
    def test_a_heredoc_body_is_a_variable_only_where_it_expands(
        self, tree: Tree, heredoc: str, expected: tuple[tuple[int, str], ...]
    ) -> None:
        """A heredoc body is the command's input and expands at run time as an argument does, unless its tag is quoted.

        Args:
            tree: The pinned shfmt's reading of a text.
            heredoc: The statement on the body's second line, with its body and tag.
            expected: What `failures` gives.
        """
        found = inline.failures(body(tree, f"true\n{heredoc}"))

        assert found == expected, f"failures was {found} for {heredoc!r}"

    @pytest.mark.parametrize(
        "statement",
        [pytest.param("a | b", id="a-pipe"), pytest.param("a |& b", id="a-pipe-of-both-streams")],
    )
    def test_a_pipe_fails(self, tree: Tree, statement: str) -> None:
        """`|` and `|&` fail as `a pipe`.

        Args:
            tree: The pinned shfmt's reading of a text.
            statement: The statement on the body's second line.
        """
        found = inline.failures(body(tree, f"true\n{statement}\n"))

        assert found == second_line("a pipe"), f"failures was {found} for {statement!r}"

    @pytest.mark.parametrize(
        "statement",
        [
            pytest.param("a || b", id="or"),
            pytest.param("! a", id="a-negated-statement"),
            pytest.param("a &", id="a-background-statement"),
        ],
    )
    def test_an_operator_other_than_and_fails(self, tree: Tree, statement: str) -> None:
        """`||`, a negated statement and a background statement fail as `an operator other than &&`.

        Args:
            tree: The pinned shfmt's reading of a text.
            statement: The statement on the body's second line.
        """
        found = inline.failures(body(tree, f"true\n{statement}\n"))

        assert found == second_line("an operator other than &&"), f"failures was {found} for {statement!r}"

    @pytest.mark.parametrize(
        "statement",
        [
            pytest.param("if a; then b; fi", id="if"),
            pytest.param("case a in b) c ;; esac", id="case"),
            pytest.param("[[ a ]]", id="a-test-clause"),
            pytest.param("(( a ))", id="an-arithmetic-command"),
        ],
    )
    def test_a_condition_fails(self, tree: Tree, statement: str) -> None:
        """`if`, `case`, `[[ ]]` and `(( ))` fail as `a condition`.

        Args:
            tree: The pinned shfmt's reading of a text.
            statement: The statement on the body's second line.
        """
        found = inline.failures(body(tree, f"true\n{statement}\n"))

        assert found == second_line("a condition"), f"failures was {found} for {statement!r}"

    @pytest.mark.parametrize(
        "statement",
        [pytest.param("for i in a; do b; done", id="for"), pytest.param("while a; do b; done", id="while")],
    )
    def test_a_loop_fails(self, tree: Tree, statement: str) -> None:
        """`for` and `while` fail as `a loop`.

        Args:
            tree: The pinned shfmt's reading of a text.
            statement: The statement on the body's second line.
        """
        found = inline.failures(body(tree, f"true\n{statement}\n"))

        assert found == second_line("a loop"), f"failures was {found} for {statement!r}"

    def test_a_shebang_recipe_fails_at_its_shebang_line(self) -> None:
        """A recipe whose first line starts `#!` is a script, so it fails as `a shebang recipe` at that line."""
        recipe = Body(HOLDER, BODY_LINE, "recipe", True, {})

        found = inline.failures(recipe)

        assert found == ((BODY_LINE, "a shebang recipe"),), f"failures was {found}"

    def test_a_second_command_on_a_line_fails(self, tree: Tree) -> None:
        """A statement starting on the line the one before it ends on fails as `a second command`.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        found = inline.failures(body(tree, "true\na; b\n"))

        assert found == second_line("a second command"), f"failures was {found}"

    @pytest.mark.parametrize(
        "statement",
        [
            pytest.param("(a)", id="a-subshell"),
            pytest.param("{ a; }", id="a-block"),
            pytest.param("f() { a; }", id="a-function"),
        ],
    )
    def test_any_other_node_is_not_a_plain_command(self, tree: Tree, statement: str) -> None:
        """A subshell, a block and a function fail as `not a plain command`.

        Args:
            tree: The pinned shfmt's reading of a text.
            statement: The statement on the body's second line.
        """
        found = inline.failures(body(tree, f"true\n{statement}\n"))

        assert found == second_line("not a plain command"), f"failures was {found} for {statement!r}"

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param("go build ./... && go test ./...\n", id="two-commands-joined-by-and"),
            pytest.param("npm ci\n", id="one-command"),
            pytest.param("make > build.log\n", id="a-redirection-to-a-literal"),
            pytest.param("go build \\\n  ./...\n", id="a-line-joined-by-a-backslash"),
        ],
    )
    def test_plain_commands_pass(self, tree: Tree, text: str) -> None:
        """Plain commands, `&&` between two, a redirection to a literal and a backslash-joined line give no failure.

        Args:
            tree: The pinned shfmt's reading of a text.
            text: The body's text.
        """
        found = inline.failures(body(tree, text))

        assert found == (), f"failures was {found} for {text!r}"

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param("echo WISECI_JUST\n", id="a-just-interpolation"),
            pytest.param("echo WISECI_EXPR\n", id="an-actions-expression"),
        ],
    )
    def test_the_words_standing_for_an_interpolation_are_literals(self, tree: Tree, text: str) -> None:
        """`WISECI_JUST` and `WISECI_EXPR` are words, so a body holding them passes.

        Args:
            tree: The pinned shfmt's reading of a text.
            text: The body's text.
        """
        found = inline.failures(body(tree, text))

        assert found == (), f"failures was {found} for {text!r}"
