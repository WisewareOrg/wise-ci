"""Specifies `layout`: the Go file set, each module with the files whose nearest module it is, and the orphans."""

from pathlib import Path

import pytest

from wise_ci._testing.repo import FixtureRepo, Untracked
from wise_ci.go import modules

MODULE = "module example.com/m\n\ngo 1.26\n"
SOURCE = "package m\n"


class TestLayout:
    """`layout(root)` over a committed fixture repository holding the files a case writes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the committed fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    def test_one_module_at_the_root_holds_every_go_file_beneath_its_go_mod_and_its_directory_is_a_dot(self) -> None:
        """A root `go.mod` and two Go files, one in a subdirectory, make one module of both files and no orphan."""
        self.repo.seed({"go.mod": MODULE, "a.go": SOURCE, "b/c.go": SOURCE})

        found = modules.layout(self.repo.root)

        files = ("a.go", "b/c.go")
        assert found == modules.Layout(files, (modules.Module(".", files),), ()), f"layout was {found!r}"

    def test_a_go_file_belongs_to_the_nearest_module_above_it(self) -> None:
        """A nested `go.mod` takes its own files out of the outer module."""
        self.repo.seed(
            {
                "gosrc/go.mod": MODULE,
                "gosrc/a.go": SOURCE,
                "gosrc/sub/go.mod": MODULE,
                "gosrc/sub/b.go": SOURCE,
            }
        )

        found = modules.layout(self.repo.root)

        assert found == modules.Layout(
            ("gosrc/a.go", "gosrc/sub/b.go"),
            (modules.Module("gosrc", ("gosrc/a.go",)), modules.Module("gosrc/sub", ("gosrc/sub/b.go",))),
            (),
        ), f"layout was {found!r}"

    def test_a_go_file_under_no_module_is_an_orphan_and_still_in_the_file_set(self) -> None:
        """A file with no `go.mod` above it is listed as an orphan, and the file set holds it."""
        self.repo.seed({"gosrc/go.mod": MODULE, "gosrc/a.go": SOURCE, "loose/o.go": SOURCE})

        found = modules.layout(self.repo.root)

        assert found == modules.Layout(
            ("gosrc/a.go", "loose/o.go"), (modules.Module("gosrc", ("gosrc/a.go",)),), ("loose/o.go",)
        ), f"layout was {found!r}"

    def test_an_untracked_go_file_is_in_no_part_of_the_layout(self) -> None:
        """Only tracked files are read: an untracked `.go` beside the module is in none of the three fields."""
        self.repo.seed({"gosrc/go.mod": MODULE, "gosrc/a.go": SOURCE, "gosrc/u.go": Untracked(SOURCE)})

        found = modules.layout(self.repo.root)

        assert found == modules.Layout(("gosrc/a.go",), (modules.Module("gosrc", ("gosrc/a.go",)),), ()), (
            f"layout was {found!r}"
        )

    def test_a_go_mod_with_no_go_file_is_a_module_with_no_files(self) -> None:
        """A `tool`-directive module holds no Go file, and it is still a module."""
        self.repo.seed({"tools/go.mod": MODULE})

        found = modules.layout(self.repo.root)

        assert found == modules.Layout((), (modules.Module("tools", ()),), ()), f"layout was {found!r}"
