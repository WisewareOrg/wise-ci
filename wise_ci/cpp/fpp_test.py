"""Specifies `fpp`'s reader of `fpp-locate-defs`: the definitions its lines give and the lines it refuses."""

from pathlib import Path, PurePosixPath

import pytest

from wise_ci.cpp import fpp

CAPTURE = Path(__file__).resolve().parent.parent / "_testing" / "captures" / "cpp" / "fpp-syntax.txt"
LOCATE = 'locate component Gnc.Spinner at "Gnc/Spinner/Spinner.fpp"'


class TestDefinitions:
    """`definitions(text)`: one `Definition` per `locate <kind> <qualified name> at "<path>"` line."""

    def test_locate_lines_out_of_name_order_give_their_definitions_in_the_order_given(self) -> None:
        """Each qualified name is split at its dots, the quoted path is a POSIX path; no line is sorted or dropped."""
        found = fpp.definitions(f'{LOCATE}\nlocate port Gnc.Alpha at "Gnc/Ports/Alpha/Alpha.fpp"')

        assert found == (
            fpp.Definition("component", ("Gnc", "Spinner"), PurePosixPath("Gnc/Spinner/Spinner.fpp")),
            fpp.Definition("port", ("Gnc", "Alpha"), PurePosixPath("Gnc/Ports/Alpha/Alpha.fpp")),
        ), f"definitions returned {found!r}"

    def test_a_blank_line_between_two_locate_lines_is_skipped(self) -> None:
        """An empty line and a line of spaces between two lines are no line: both definitions are given."""
        found = fpp.definitions(f'{LOCATE}\n\n   \nlocate port Gnc.Alpha at "Gnc/Ports/Alpha/Alpha.fpp"')

        assert found == (
            fpp.Definition("component", ("Gnc", "Spinner"), PurePosixPath("Gnc/Spinner/Spinner.fpp")),
            fpp.Definition("port", ("Gnc", "Alpha"), PurePosixPath("Gnc/Ports/Alpha/Alpha.fpp")),
        ), f"definitions returned {found!r}"

    def test_empty_text_gives_no_definition(self) -> None:
        """Text with no line gives an empty tuple."""
        found = fpp.definitions("")

        assert found == (), f"definitions returned {found!r}"

    def test_a_kind_of_two_words_is_the_whole_kind(self) -> None:
        """Every word between `locate ` and the qualified name is the kind, so a `state machine` is read."""
        found = fpp.definitions('locate state machine Gnc.Mode at "Gnc/Mode.fpp"')

        assert found == (fpp.Definition("state machine", ("Gnc", "Mode"), PurePosixPath("Gnc/Mode.fpp")),), (
            f"definitions returned {found!r}"
        )

    @pytest.mark.parametrize(
        ("text", "line"),
        [
            pytest.param(f"{LOCATE}\ngarbage", "garbage", id="a-valid-line-then-garbage"),
            pytest.param(
                "locate component Gnc.Spinner at Gnc/Spinner/Spinner.fpp",
                "locate component Gnc.Spinner at Gnc/Spinner/Spinner.fpp",
                id="an-unquoted-path",
            ),
        ],
    )
    def test_a_line_of_another_shape_raises_with_that_line_and_returns_no_tuple(self, text: str, line: str) -> None:
        """The error holds the offending line verbatim, and the valid line before it is not returned.

        Args:
            text: The tool's output.
            line: The line the error holds.
        """
        with pytest.raises(fpp.FppOutput) as refused:
            fpp.definitions(text)

        assert refused.value.line == line, f"the error held {refused.value.line!r}, expected {line!r}"


def define(kind: str, name: str, path: str) -> fpp.Definition:
    """Build a `Definition` from its dotted name and POSIX path.

    Args:
        kind: The definition's kind.
        name: The qualified name, its segments joined by dots.
        path: The POSIX path of the file that defines it.

    Returns:
        The definition.
    """
    return fpp.Definition(kind, tuple(name.split(".")), PurePosixPath(path))


class TestFailures:
    """`failures(definitions)`: the lines the F´ style guide's Pascal case and module layout fail, in order."""

    @pytest.mark.parametrize(
        ("found", "expected"),
        [
            pytest.param(
                [define("component", "bad_module.Spinner", "bad_module/Spinner/Spinner.fpp")],
                ('bad_module/Spinner/Spinner.fpp: component bad_module.Spinner: "bad_module" is not Pascal case',),
                id="pascal-a-module-segment",
            ),
            pytest.param(
                [define("component", "Gnc.spinner", "Gnc/spinner/Spinner.fpp")],
                ('Gnc/spinner/Spinner.fpp: component Gnc.spinner: "spinner" is not Pascal case',),
                id="pascal-a-component",
            ),
            pytest.param(
                [define("port", "Gnc.lowerPort", "Gnc/Ports/lowerPort/lowerPort.fpp")],
                ('Gnc/Ports/lowerPort/lowerPort.fpp: port Gnc.lowerPort: "lowerPort" is not Pascal case',),
                id="pascal-a-port",
            ),
            pytest.param(
                [define("type", "Gnc.sample_type", "Gnc/Types/sample_type/Sample.fpp")],
                ('Gnc/Types/sample_type/Sample.fpp: type Gnc.sample_type: "sample_type" is not Pascal case',),
                id="pascal-a-type",
            ),
            pytest.param(
                [define("topology", "bad_module.Top", "bad_module/Top/Top.fpp")],
                ('bad_module/Top/Top.fpp: topology bad_module.Top: "bad_module" is not Pascal case',),
                id="pascal-a-topology-module-segment",
            ),
            pytest.param(
                [
                    define("component", "bad_b.zed_comp", "flat/Z.fpp"),
                    define("component", "bad_a.able_comp", "flat/A.fpp"),
                ],
                (
                    'flat/Z.fpp: component bad_b.zed_comp: "bad_b" is not Pascal case',
                    'flat/Z.fpp: component bad_b.zed_comp: "zed_comp" is not Pascal case',
                    "flat/Z.fpp: component bad_b.zed_comp is not in bad_b/zed_comp/",
                    'flat/A.fpp: component bad_a.able_comp: "bad_a" is not Pascal case',
                    'flat/A.fpp: component bad_a.able_comp: "able_comp" is not Pascal case',
                    "flat/A.fpp: component bad_a.able_comp is not in bad_a/able_comp/",
                ),
                id="two-definitions-out-of-name-order-keep-the-given-order-and-pascal-lines-before-the-layout-line",
            ),
            pytest.param(
                [define("port", "Gnc.Reading", "flat/Reading.fpp")],
                ("flat/Reading.fpp: port Gnc.Reading is not in Gnc/Ports/Reading/",),
                id="layout-a-port-outside-its-ports-directory",
            ),
            pytest.param(
                [define("type", "Gnc.Sample", "flat/Sample.fpp")],
                ("flat/Sample.fpp: type Gnc.Sample is not in Gnc/Types/Sample/",),
                id="layout-a-type-outside-its-types-directory",
            ),
            pytest.param(
                [define("component", "Gnc.Spinner", "flat/Spinner.fpp")],
                ("flat/Spinner.fpp: component Gnc.Spinner is not in Gnc/Spinner/",),
                id="layout-a-component-outside-its-directory",
            ),
            pytest.param(
                [define("topology", "Gnc.Deployment", "flat/Deployment.fpp")],
                ("flat/Deployment.fpp: topology Gnc.Deployment is not in Top/",),
                id="layout-a-topology-outside-top",
            ),
            pytest.param(
                [define("port", "Gnc.Reading", "src/Gnc/Ports/Reading/Reading.fpp")],
                (),
                id="a-port-in-place",
            ),
            pytest.param(
                [define("type", "Gnc.Sample", "src/Gnc/Types/Sample/Sample.fpp")],
                (),
                id="a-type-in-place",
            ),
            pytest.param(
                [define("component", "Gnc.Spinner", "src/Gnc/Spinner/Spinner.fpp")],
                (),
                id="a-component-in-place",
            ),
            pytest.param(
                [define("topology", "Gnc.Deployment", "src/Top/Deployment.fpp")],
                (),
                id="a-topology-in-place",
            ),
            pytest.param(
                [
                    define("component", "Gnc.Spinner", "Gnc/Spinner/Spinner.fpp"),
                    define("type", "Gnc.Spinner.Sample", "elsewhere/Sample.fpp"),
                ],
                (),
                id="a-type-qualified-by-a-component-is-exempt-from-the-layout",
            ),
            pytest.param(
                [define("constant", "bad_module.lower_constant", "flat/Constants.fpp")],
                (),
                id="a-constant-is-not-judged",
            ),
            pytest.param(
                [define("instance", "bad_module.lower_instance", "flat/Instances.fpp")],
                (),
                id="an-instance-is-not-judged",
            ),
            pytest.param(
                [define("state machine", "bad_module.lower_machine", "flat/Machines.fpp")],
                (),
                id="a-state-machine-is-not-judged",
            ),
        ],
    )
    def test_each_definition_gives_exactly_the_lines_the_guide_fails_it_with(
        self, found: list[fpp.Definition], expected: tuple[str, ...]
    ) -> None:
        """The whole tuple of lines is observed: one per failure, none for a definition in place or not judged.

        Args:
            found: The definitions `fpp-locate-defs` gave.
            expected: The lines `failures` returns.
        """
        failed = fpp.failures(tuple(found))

        assert failed == expected, f"failures returned {failed!r}, expected {expected!r}"


class TestTopologies:
    """`topologies(ast)`: the qualified names of the topologies `fpp-syntax -a` prints."""

    def test_a_topology_under_two_modules_and_one_after_a_sibling_module_are_named_and_an_instance_is_not(self) -> None:
        """The capture holds `Outer.Inner.First`, `Outer.Second` after the sibling module `Sibling`, and an instance."""
        found = fpp.topologies(CAPTURE.read_text(encoding="utf-8"))

        assert found == frozenset({("Outer", "Inner", "First"), ("Outer", "Second")}), f"topologies returned {found!r}"

    def test_a_blank_line_between_any_two_lines_of_the_tree_changes_no_name(self) -> None:
        """The capture with a blank line after each line names the same two topologies."""
        spaced = "\n\n".join(CAPTURE.read_text(encoding="utf-8").splitlines())

        found = fpp.topologies(spaced)

        assert found == frozenset({("Outer", "Inner", "First"), ("Outer", "Second")}), f"topologies returned {found!r}"
