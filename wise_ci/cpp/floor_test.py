"""Specifies the clang-format floor: the one root `.clang-format` equal to the shipped file, and no other."""

from pathlib import Path

import pytest
import yaml

import wise_ci
from wise_ci._testing.repo import FixtureRepo
from wise_ci.cpp import floor

SHIPPED = Path(wise_ci.__file__).resolve().parent / "cpp" / "clang-format-floor.yml"


class TestFailures:
    """`failures(root)` over a committed fixture repository whose root `.clang-format` a case writes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the committed fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()
        self.floor = SHIPPED.read_text(encoding="utf-8")

    def test_a_root_file_equal_to_the_shipped_floor_passes(self) -> None:
        """The shipped floor, copied to the root, leaves nothing to fail."""
        self.repo.seed({".clang-format": self.floor})

        found = floor.failures(self.repo.root)

        assert found == (), f"failures returned {found!r}"

    def test_the_same_keys_in_another_order_pass(self) -> None:
        """The comparison is of the YAML, not the text: keys reordered are equal."""
        data = yaml.safe_load(self.floor)
        reordered = yaml.safe_dump(dict(reversed(list(data.items()))), sort_keys=False)
        self.repo.seed({".clang-format": reordered})

        found = floor.failures(self.repo.root)

        assert found == (), f"failures returned {found!r}"

    def test_a_value_that_differs_fails_naming_the_file(self) -> None:
        """`IndentWidth: 2` where the floor holds another value fails the root file."""
        data = yaml.safe_load(self.floor)
        data["IndentWidth"] = 2 if data.get("IndentWidth") != 2 else 3
        self.repo.seed({".clang-format": yaml.safe_dump(data)})

        found = floor.failures(self.repo.root)

        assert len(found) == 1 and ".clang-format" in found[0], f"failures returned {found!r}"

    def test_a_root_file_that_is_not_valid_yaml_fails_naming_the_file(self) -> None:
        """A root `.clang-format` holding `{` is not valid YAML: that is the one line."""
        self.repo.seed({".clang-format": "{"})

        found = floor.failures(self.repo.root)

        assert found == (".clang-format: not valid YAML",), f"failures returned {found!r}"

    def test_no_root_file_fails_naming_the_file(self) -> None:
        """A repository with no tracked root `.clang-format` fails."""
        found = floor.failures(self.repo.root)

        assert len(found) == 1 and ".clang-format" in found[0], f"failures returned {found!r}"

    @pytest.mark.parametrize("name", ["src/.clang-format", "src/_clang-format", "_clang-format"])
    def test_a_second_file_anywhere_fails_naming_it(self, name: str) -> None:
        """A nested `.clang-format`, and a `_clang-format` at any depth, fail beside a valid root file.

        Args:
            name: The second file's path.
        """
        self.repo.seed({".clang-format": self.floor, name: self.floor})

        found = floor.failures(self.repo.root)

        assert len(found) == 1 and name in found[0], f"failures returned {found!r}"
