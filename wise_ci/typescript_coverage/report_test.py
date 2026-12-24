"""Specifies the adapter that reads Vitest's istanbul `coverage-final.json` into per-file reach.

The report is captured from Vitest 5.1.2 with `@vitest/coverage-istanbul` 5.1.2, at
`_testing/captures/typescript_coverage/`, over one seed file, its keys' directory replaced by `@ROOT@`.
"""

import json
from pathlib import Path

import pytest

from wise_ci._coverage import FileReach
from wise_ci.typescript_coverage import report

CAPTURE = Path(__file__).resolve().parents[1] / "_testing" / "captures" / "typescript_coverage" / "istanbul.json"
SEED = "src/seed.ts"
SHARED_LINE = 16
DECISIONS_LINE = 10


class TestRead:
    """`read(path, root)` over the capture written into a root, its keys made relative to it."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Write the capture with its keys under a root.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.root = (tmp_path / "root").resolve()
        self.root.mkdir()
        self.path = tmp_path / "coverage-final.json"
        self.path.write_text(CAPTURE.read_text().replace("@ROOT@", str(self.root)))

    def seed(self) -> FileReach:
        """Read the capture and take the seed file's reach.

        Returns:
            The seed file's lines and branches.
        """
        found = report.read(self.path, self.root)
        assert found is not None, "the captured report was not read"
        assert list(found) == [SEED], f"files were {list(found)}"
        return found[SEED]

    def test_each_statement_becomes_its_start_line_with_its_count(self) -> None:
        """A reached statement reads 1 and an unreached one 0, on the line it starts."""
        lines = {line: count for line, count in self.seed().lines.items() if line != SHARED_LINE}

        assert lines == {2: 1, 3: 1, 5: 0, 8: 1, 10: 1, 13: 0}, f"lines were {lines}"

    def test_two_statements_on_one_line_give_that_line_the_lowest_count(self) -> None:
        """The one-line function's `return 1` is reached and its `return 2` is not, so the line reads 0."""
        lines = self.seed().lines

        assert lines[SHARED_LINE] == 0, f"line {SHARED_LINE} was {lines[SHARED_LINE]}"

    def test_each_branch_location_becomes_a_branch_labelled_by_its_line_and_place(self) -> None:
        """An `if` is two locations on its line, labelled `<line>:<n>`, the taken one 1 and the untaken 0."""
        branches = {label: count for label, count in self.seed().branches.items() if label.split(":")[0] == "2"}

        assert branches == {"2:0": 1, "2:1": 0}, f"branches were {branches}"

    def test_two_decisions_on_one_line_get_distinct_running_labels(self) -> None:
        """Two conditional expressions on line 10 are four locations, labelled 0 to 3 in order, never sharing a label."""
        branches = {label: count for label, count in self.seed().branches.items() if label.split(":")[0] == "10"}

        assert branches == {"10:0": 1, "10:1": 0, "10:2": 1, "10:3": 0}, f"branches were {branches}"

    def test_a_file_outside_the_root_is_dropped(self, tmp_path: Path) -> None:
        """A key that is not under the root belongs to no file of the repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        document = json.loads(self.path.read_text())
        entry = next(iter(document.values()))
        outside = str(tmp_path / "elsewhere" / "other.ts")
        document[outside] = {**entry, "path": outside}
        self.path.write_text(json.dumps(document))

        found = report.read(self.path, self.root)

        assert found is not None, "the report was not read"
        assert list(found) == [SEED], f"files were {list(found)}"

    def test_text_that_does_not_parse_is_none(self) -> None:
        """A report that is not JSON is unread."""
        self.path.write_text("this is not a coverage report\n")

        assert report.read(self.path, self.root) is None, "an unreadable report was read"

    def test_a_missing_file_is_none(self) -> None:
        """No report was written."""
        assert report.read(self.path.with_name("absent.json"), self.root) is None, "a missing report was read"
