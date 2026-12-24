"""Specifies the shell floor: the `.editorconfig` properties shfmt reads, and the flags `format` derives from them.

SH-4: shfmt reads EditorConfig when it is given no flags, so a file's resolved properties must hold the floor's four,
and no `ignore = true`. A missing property is reported as the line to write.
"""

from pathlib import Path

import pytest

from wise_ci.shell import floor

PATH = "scripts/run.sh"
PROPERTIES = {
    "indent_style": "space",
    "indent_size": "2",
    "switch_case_indent": "true",
    "binary_next_line": "true",
}
LINES = tuple(f"{name} = {value}" for name, value in PROPERTIES.items())


def editorconfig(properties: dict[str, str], section: str = "*") -> str:
    """Write a root `.editorconfig` with one section.

    Args:
        properties: The section's properties.
        section: The section's glob.

    Returns:
        The file's text.
    """
    body = "".join(f"{name} = {value}\n" for name, value in properties.items())
    return f"root = true\n\n[{section}]\n{body}"


class TestMissing:
    """`missing` over a root holding one `.editorconfig`."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Make the repository root.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.root = tmp_path

    def missing(self, text: str | None) -> tuple[str, ...]:
        """Write the root `.editorconfig`, when there is one, and read what `PATH` lacks.

        Args:
            text: The file's text, or None for a root with no file.

        Returns:
            What `missing` gives for `PATH`.
        """
        if text is not None:
            (self.root / ".editorconfig").write_text(text)
        return floor.missing(self.root, PATH)

    def test_a_file_holding_every_property_lacks_none(self) -> None:
        """The four properties resolved for the path give no line."""
        found = self.missing(editorconfig(PROPERTIES))

        assert found == (), f"missing was {found}"

    @pytest.mark.parametrize("name", PROPERTIES)
    def test_a_missing_property_is_the_line_to_write(self, name: str) -> None:
        """Each property's absence is reported alone, as the line that sets it.

        Args:
            name: The property left out.
        """
        properties = {key: value for key, value in PROPERTIES.items() if key != name}

        found = self.missing(editorconfig(properties))

        assert found == (f"{name} = {PROPERTIES[name]}",), f"missing was {found}"

    def test_a_property_with_another_value_is_the_line_to_write(self) -> None:
        """A property resolved to a value other than the floor's is reported as the line that sets the floor's."""
        found = self.missing(editorconfig({**PROPERTIES, "indent_size": "4"}))

        assert found == ("indent_size = 2",), f"missing was {found}"

    def test_ignore_true_is_overridden_by_the_line_ignore_false(self) -> None:
        """A file the section tells shfmt to skip is reported as the line that overrides it."""
        found = self.missing(editorconfig({**PROPERTIES, "ignore": "true"}))

        assert found == ("ignore = false",), f"missing was {found}"

    def test_a_section_that_does_not_match_the_path_gives_every_line(self) -> None:
        """Properties of another path's section do not resolve for this path, so all four are lacking, in order."""
        found = self.missing(editorconfig(PROPERTIES, section="*.py"))

        assert found == LINES, f"missing was {found}"

    def test_no_editorconfig_gives_every_line(self) -> None:
        """A root with no `.editorconfig` lacks all four, in the floor's order."""
        found = self.missing(None)

        assert found == LINES, f"missing was {found}"


class TestFlags:
    """`flags` over the floor."""

    def test_the_flags_are_those_shfmt_is_given_in_the_floors_order(self) -> None:
        """`format` passes two spaces of indent, indented `case` bodies and a binary operator that starts its line."""
        found = floor.flags()

        assert found == ("-i", "2", "-ci", "-bn"), f"flags was {found}"
