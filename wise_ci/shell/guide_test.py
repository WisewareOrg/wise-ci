"""Specifies `problems`: the guide's decidable rules for a shell file, read from shfmt's tree and the file's text.

SH-1 and Google's shell guide: function names are lower case with `_` and `::`; a file that defines functions defines
`main` last and ends by calling it as `main "$@"`; no `eval` or `alias`; a header comment; no statement between
functions (§8.6) and no command or loop before the first; constants and exports are upper case and declared above the
first function, and an upper-case global is made readonly or exported (§8.3); a `TODO` names an identifier (§4.4).
Each problem is a line number and a message; a problem line is the line of the construct it names.
"""

from collections.abc import Callable, Mapping

import pytest

from wise_ci.shell import guide

Tree = Callable[[str, str], Mapping[str, object]]
SHEBANG = "#!/usr/bin/env bash\n"
HEADER = "# A script.\n"
MAIN = 'main() {\n  :\n}\n\nmain "$@"\n'
CALL = 'main "$@"'


def script(*parts: str, header: str = HEADER) -> str:
    """Join a valid script's parts: its shebang, its header comment, the parts, then `main` called last.

    Args:
        *parts: The text between the header and `main`.
        header: The header comment, empty for none.

    Returns:
        The script's text.
    """
    return f"{SHEBANG}{header}{''.join(parts)}{MAIN}"


def line_of(text: str, needle: str) -> int:
    """Find the 1-based line of the first line holding some text.

    Args:
        text: The script's text.
        needle: What the line holds.

    Returns:
        The line's number.
    """
    return next(number for number, line in enumerate(text.split("\n"), start=1) if needle in line)


def problems_of(tree: Tree, text: str, language: str = "bash") -> tuple[tuple[int, str], ...]:
    """Read a text and give its problems.

    Args:
        tree: The pinned shfmt's reading of a text.
        text: The file's text.
        language: The language shfmt reads it as.

    Returns:
        What `problems` gives for the text.
    """
    return guide.problems(tree(text, language), text)


class TestFunctionNames:
    """SH-1: a function's name is lower case, with `_` and `::` between lower-case words."""

    @pytest.mark.parametrize("name", [pytest.param("Foo", id="capital"), pytest.param("foo-bar", id="hyphen")])
    def test_a_name_outside_the_pattern_is_reported_at_its_line(self, tree: Tree, name: str) -> None:
        """A function named `Foo` or `foo-bar` fails, naming the function.

        Args:
            tree: The pinned shfmt's reading of a text.
            name: The function's name.
        """
        text = script(f"{name}() {{\n  :\n}}\n\n")

        found = problems_of(tree, text)

        expected = ((line_of(text, f"{name}()"), f"function {name}: name is not lower case with _ or :: (SH-1)"),)
        assert found == expected, f"problems was {found}"

    def test_a_namespaced_name_with_a_capital_is_reported(self, tree: Tree) -> None:
        """`ns::Foo` fails: each word of a namespaced name is lower case.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = script("ns::Foo() {\n  :\n}\n\n")

        found = problems_of(tree, text)

        expected = ((line_of(text, "ns::Foo()"), "function ns::Foo: name is not lower case with _ or :: (SH-1)"),)
        assert found == expected, f"problems was {found}"

    @pytest.mark.parametrize(
        "name", [pytest.param("foo_bar", id="underscore"), pytest.param("ns::foo", id="namespace")]
    )
    def test_a_name_in_the_pattern_is_no_problem(self, tree: Tree, name: str) -> None:
        """`foo_bar` and `ns::foo` pass.

        Args:
            tree: The pinned shfmt's reading of a text.
            name: The function's name.
        """
        found = problems_of(tree, script(f"{name}() {{\n  :\n}}\n\n"))

        assert found == (), f"problems was {found}"


class TestMain:
    """SH-1: a file defining a function other than `main` defines `main` last and ends by calling `main "$@"`."""

    def test_a_file_whose_last_command_is_not_the_main_call_is_reported_at_that_line(self, tree: Tree) -> None:
        """A file defining `helper` and ending in another command fails at that command.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = f"{SHEBANG}{HEADER}helper() {{\n  :\n}}\n\nhelper\n"

        found = problems_of(tree, text)

        expected = ((text.count("\n"), f"last line that is not a comment is not {CALL} (SH-1)"),)
        assert found == expected, f"problems was {found}"

    def test_a_main_call_is_the_last_line_even_with_a_comment_after_it(self, tree: Tree) -> None:
        """A comment after `main "$@"` does not move the last line that counts.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        found = problems_of(tree, f"{script()}# end of the script\n")

        assert found == (), f"problems was {found}"

    def test_a_file_with_main_called_last_has_no_problem(self, tree: Tree) -> None:
        """A script defining `main` and calling `main "$@"` last passes.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        found = problems_of(tree, script())

        assert found == (), f"problems was {found}"

    def test_a_bats_file_with_a_setup_function_and_a_test_needs_no_main_call(self, tree: Tree) -> None:
        """The `main "$@"` rule does not apply to a file holding a `@test`.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = f'{HEADER}\nsetup() {{\n  :\n}}\n\n@test "a" {{\n  :\n}}\n'

        found = problems_of(tree, text, "bats")

        assert found == (), f"problems was {found}"

    def test_main_defined_before_another_function_is_reported_at_its_line(self, tree: Tree) -> None:
        """`main` must be the last function defined.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = f"{SHEBANG}{HEADER}main() {{\n  :\n}}\n\nhelper() {{\n  :\n}}\n\n{CALL}\n"

        found = problems_of(tree, text)

        assert found == ((line_of(text, "main()"), "main is not the last function defined (SH-1)"),), (
            f"problems was {found}"
        )


class TestBannedCommands:
    """SH-1: no `eval` and no `alias`."""

    @pytest.mark.parametrize(
        ("command", "message"),
        [
            pytest.param('eval "true"', "eval is used (SH-1)", id="eval"),
            pytest.param("alias ll='ls -l'", "alias is used (SH-1)", id="alias"),
        ],
    )
    def test_the_command_is_reported_at_its_line(self, tree: Tree, command: str, message: str) -> None:
        """`eval` and `alias` each fail at the line that uses them.

        Args:
            tree: The pinned shfmt's reading of a text.
            command: The command.
            message: The expected message.
        """
        text = f"{SHEBANG}{HEADER}main() {{\n  {command}\n}}\n\n{CALL}\n"

        found = problems_of(tree, text)

        assert found == ((line_of(text, command), message),), f"problems was {found}"


class TestHeader:
    """SH-1: a comment precedes the file's first command."""

    def test_a_file_with_no_comment_is_reported_at_line_one(self, tree: Tree) -> None:
        """A file with no comment before its first command fails at its first line.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        found = problems_of(tree, MAIN)

        assert found == ((1, "no header comment (SH-1)"),), f"problems was {found}"

    def test_a_shebang_line_is_not_the_header(self, tree: Tree) -> None:
        """A file whose only comment is its `#!` line has no header comment.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        found = problems_of(tree, f"{SHEBANG}{MAIN}")

        assert found == ((1, "no header comment (SH-1)"),), f"problems was {found}"

    def test_a_file_with_a_comment_first_has_no_problem(self, tree: Tree) -> None:
        """A comment before the first command is the header.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        found = problems_of(tree, f"{HEADER}{MAIN}")

        assert found == (), f"problems was {found}"


class TestBetweenFunctions:
    """Google shell §8.6: no executable code between functions, and little before the first."""

    def test_a_statement_between_functions_is_reported_at_its_line(self, tree: Tree) -> None:
        """A statement between the first and the last function fails.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = script("first() {\n  :\n}\n\necho hi\n\n")

        found = problems_of(tree, text)

        expected = ((line_of(text, "echo hi"), "a statement between functions (Google shell §8.6)"),)
        assert found == expected, f"problems was {found}"

    def test_a_file_with_no_function_has_no_before_or_between_finding(self, tree: Tree) -> None:
        """With no function there is no "before" or "between", so a plain command passes.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        found = problems_of(tree, f"{HEADER}echo x\n")

        assert found == (), f"problems was {found}"

    def test_a_bats_test_between_functions_is_a_declaration(self, tree: Tree) -> None:
        """A bats `@test` between two functions is not code, so it passes.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = script('first() {\n  :\n}\n\n@test "x" {\n  :\n}\n\n')

        found = problems_of(tree, text, "bats")

        assert found == (), f"problems was {found}"

    @pytest.mark.parametrize(
        "statement",
        [
            pytest.param("echo hi", id="a-simple-command"),
            pytest.param("for i in a; do :; done", id="a-loop"),
            pytest.param("until true; do :; done", id="an-until-loop"),
            pytest.param('"$cmd" x', id="a-command-whose-first-word-is-not-a-literal"),
        ],
    )
    def test_a_command_or_loop_before_the_first_function_is_reported_at_its_line(
        self, tree: Tree, statement: str
    ) -> None:
        """A simple command or a loop before the first function fails.

        Args:
            tree: The pinned shfmt's reading of a text.
            statement: The statement.
        """
        text = script(f"{statement}\n\n")

        found = problems_of(tree, text)

        expected = ((line_of(text, statement), "a command or loop before the first function (Google shell §8.6)"),)
        assert found == expected, f"problems was {found}"

    @pytest.mark.parametrize(
        "statement",
        [
            pytest.param("greeting=hi", id="an-assignment"),
            pytest.param("set -euo pipefail", id="set"),
            pytest.param("source lib.sh", id="source"),
            pytest.param(". lib.sh", id="dot"),
            pytest.param("shopt -s nullglob", id="shopt"),
            pytest.param("readonly X=1", id="readonly"),
            pytest.param("export X=1", id="export"),
            pytest.param("unset X", id="unset"),
            pytest.param("load helper", id="load"),
        ],
    )
    def test_an_include_or_a_declaration_before_the_first_function_is_no_problem(
        self, tree: Tree, statement: str
    ) -> None:
        """An assignment, `set`, `source`, `.`, `shopt`, `readonly`, `export`, `unset` and `load` may precede the first.

        Args:
            tree: The pinned shfmt's reading of a text.
            statement: The one statement before the first function.
        """
        found = problems_of(tree, script(f"{statement}\n\n"))

        assert found == (), f"problems was {found} for {statement!r}"

    def test_a_statement_between_two_bats_tests_is_reported_at_its_line(self, tree: Tree) -> None:
        """A bats file holding `@test`, an `echo` and another `@test` fails at the `echo`.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = f'{HEADER}\n@test "a" {{\n  :\n}}\n\necho x\n\n@test "b" {{\n  :\n}}\n'

        found = problems_of(tree, text, "bats")

        expected = ((line_of(text, "echo x"), "a statement between functions (Google shell §8.6)"),)
        assert found == expected, f"problems was {found}"

    @pytest.mark.parametrize(
        "statement",
        [
            pytest.param("if true; then :; fi", id="if"),
            pytest.param("case x in y) :;; esac", id="case"),
            pytest.param("true && true", id="and"),
            pytest.param("true || true", id="or"),
            pytest.param("a | b", id="a-pipeline"),
            pytest.param("(a)", id="a-subshell"),
            pytest.param("{ a; }", id="a-block"),
            pytest.param("[[ -n x ]]", id="a-test-clause"),
            pytest.param("let x=1", id="a-let-clause"),
        ],
    )
    def test_a_condition_before_the_first_function_is_no_problem(self, tree: Tree, statement: str) -> None:
        """An `if`, a `case`, `&&`, `||`, a pipeline, a subshell, a block, `[[ ]]` and `let` pass unexamined.

        Args:
            tree: The pinned shfmt's reading of a text.
            statement: The statement.
        """
        found = problems_of(tree, script(f"{statement}\n\n"))

        assert found == (), f"problems was {found}"


class TestConstants:
    """Google shell §8.3: constants and exports are upper case and declared at the top; globals are sealed."""

    @pytest.mark.parametrize(
        ("declaration", "name"),
        [
            pytest.param("readonly lower_const=1", "lower_const", id="readonly"),
            pytest.param("export lower_env=1", "lower_env", id="export"),
            pytest.param("declare -xr mixedCase=1", "mixedCase", id="declare-x-r"),
        ],
    )
    def test_a_constant_or_export_that_is_not_upper_case_is_reported_at_its_line(
        self, tree: Tree, declaration: str, name: str
    ) -> None:
        """A name given to `readonly`, `export` or `declare -xr` fails unless it is upper case.

        Args:
            tree: The pinned shfmt's reading of a text.
            declaration: The declaration.
            name: The name it declares.
        """
        text = script(f"{declaration}\n\n")

        found = problems_of(tree, text)

        expected = (
            (line_of(text, declaration), f"{name}: constant or exported name is not upper case (Google shell §8.3)"),
        )
        assert found == expected, f"problems was {found}"

    def test_a_constant_declared_below_the_first_function_is_reported_at_its_line(self, tree: Tree) -> None:
        """A `readonly` after the functions fails.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = f"{SHEBANG}{HEADER}main() {{\n  :\n}}\n\nreadonly LATE_CONST=1\n{CALL}\n"

        found = problems_of(tree, text)

        expected = (
            (line_of(text, "LATE_CONST"), "LATE_CONST: constant declared below the first function (Google shell §8.3)"),
        )
        assert found == expected, f"problems was {found}"

    @pytest.mark.parametrize(
        "declaration",
        [pytest.param("export -f main", id="export-f"), pytest.param("declare -p PATH", id="declare-p")],
    )
    def test_a_function_export_and_a_declare_that_prints_are_skipped(self, tree: Tree, declaration: str) -> None:
        """`export -f` names a function and `declare -p` prints, so neither is a constant.

        Args:
            tree: The pinned shfmt's reading of a text.
            declaration: The declaration, after the last function.
        """
        text = f"{SHEBANG}{HEADER}main() {{\n  :\n}}\n\n{declaration}\n{CALL}\n"

        found = problems_of(tree, text)

        assert found == (), f"problems was {found}"

    def test_an_upper_case_global_never_made_readonly_or_exported_is_reported_at_its_line(self, tree: Tree) -> None:
        """An upper-case assignment outside a function that nothing seals fails.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = script("COUNTER=0\n\n")

        found = problems_of(tree, text)

        expected = (
            (line_of(text, "COUNTER=0"), "COUNTER: global never made readonly or exported (Google shell §8.3)"),
        )
        assert found == expected, f"problems was {found}"

    @pytest.mark.parametrize(
        ("declaration", "name"),
        [
            pytest.param("export lower=1", "lower", id="export-in-a-function"),
            pytest.param("declare -x lower=1", "lower", id="declare-x-in-a-function"),
        ],
    )
    def test_an_export_inside_a_function_is_name_checked(self, tree: Tree, declaration: str, name: str) -> None:
        """`export` and `declare -x` name a variable the environment sees wherever they stand, a function body too.

        Args:
            tree: The pinned shfmt's reading of a text.
            declaration: The declaration inside `main`.
            name: The name it declares.
        """
        text = f"{SHEBANG}{HEADER}main() {{\n  {declaration}\n}}\n\n{CALL}\n"

        found = problems_of(tree, text)

        expected = (
            (line_of(text, declaration), f"{name}: constant or exported name is not upper case (Google shell §8.3)"),
        )
        assert found == expected, f"problems was {found}"

    def test_an_unsealed_global_assigned_twice_is_reported_once_at_its_first_assignment(self, tree: Tree) -> None:
        """The fault is the name's, so a second assignment adds no line.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = script("COUNTER=0\nCOUNTER=1\n\n")

        found = problems_of(tree, text)

        expected = (
            (line_of(text, "COUNTER=0"), "COUNTER: global never made readonly or exported (Google shell §8.3)"),
        )
        assert found == expected, f"problems was {found}"

    def test_a_readonly_only_inside_a_function_does_not_seal_a_global(self, tree: Tree) -> None:
        """A `readonly` in a function body runs only when the function is called, so the global is still unsealed.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = f"{SHEBANG}{HEADER}COUNTER=0\n\nmain() {{\n  readonly COUNTER\n}}\n\n{CALL}\n"

        found = problems_of(tree, text)

        expected = (
            (line_of(text, "COUNTER=0"), "COUNTER: global never made readonly or exported (Google shell §8.3)"),
        )
        assert found == expected, f"problems was {found}"

    def test_a_prefix_assignment_sets_no_global(self, tree: Tree) -> None:
        """`X=1 true` after the functions scopes `X` to the command, so no unsealed global is reported.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = f"{SHEBANG}{HEADER}main() {{\n  :\n}}\n\nX=1 true\n{CALL}\n"

        found = problems_of(tree, text)

        assert found == (), f"problems was {found}"

    def test_an_upper_case_global_made_readonly_afterwards_is_no_problem(self, tree: Tree) -> None:
        """A runtime constant sealed by a later `readonly` passes.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        found = problems_of(tree, script("COUNTER=0\nreadonly COUNTER\n\n"))

        assert found == (), f"problems was {found}"


class TestTodo:
    """Google shell §4.4: a `TODO` names an identifier."""

    @pytest.mark.parametrize(
        ("comment", "problem"),
        [
            pytest.param("# TODO: x", True, id="no-identifier"),
            pytest.param("# see TODO", True, id="the-word-inside-a-comment"),
            pytest.param("# todo(x): y", True, id="lower-case-before-a-parenthesis"),
            pytest.param("# Todo: y", True, id="mixed-case-before-a-colon"),
            pytest.param("# TODO(name): x", False, id="an-identifier"),
        ],
    )
    def test_a_todo_without_an_identifier_is_reported_at_its_line(
        self, tree: Tree, comment: str, problem: bool
    ) -> None:
        """`# TODO: x` fails and `# TODO(name): x` passes.

        Args:
            tree: The pinned shfmt's reading of a text.
            comment: The comment.
            problem: Whether it is reported.
        """
        text = script(f"{comment}\n")

        found = problems_of(tree, text)

        message = "TODO is not of the form TODO(<identifier>): (Google shell §4.4)"
        expected = ((line_of(text, comment), message),) if problem else ()
        assert found == expected, f"problems was {found}"
