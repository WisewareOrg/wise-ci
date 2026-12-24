"""Specifies `undocumented`, the read of Doxygen's XML for the declarations that carry no description (CXX-5).

The XML is Doxygen 1.18.0's own output over a seed header, captured with `STRIP_FROM_PATH` set to the repository's root
so that every `<location file>` is repository-relative (B-D57).
"""

from pathlib import Path

from wise_ci.cpp import docs

XML = Path(__file__).resolve().parent.parent / "_testing" / "captures" / "cpp" / "doxygen-xml"
SEED = "include/seed.hpp"
OTHER = "other/other.hpp"


class TestUndocumented:
    """`undocumented(xml, headers)`: one line per compound, member or enumerator in a tracked header with no description."""

    def lines(self, headers: set[str]) -> tuple[str, ...]:
        """Read the captured XML.

        Args:
            headers: The tracked headers whose declarations are judged.

        Returns:
            What `undocumented` returned.
        """
        return docs.undocumented(XML, headers)

    def test_a_compound_with_no_description_is_named_by_its_file_line_and_name(self) -> None:
        """`struct BareCompound`, empty brief and detailed descriptions, is named at its line."""
        found = self.lines({SEED})

        assert f"{SEED}:13: BareCompound is undocumented (CXX-5)" in found, f"undocumented returned {found!r}"

    def test_a_member_with_no_description_is_named_by_its_compound_and_name(self) -> None:
        """`Documented::bareMember` is named at its own line, 10."""
        found = self.lines({SEED})

        assert f"{SEED}:10: Documented::bareMember is undocumented (CXX-5)" in found, f"undocumented returned {found!r}"

    def test_an_enumerator_with_no_description_is_named_by_its_enum_and_name(self) -> None:
        """`Colour::RED` is named at its enumeration's line, 16; the documented `GREEN` is not."""
        found = self.lines({SEED})

        assert f"{SEED}:16: Colour::RED is undocumented (CXX-5)" in found, f"undocumented returned {found!r}"
        assert not any("GREEN" in line for line in found), f"undocumented returned {found!r}"

    def test_a_brief_only_and_a_detailed_only_description_each_document_a_declaration(self) -> None:
        """Whole result: `briefOnly` and `detailedOnly` are absent, and the three findings are sorted by file, line, name."""
        found = self.lines({SEED})

        assert found == (
            f"{SEED}:10: Documented::bareMember is undocumented (CXX-5)",
            f"{SEED}:13: BareCompound is undocumented (CXX-5)",
            f"{SEED}:16: Colour::RED is undocumented (CXX-5)",
        ), f"undocumented returned {found!r}"

    def test_a_declaration_in_a_header_outside_the_given_headers_is_not_named(self) -> None:
        """`OutsideBare`, undocumented in `other/other.hpp`, is named only when that header is given."""
        without = self.lines({SEED})
        within = self.lines({SEED, OTHER})

        assert not any("OutsideBare" in line for line in without), f"undocumented returned {without!r}"
        assert f"{OTHER}:3: OutsideBare is undocumented (CXX-5)" in within, f"undocumented returned {within!r}"
