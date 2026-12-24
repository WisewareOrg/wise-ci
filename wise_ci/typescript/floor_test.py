"""Specifies the Prettier floor: one root `.prettierrc.json` equal as data to the shipped one, and no other form."""

import json
from pathlib import Path

import pytest

import wise_ci
from wise_ci._testing.repo import FixtureRepo
from wise_ci.typescript import floor

SHIPPED = json.loads((Path(wise_ci.__file__).resolve().parent / "typescript" / "prettier-floor.json").read_text())
ROOT_FILE = ".prettierrc.json"
MISSING = ".prettierrc.json: missing at the repository root"
DIFFERS = ".prettierrc.json: differs from the shipped Prettier floor"
BESIDES = "a Prettier configuration besides the root .prettierrc.json"


class TestFailures:
    """`failures(root)` over a committed fixture repository holding the files a case writes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the committed fixture repository holding a root file equal to the floor.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.write(ROOT_FILE, json.dumps(SHIPPED, indent=2) + "\n")
        self.repo.commit()

    def failures(self, files: dict[str, str | None]) -> tuple[str, ...]:
        """Seed the files and read the floor's failures.

        Args:
            files: Each file's path and content, or None to remove it.

        Returns:
            The failure lines.
        """
        self.repo.seed(files)
        return floor.failures(self.repo.root)

    def test_a_root_file_equal_to_the_floor_has_no_failure(self) -> None:
        """The file as the floor holds it, and nothing else."""
        assert floor.failures(self.repo.root) == (), "an equal root file failed"

    def test_the_same_keys_in_another_order_have_no_failure(self) -> None:
        """Equal as data: the order of keys is no difference."""
        reordered = dict(reversed(list(SHIPPED.items())))

        found = self.failures({ROOT_FILE: json.dumps(reordered)})

        assert found == (), f"failures were {found}"

    def test_a_value_that_differs_fails(self) -> None:
        """A `printWidth` other than the floor's is a difference."""
        found = self.failures({ROOT_FILE: json.dumps({**SHIPPED, "printWidth": SHIPPED["printWidth"] + 1})})

        assert found == (DIFFERS,), f"failures were {found}"

    def test_no_root_file_fails(self) -> None:
        """A repository with no root `.prettierrc.json` is missing the floor."""
        found = self.failures({ROOT_FILE: None})

        assert found == (MISSING,), f"failures were {found}"

    @pytest.mark.parametrize(
        ("path", "text"),
        [
            pytest.param(".prettierrc", "{}\n", id="a-root-prettierrc"),
            pytest.param("web/prettier.config.js", "export default {};\n", id="a-nested-prettier-config-js"),
            pytest.param(
                "web/package.json", '{"name": "web", "prettier": {}}\n', id="a-prettier-key-in-a-package-json"
            ),
            pytest.param(".prettierrc.yaml", "semi: true\n", id="a-root-prettierrc-yaml"),
            pytest.param("web/.prettierrc.json", "{}\n", id="a-nested-prettierrc-json"),
        ],
    )
    def test_any_other_prettier_configuration_form_fails_naming_its_file(self, path: str, text: str) -> None:
        """A second configuration, whatever its form and place, is one failure naming the file that holds it.

        Args:
            path: The file's path.
            text: The file's text.
        """
        found = self.failures({path: text})

        assert found == (f"{path}: {BESIDES}",), f"failures were {found}"
