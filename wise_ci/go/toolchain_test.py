"""Specifies `own_pins`: the second Go pins a repository's own files hold, which LANG-3 fails beside the root pin."""

from pathlib import Path

import pytest

from wise_ci._testing.repo import FixtureRepo, Untracked
from wise_ci._toolchain import Pin, Unreadable
from wise_ci.go import toolchain

MODULE = "module example.com/m\n\ngo 1.26\n"
WITH_TOOLCHAIN = f"{MODULE}\ntoolchain go1.26.0\n"
WORK_WITH_TOOLCHAIN = "go 1.26\n\ntoolchain go1.26.0\n"


class TestOwnPins:
    """`own_pins(root)` over a committed fixture repository holding the files a case writes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the committed fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    def own_pins(self) -> list[Pin]:
        """Read the repository's own Go pins, sorted so a row does not depend on the reader's order.

        Returns:
            The pins `own_pins` returned.
        """
        return sorted(toolchain.own_pins(self.repo.root))

    def test_a_root_and_a_nested_go_version_file_are_each_a_pin_of_their_first_line(self) -> None:
        """Each tracked `.go-version` is a pin named by its base name, its value the first line."""
        self.repo.seed({".go-version": "1.26.0\n", "services/api/.go-version": "1.25.4\nignored\n"})

        found = self.own_pins()

        expected = [
            Pin(".go-version", ".go-version", "1.26.0"),
            Pin("services/api/.go-version", ".go-version", "1.25.4"),
        ]
        assert found == expected, f"pins were {found!r}"

    def test_a_toolchain_line_in_a_go_mod_is_a_pin_named_toolchain(self) -> None:
        """A `go.mod` naming a toolchain gives one pin, its value the toolchain as `go mod edit -json` reads it."""
        self.repo.seed({"go.mod": WITH_TOOLCHAIN})

        found = self.own_pins()

        assert found == [Pin("go.mod", "toolchain", "go1.26.0")], f"pins were {found!r}"

    def test_a_toolchain_line_in_a_nested_go_mod_is_a_pin_of_that_file(self) -> None:
        """A nested module's `toolchain` line is found as the root's is, under its own path."""
        self.repo.seed({"services/api/go.mod": WITH_TOOLCHAIN})

        found = self.own_pins()

        assert found == [Pin("services/api/go.mod", "toolchain", "go1.26.0")], f"pins were {found!r}"

    def test_a_toolchain_line_in_a_go_work_is_a_pin_named_toolchain(self) -> None:
        """A `go.work` naming a toolchain gives one pin, read through `go work edit -json`."""
        self.repo.seed({"go.work": WORK_WITH_TOOLCHAIN})

        found = self.own_pins()

        assert found == [Pin("go.work", "toolchain", "go1.26.0")], f"pins were {found!r}"

    def test_a_go_mod_with_no_toolchain_line_is_no_pin(self) -> None:
        """The `go` line is the module's language version, not a pin."""
        self.repo.seed({"go.mod": MODULE})

        found = self.own_pins()

        assert found == [], f"pins were {found!r}"

    def test_an_untracked_go_version_file_is_no_pin(self) -> None:
        """Only tracked files are read."""
        self.repo.seed({".go-version": Untracked("1.26.0\n")})

        found = self.own_pins()

        assert found == [], f"pins were {found!r}"

    @pytest.mark.parametrize("path", ["broken/go.mod", "broken/go.work"])
    def test_a_go_mod_or_go_work_that_go_cannot_read_raises_unreadable_naming_it(self, path: str) -> None:
        """`go mod edit -json` or `go work edit -json` exits non-zero over it, so the part is not judged, naming it.

        Args:
            path: The file go cannot read.
        """
        self.repo.seed({path: "this is not a go file {\n"})

        with pytest.raises(Unreadable) as raised:
            toolchain.own_pins(self.repo.root)

        assert (raised.value.path, raised.value.why) == (path, "does not parse"), (
            f"raised {raised.value.path!r}, {raised.value.why!r}"
        )
