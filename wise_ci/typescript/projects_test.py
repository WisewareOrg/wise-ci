"""Specifies the TypeScript file set, its projects and each project's own `npm ci`."""

import json
import re
import shutil
from pathlib import Path

import pytest
from wise_ci.typescript.projects import Project

from wise_ci._testing.repo import FixtureRepo, Untracked
from wise_ci.typescript import projects

PACKAGE = '{"name": "p", "version": "0.0.0", "private": true}\n'
TSCONFIG = "{}\n"
MODULE = "export const a = 1;\n"
EMPTY_LOCK = json.dumps(
    {
        "name": "p",
        "version": "0.0.0",
        "lockfileVersion": 3,
        "requires": True,
        "packages": {"": {"name": "p", "version": "0.0.0"}},
    }
)


class TestLayout:
    """`layout` over a committed fixture repository holding the files a case writes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the committed fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    def test_a_project_is_the_directory_of_the_nearest_package_json_holding_a_tsconfig(self) -> None:
        """Each file of the set, whatever its suffix, belongs to the project of the `package.json` and `tsconfig.json` above it."""
        files = ("a/c.cts", "a/m.mts", "a/s.svelte", "a/t.ts")
        self.repo.seed({"a/package.json": PACKAGE, "a/tsconfig.json": TSCONFIG, "a/notes.txt": "x\n"})
        self.repo.seed({path: MODULE for path in files})

        found = projects.layout(self.repo.root)

        assert found.projects == (Project("a", files),), f"projects were {found.projects!r}"
        assert found.files == files, f"files were {found.files!r}"
        assert found.orphans == (), f"orphans were {found.orphans!r}"

    def test_a_file_belongs_to_the_nearer_of_two_nested_projects(self) -> None:
        """A file under a nested project is that project's, and one beside the outer `package.json` is the outer's."""
        self.repo.seed(
            {
                "package.json": PACKAGE,
                "tsconfig.json": TSCONFIG,
                "outer.ts": MODULE,
                "web/package.json": PACKAGE,
                "web/tsconfig.json": TSCONFIG,
                "web/inner.ts": MODULE,
            }
        )

        found = projects.layout(self.repo.root)

        assert found.projects == (Project(".", ("outer.ts",)), Project("web", ("web/inner.ts",))), (
            f"projects were {found.projects!r}"
        )

    def test_a_file_under_no_package_json_is_an_orphan(self) -> None:
        """A file with no `package.json` above it is in no project."""
        self.repo.seed({"loose.ts": MODULE})

        found = projects.layout(self.repo.root)

        assert found.orphans == ("loose.ts",), f"orphans were {found.orphans!r}"
        assert found.projects == (), f"projects were {found.projects!r}"

    def test_an_untracked_file_is_left_out(self) -> None:
        """A `.ts` file outside the index is in neither the file set nor a project."""
        self.repo.seed(
            {
                "a/package.json": PACKAGE,
                "a/tsconfig.json": TSCONFIG,
                "a/tracked.ts": MODULE,
                "a/loose.ts": Untracked(MODULE),
            }
        )

        found = projects.layout(self.repo.root)

        assert found.files == ("a/tracked.ts",), f"files were {found.files!r}"

    def test_a_declaration_file_is_in_the_set_and_its_project(self) -> None:
        """A `.d.ts` file is a file of the set, and of the project above it."""
        self.repo.seed({"a/package.json": PACKAGE, "a/tsconfig.json": TSCONFIG, "a/types.d.ts": "export type T = 1;\n"})

        found = projects.layout(self.repo.root)

        assert found.files == ("a/types.d.ts",), f"files were {found.files!r}"
        assert found.projects == (Project("a", ("a/types.d.ts",)),), f"projects were {found.projects!r}"

    def test_a_nearer_package_json_with_no_tsconfig_makes_the_file_an_orphan(self) -> None:
        """The search ends at the nearest `package.json`: a project further up does not take the file."""
        self.repo.seed(
            {
                "package.json": PACKAGE,
                "tsconfig.json": TSCONFIG,
                "web/package.json": PACKAGE,
                "web/inner.ts": MODULE,
            }
        )

        found = projects.layout(self.repo.root)

        assert found.orphans == ("web/inner.ts",), f"orphans were {found.orphans!r}"
        assert found.projects == (), f"projects were {found.projects!r}"


class TestInstall:
    """`install` runs the project's own `npm ci` from its directory, under the runner's environment without secrets."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]) -> None:
        """Make a root holding a project `p`, the working directory, with a home whose npm is offline.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the install prints and what npm writes.
        """
        assert shutil.which("npm") is not None, "the repository's own npm is not on PATH"
        self.root = tmp_path / "root"
        self.directory = self.root / "p"
        self.directory.mkdir(parents=True)
        home = tmp_path / "home"
        home.mkdir()
        (home / ".npmrc").write_text("offline=true\n")
        monkeypatch.setenv("HOME", str(home))
        monkeypatch.chdir(self.root)
        self.monkeypatch = monkeypatch
        self.capfd = capfd
        self.project = Project("p", ())

    def write(self, package: str = PACKAGE, lock: str | None = EMPTY_LOCK) -> None:
        """Write the project's `package.json` and, when given, its `package-lock.json`.

        Args:
            package: The `package.json` text.
            lock: The `package-lock.json` text, none for no lock.
        """
        (self.directory / "package.json").write_text(package)
        if lock is not None:
            (self.directory / "package-lock.json").write_text(lock)

    def test_a_current_lock_is_installed(self) -> None:
        """A lock matching its `package.json` installs, and the install says so."""
        self.write()

        installed = projects.install(self.project)

        assert installed is True, f"install was {installed!r}"

    def test_no_npm_on_the_path_is_not_judged_and_says_so(self) -> None:
        """With no `npm` on `PATH` the install is false and prints its line, whole."""
        self.write()
        self.monkeypatch.setenv("PATH", str(self.root))

        installed = projects.install(self.project)

        assert installed is False, f"install was {installed!r}"
        assert "not judged: npm is not on PATH" in self.capfd.readouterr().out.splitlines()

    def test_a_failing_npm_ci_is_not_judged_below_npms_output(self) -> None:
        """A project with no lock cannot be installed: false, npm's own text, then the exit line last."""
        self.write(lock=None)

        installed = projects.install(self.project)

        printed = [line for line in self.capfd.readouterr().out.splitlines() if line]
        assert installed is False, f"install was {installed!r}"
        assert re.fullmatch(r"not judged: npm ci exited [1-9][0-9]*", printed[-1] if printed else ""), (
            f"printed {printed}"
        )

    def test_a_postinstall_script_runs(self) -> None:
        """Install scripts are on, as the repository's own install runs them."""
        scripts = {"postinstall": "node -e \"require('fs').writeFileSync('ran.txt', 'yes')\""}
        self.write(json.dumps({"name": "p", "version": "0.0.0", "private": True, "scripts": scripts}))

        projects.install(self.project)

        assert (self.directory / "ran.txt").exists(), "the postinstall script did not run"

    def test_the_install_sees_no_github_token(self) -> None:
        """A `GITHUB_TOKEN` in the caller's environment does not reach npm's scripts."""
        scripts = {
            "postinstall": "node -e \"require('fs').writeFileSync('token.txt', process.env.GITHUB_TOKEN ?? 'unset')\""
        }
        self.write(json.dumps({"name": "p", "version": "0.0.0", "private": True, "scripts": scripts}))
        self.monkeypatch.setenv("GITHUB_TOKEN", "ghp_kept_out")

        projects.install(self.project)

        seen = (self.directory / "token.txt").read_text()
        assert seen == "unset", f"the script saw GITHUB_TOKEN as {seen!r}"
