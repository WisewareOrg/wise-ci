"""Specifies LANG-6's count for shell: one plus each decision a function holds, read from shfmt's tree.

A function counts 1, plus one for each `if`, `elif`, `for`, `while`, `until`, `case` item, `&&` and `||`; above 15
fails. `count` reads one function; `counts` reads every function of a file.
"""

from collections.abc import Callable, Mapping
from typing import cast

import pytest

from wise_ci.shell import complexity

Tree = Callable[[str, str], Mapping[str, object]]


def function(body: str) -> str:
    """Write a function named `f` whose body is one statement.

    Args:
        body: The statement.

    Returns:
        The function's text.
    """
    return f"f() {{\n  {body}\n}}\n"


class TestCount:
    """`count` over one `FuncDecl` node of the tree the pinned shfmt gives."""

    @pytest.mark.parametrize(
        ("body", "count"),
        [
            pytest.param("if a; then :; fi", 2, id="if"),
            pytest.param("if a; then :; elif b; then :; fi", 3, id="elif-beside-its-if"),
            pytest.param("for i in a; do :; done", 2, id="for"),
            pytest.param("while a; do :; done", 2, id="while"),
            pytest.param("until a; do :; done", 2, id="until"),
            pytest.param("case x in a) :;; b) :;; esac", 3, id="each-case-item"),
            pytest.param("a && b", 2, id="and"),
            pytest.param("a || b", 2, id="or"),
        ],
    )
    def test_each_decision_adds_one(self, tree: Tree, body: str, count: int) -> None:
        """A function counts 1 plus one for each construct the body holds.

        Args:
            tree: The pinned shfmt's reading of a text.
            body: The function's one statement.
            count: The function's count.
        """
        statements = cast(list[Mapping[str, Mapping[str, object]]], tree(function(body), "bash")["Stmts"])
        node = statements[0]["Cmd"]

        found = complexity.count(node)

        assert found == count, f"count was {found} for {body!r}, expected {count}"


class TestCounts:
    """`counts` over a whole file: each function's name, line and count, in source order."""

    def test_an_empty_function_counts_one(self, tree: Tree) -> None:
        """A function holding no decision counts 1.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        found = complexity.counts(tree(function(":"), "bash"))

        assert found == (("f", 1, 1),), f"counts was {found}"

    def test_two_functions_are_counted_apart(self, tree: Tree) -> None:
        """Each function's decisions are its own.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = f"{function('if a; then :; fi')}\n{function(':').replace('f()', 'g()')}"

        found = complexity.counts(tree(text, "bash"))

        assert found == (("f", 1, 2), ("g", 5, 1)), f"counts was {found}"

    def test_a_nested_function_counts_only_its_own_decisions(self, tree: Tree) -> None:
        """A function defined inside another is its own entry, after the outer, and its decisions are not the outer's.

        Args:
            tree: The pinned shfmt's reading of a text.
        """
        text = "outer() {\n  if a; then :; fi\n  inner() {\n    if b; then :; elif c; then :; fi\n  }\n}\n"

        found = complexity.counts(tree(text, "bash"))

        assert found == (("outer", 1, 2), ("inner", 3, 3)), f"counts was {found}"
