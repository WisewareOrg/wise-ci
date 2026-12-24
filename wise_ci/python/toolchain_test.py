"""Specifies `python`'s toolchain rule (LANG-3): one exact interpreter pin in a root `.python-version`, no other."""

from collections.abc import Mapping
from pathlib import Path

import pytest

from wise_ci import _toolchain
from wise_ci._testing.repo import FixtureRepo
from wise_ci._toolchain_test import BACKENDS, setup_step
from wise_ci.python import toolchain

NOT_ONE_LINE = ".python-version: not one X.Y.Z line"
NO_ROOT_FILE = "no .python-version at the root"
VALID = "3.13.2\n"


class TestToolchain:
    """`toolchain.problems` over a committed fixture repository holding the files a case seeds."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Build the committed fixture repository holding a valid root pin, and answer `backend` from the mapping.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.write(".python-version", VALID)
        self.repo.commit()
        monkeypatch.setattr(_toolchain, "backend", lambda key: BACKENDS.get(key, key))

    def problems(self, files: Mapping[str, str | bytes | None]) -> list[str]:
        """Seed the files and read the problems, ordered so a row need not depend on the order.

        Args:
            files: Each file's path and content, or None to remove it.

        Returns:
            The problem lines, sorted.
        """
        self.repo.seed(files)
        return sorted(toolchain.problems(self.repo.root))

    @pytest.mark.parametrize(
        ("version", "expected"),
        [
            pytest.param("3.13.2\n", [], id="row-1-an-exact-pin"),
            pytest.param("# pinned for CI\n3.13.2\n", [], id="row-2-a-comment-beside-one-line"),
            pytest.param("  3.13.2  \n", [], id="row-2a-padded-with-spaces"),
            pytest.param("\n\n3.13.2\n\n", [], id="row-2b-between-blank-lines"),
            pytest.param("3.12\n", [NOT_ONE_LINE], id="row-3-two-components"),
            pytest.param("3.12.1.0\n", [NOT_ONE_LINE], id="row-4-four-components"),
            pytest.param("3.12.*\n", [NOT_ONE_LINE], id="row-5-a-wildcard"),
            pytest.param("cpython-3.12.1\n", [NOT_ONE_LINE], id="row-6-an-implementation-prefix"),
            pytest.param("system\n", [NOT_ONE_LINE], id="row-7-system"),
            pytest.param("3.13.2 # pin\n", [NOT_ONE_LINE], id="row-7a-a-trailing-comment"),
            pytest.param(b"\xff\xfe3.13.2\n", [NOT_ONE_LINE], id="row-7b-bytes-that-are-not-utf-8"),
            pytest.param("", [NOT_ONE_LINE], id="row-8-an-empty-file"),
            pytest.param("# only a comment\n", [NOT_ONE_LINE], id="row-9-a-comment-only-file"),
            pytest.param("3.12.1\n3.12.2\n", [NOT_ONE_LINE], id="row-10-two-version-lines"),
        ],
    )
    def test_the_root_python_version_is_one_exact_pin(self, version: str | bytes, expected: list[str]) -> None:
        """A root `.python-version` passes with one `X.Y.Z` line and a comment; any other content fails.

        Args:
            version: The file's content.
            expected: The problem lines.
        """
        found = self.problems({".python-version": version})

        assert found == expected, f"problems were {found}, expected {expected}"

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param({".python-version": None}, [NO_ROOT_FILE], id="row-11-no-file"),
            pytest.param(
                {".python-version": None, "app/.python-version": VALID},
                [NO_ROOT_FILE, "app/.python-version: a .python-version below the root"],
                id="row-12-only-below-the-root",
            ),
            pytest.param(
                {"app/.python-version": VALID},
                ["app/.python-version: a .python-version below the root"],
                id="row-13-a-second-below-the-root",
            ),
        ],
    )
    def test_the_pin_is_one_file_at_the_root(self, files: dict[str, str | None], expected: list[str]) -> None:
        """No root file, a file only below the root, and a second file below the root each fail, naming the file.

        Args:
            files: The files seeded over the valid repository.
            expected: The problem lines.
        """
        found = self.problems(files)

        assert found == sorted(expected), f"problems were {found}, expected {sorted(expected)}"

    @pytest.mark.parametrize(
        ("tools", "expected"),
        [
            pytest.param(
                '[tools]\n"core:python" = "3.13.2"\n', ["mise.toml: core:python 3.13.2: a second pin"], id="row-14"
            ),
            pytest.param('[tools]\nnode = "24.22.3"\n', [], id="row-15-no-interpreter"),
        ],
    )
    def test_a_mise_file_pinning_the_interpreter_is_a_second_pin(self, tools: str, expected: list[str]) -> None:
        """A mise `[tools]` table naming the interpreter fails, even at the same version; one naming none passes.

        Args:
            tools: The mise file's content.
            expected: The problem lines.
        """
        found = self.problems({"mise.toml": tools})

        assert found == expected, f"problems were {found}, expected {expected}"

    @pytest.mark.parametrize(
        ("first_line", "expected"),
        [
            pytest.param(
                "#!/usr/bin/python3",
                ["bin/tool: first line is not #!/usr/bin/env followed by a space: #!/usr/bin/python3"],
                id="row-1-a-path-to-the-interpreter",
            ),
            pytest.param(
                "#!python3",
                ["bin/tool: first line is not #!/usr/bin/env followed by a space: #!python3"],
                id="row-2-the-bare-interpreter",
            ),
            pytest.param(
                "#!/usr/bin/env\tpython3",
                ["bin/tool: first line is not #!/usr/bin/env followed by a space: #!/usr/bin/env\tpython3"],
                id="row-3-env-and-a-tab",
            ),
            pytest.param("#!/usr/bin/env python3", [], id="row-4-env-python3"),
            pytest.param("#!/usr/bin/env -S uv run --script", [], id="row-5-env-uv-script"),
        ],
    )
    def test_a_python_script_starts_with_env_and_one_space(self, first_line: str, expected: list[str]) -> None:
        """A tracked Python script whose first line is not `#!/usr/bin/env ` fails, naming the file and the line.

        Args:
            first_line: The script's first line.
            expected: The problem lines.
        """
        found = self.problems({"bin/tool": f"{first_line}\n"})

        assert found == expected, f"problems were {found}, expected {expected}"

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param(
                {"runtime.txt": "python-3.12.1\n"},
                ["runtime.txt: runtime.txt python-3.12.1: a second pin"],
                id="another-managers-file",
            ),
            pytest.param(
                {"Dockerfile": "FROM python:3.13\n"}, ["Dockerfile: python 3.13: a second pin"], id="a-from-image"
            ),
        ],
    )
    def test_a_pin_of_another_reader_is_a_second_pin_naming_its_file(
        self, files: dict[str, str], expected: list[str]
    ) -> None:
        """A `runtime.txt` and a `FROM python:3.13` each fail, naming the file, the name and the value.

        Args:
            files: The files seeded over the valid repository.
            expected: The problem lines.
        """
        found = self.problems(files)

        assert found == expected, f"problems were {found}, expected {expected}"

    @pytest.mark.parametrize(
        ("action", "key", "value"),
        [
            pytest.param("actions/setup-python@v5", "python-version", "3.12", id="setup-python-version"),
            pytest.param("actions/setup-python@v5", "python-version-file", ".python-version", id="setup-python-file"),
            pytest.param("astral-sh/setup-uv@v5", "python-version", "3.12", id="setup-uv-version"),
        ],
    )
    def test_a_setup_step_selecting_the_interpreter_is_a_second_pin_naming_its_file_and_key(
        self, action: str, key: str, value: str
    ) -> None:
        """Each action and input key `python` reads fails, naming the workflow file, the key and the value.

        Args:
            action: The step's `uses`.
            key: The input key.
            value: The input's value.
        """
        path = ".github/workflows/a.yml"

        found = self.problems({path: setup_step(action, **{key: value})})

        assert found == [f"{path}: {key} {value}: a second pin"], f"problems were {found}"
