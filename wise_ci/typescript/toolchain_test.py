"""Specifies `own_pins`: the second Node pins a repository's own files hold, which LANG-3 fails beside the root pin."""

from pathlib import Path

import pytest

from wise_ci._testing.repo import FixtureRepo, Untracked
from wise_ci._toolchain import Pin
from wise_ci.typescript import toolchain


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

    @pytest.mark.parametrize(
        ("path", "name"),
        [
            pytest.param(".nvmrc", ".nvmrc", id="a-root-nvmrc"),
            pytest.param("web/.nvmrc", ".nvmrc", id="a-nested-nvmrc"),
            pytest.param(".node-version", ".node-version", id="a-node-version-file"),
        ],
    )
    def test_each_tracked_version_file_is_a_pin_named_by_its_base_name_holding_its_first_line(
        self, path: str, name: str
    ) -> None:
        """A tracked `.nvmrc` or `.node-version` is a pin by its presence, its first line the value.

        Args:
            path: The file's path.
            name: The pin's name, the file's base name.
        """
        self.repo.seed({path: "24.0.0\nignored\n"})

        found = toolchain.own_pins(self.repo.root)

        assert found == (Pin(path, name, "24.0.0"),), f"pins were {found!r}"

    def test_an_untracked_version_file_is_no_pin(self) -> None:
        """A `.nvmrc` outside the index is not the repository's."""
        self.repo.seed({".nvmrc": Untracked("24.0.0\n")})

        found = toolchain.own_pins(self.repo.root)

        assert found == (), f"pins were {found!r}"
