"""Specifies `undocumented`, the read of Doxygen's XML for the declarations that carry no description (CXX-5).

The XML is Doxygen 1.18.0's own output over `include/seed.hpp`, `include/plain.hpp` and `other/other.hpp`, run with
`EXTRACT_ALL`, `EXTRACT_PRIVATE`, `GENERATE_XML` and `STRIP_FROM_PATH` set to the repository's root, so that every
`<location file>` is repository-relative (B-D57). `seed.hpp` documents `Documented`, its member `ok`, the enumeration
`Colour` with its enumerator `GREEN`, `briefOnly` (a brief only), `detailedOnly` (a detailed description only) and the
group `grp`. It leaves undocumented `Documented::bareMember` (line 11), `BareCompound` (14), the enumerator `RED`
(its enumeration's line, 17), the file-scope function `bareFree` (32), the namespace `ns` (34) and its function `bareNs`
(35), the group members `bareGrouped` (42) and `bareIngroup` (49), and `bareRelated` (46), which the relates command
moves into that class. `plain.hpp` has no file comment and one documented function. `other.hpp` holds the
undocumented `OutsideBare` (line 1).
"""

import shutil
from pathlib import Path

import pytest

from wise_ci.cpp import docs

XML = Path(__file__).resolve().parent.parent / "_testing" / "captures" / "cpp" / "doxygen-xml"
SEED = "include/seed.hpp"
PLAIN = "include/plain.hpp"
OTHER = "other/other.hpp"
UNDOCUMENTED = " is undocumented (CXX-5)"
SORTED = (
    f"{SEED}:11: Documented::bareMember{UNDOCUMENTED}",
    f"{SEED}:14: BareCompound{UNDOCUMENTED}",
    f"{SEED}:17: Colour::RED{UNDOCUMENTED}",
    f"{SEED}:32: bareFree{UNDOCUMENTED}",
    f"{SEED}:34: ns{UNDOCUMENTED}",
    f"{SEED}:35: ns::bareNs{UNDOCUMENTED}",
    f"{SEED}:42: grp::bareGrouped{UNDOCUMENTED}",
    f"{SEED}:46: Documented::bareRelated{UNDOCUMENTED}",
    f"{SEED}:49: grp::bareIngroup{UNDOCUMENTED}",
)


class TestUndocumented:
    """`undocumented(xml, headers)`: one line per compound, member or enumerator in a tracked header with no description."""

    def lines(self, headers: set[str], xml: Path = XML) -> tuple[str, ...]:
        """Read Doxygen's XML.

        Args:
            headers: The tracked headers whose declarations are judged.
            xml: Doxygen's XML output directory.

        Returns:
            What `undocumented` returned.
        """
        return docs.undocumented(xml, headers)

    @pytest.mark.parametrize(
        "line",
        [
            pytest.param(SORTED[1], id="a compound is named by its compoundname"),
            pytest.param(SORTED[0], id="a member is named by its compound, `::` and its name"),
            pytest.param(SORTED[2], id="an enumerator is named by its enumeration, `::` and its name"),
            pytest.param(SORTED[3], id="a member found only in a file compound is named by its name alone"),
            pytest.param(SORTED[4], id="a namespace is named by its compoundname"),
            pytest.param(SORTED[5], id="a namespace's member is named by the namespace, `::` and its name"),
            pytest.param(SORTED[6], id="a group's member is named by the group, `::` and its name"),
        ],
    )
    def test_each_kind_of_undocumented_declaration_is_named_in_its_own_form(self, line: str) -> None:
        """The line is given whole, its file the header's repository-relative path and its line the declaration's.

        Args:
            line: The line the capture's undocumented declaration gives.
        """
        found = self.lines({SEED})

        assert line in found, f"undocumented returned {found!r}"

    def test_the_documented_and_the_declarations_of_other_headers_are_left_out_and_the_rest_sorted(self) -> None:
        """Whole result: `briefOnly`, `detailedOnly`, `GREEN`, `ok` and `plain.hpp` are absent; sorted by file, line, name."""
        found = self.lines({SEED, PLAIN})

        assert found == SORTED, f"undocumented returned {found!r}"

    def test_a_declaration_in_a_header_outside_the_given_headers_is_named_only_when_it_is_given(self) -> None:
        """`OutsideBare`, undocumented in `other/other.hpp`, is named when that header is given."""
        without = self.lines({SEED})
        within = self.lines({SEED, OTHER})

        assert not any("OutsideBare" in line for line in without), f"undocumented returned {without!r}"
        assert f"{OTHER}:1: OutsideBare{UNDOCUMENTED}" in within, f"undocumented returned {within!r}"

    def test_a_member_listed_in_two_compounds_gives_one_line(self, tmp_path: Path) -> None:
        """`Documented`'s compound file copied under another name and listed in the index gives no second line.

        Args:
            tmp_path: The temporary directory.
        """
        xml = tmp_path / "xml"
        shutil.copytree(XML, xml)
        shutil.copy(xml / "structDocumented.xml", xml / "structDocumentedCopy.xml")
        index = xml / "index.xml"
        listing = '  <compound refid="structDocumentedCopy" kind="struct"><name>Documented</name></compound>\n'
        index.write_text(
            index.read_text(encoding="utf-8").replace("</doxygenindex>", f"{listing}</doxygenindex>"),
            encoding="utf-8",
        )
        assert listing in index.read_text(encoding="utf-8"), "the copy was not listed in the index"

        found = self.lines({SEED, PLAIN}, xml)

        assert found == SORTED, f"undocumented returned {found!r}"
