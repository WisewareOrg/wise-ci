"""Specifies which tracked files `file_set` calls shell, and which dialect `dialect` reads each as."""

from pathlib import Path
from typing import Literal

import pytest

from wise_ci._shebang import Shebang
from wise_ci._testing.repo import FixtureRepo, Untracked
from wise_ci.shell import file_set

Dialect = Literal["bash", "sh"] | None


class TestFileSet:
    """`file_set(root)` over a committed fixture repository holding one file a case writes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the committed fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    @pytest.mark.parametrize("name", ["bin/run.sh", "bin/run.bash", "tests/run.bats"])
    def test_a_tracked_file_with_a_shell_suffix_is_in_the_set_whatever_its_content(self, name: str) -> None:
        """A tracked `.sh`, `.bash` or `.bats` file is in the set though its text holds no shebang.

        Args:
            name: The file's path.
        """
        self.repo.seed({name: "echo 1\n"})

        found = file_set.file_set(self.repo.root)

        assert name in found, f"{name} was absent from {found}"

    @pytest.mark.parametrize("interpreter", ["bash", "sh", "dash", "ash", "ksh", "zsh", "fish", "csh", "tcsh", "mksh"])
    def test_a_tracked_file_with_no_suffix_and_a_shell_shebang_is_in_the_set(self, interpreter: str) -> None:
        """Every shell the set names is found by its shebang, so `interpreter` can judge every shell script.

        Args:
            interpreter: The shell the shebang names.
        """
        self.repo.seed({"bin/tool": f"#!/usr/bin/env {interpreter}\necho 1\n"})

        found = file_set.file_set(self.repo.root)

        assert "bin/tool" in found, f"bin/tool with a {interpreter} shebang was absent from {found}"

    @pytest.mark.parametrize(
        ("files", "left_out"),
        [
            pytest.param({"bin/tool": "#!/usr/bin/env python3\nprint(1)\n"}, "bin/tool", id="a-python-shebang"),
            pytest.param({"bin/run.sh": Untracked("echo 1\n")}, "bin/run.sh", id="an-untracked-sh-file"),
            pytest.param({"bin/x.py": "#!/usr/bin/env bash\necho 1\n"}, "bin/x.py", id="a-py-file-with-a-bash-shebang"),
            pytest.param(
                {".github/workflows/ci.yml": "name: ci\non: push\njobs: {}\n"},
                ".github/workflows/ci.yml",
                id="a-workflow-file",
            ),
        ],
    )
    def test_a_file_that_is_not_shell_is_left_out_of_the_set(
        self, files: dict[str, str | Untracked], left_out: str
    ) -> None:
        """A Python shebang, an untracked file, a `.py` file with a bash shebang and a workflow are not shell files.

        Args:
            files: The files to write.
            left_out: The path that must not be in the set.
        """
        self.repo.seed(files)

        found = file_set.file_set(self.repo.root)

        assert left_out not in found, f"{left_out} was present in {found}"


class TestDialect:
    """`dialect(path, shebang, text)`: the directive, else the shebang, else the suffix."""

    @pytest.mark.parametrize(
        ("path", "interpreter", "directive", "expected"),
        [
            pytest.param("bin/tool", "bash", "# shellcheck shell=sh", "sh", id="a-sh-directive-over-a-bash-shebang"),
            pytest.param("bin/tool", "sh", "# shellcheck shell=bash", "bash", id="a-bash-directive-over-an-sh-shebang"),
        ],
    )
    def test_a_shellcheck_shell_directive_decides_over_the_shebang(
        self, path: str, interpreter: str, directive: str, expected: Dialect
    ) -> None:
        """The `# shellcheck shell=` directive in the text names the dialect, whatever the shebang says.

        Args:
            path: The file's path.
            interpreter: The shebang's interpreter.
            directive: The directive line.
            expected: The dialect.
        """
        shebang = Shebang(interpreter, (), f"#!/usr/bin/env {interpreter}")

        found = file_set.dialect(path, shebang, f"#!/usr/bin/env {interpreter}\n{directive}\necho 1\n")

        assert found == expected, f"dialect was {found!r}, expected {expected!r}"

    @pytest.mark.parametrize(
        ("interpreter", "expected"),
        [
            pytest.param("bash", "bash", id="bash"),
            pytest.param("ksh", "bash", id="ksh"),
            pytest.param("sh", "sh", id="sh"),
            pytest.param("dash", "sh", id="dash"),
            pytest.param("ash", "sh", id="ash"),
            pytest.param("zsh", None, id="zsh"),
            pytest.param("fish", None, id="fish"),
            pytest.param("csh", None, id="csh"),
            pytest.param("tcsh", None, id="tcsh"),
            pytest.param("mksh", None, id="mksh"),
        ],
    )
    def test_a_shebang_decides_the_dialect_when_the_text_holds_no_directive(
        self, interpreter: str, expected: Dialect
    ) -> None:
        """A shell no pinned tool reads has no dialect; the others read as bash or sh.

        Args:
            interpreter: The shebang's interpreter.
            expected: The dialect.
        """
        shebang = Shebang(interpreter, (), f"#!/usr/bin/env {interpreter}")

        found = file_set.dialect("bin/tool", shebang, "echo 1\n")

        assert found == expected, f"dialect was {found!r}, expected {expected!r}"

    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            pytest.param("x.bash", "bash", id="bash-suffix"),
            pytest.param("x.bats", "bash", id="bats-suffix"),
            pytest.param("x.sh", "sh", id="sh-suffix"),
            pytest.param("x.py", None, id="a-suffix-outside-the-table"),
        ],
    )
    def test_the_suffix_decides_the_dialect_when_there_is_neither_directive_nor_shebang(
        self, path: str, expected: Dialect
    ) -> None:
        """A `.bash` or `.bats` file reads as bash and a `.sh` file as sh.

        Args:
            path: The file's path.
            expected: The dialect.
        """
        found = file_set.dialect(path, None, "echo 1\n")

        assert found == expected, f"dialect was {found!r}, expected {expected!r}"
