"""Shared consumer shapes: one row every coverage check carries, written once; never shipped.

Each shape is an abstract test class whose name does not begin `Test`, so pytest collects it only where a consumer's
`TestWiring` inherits it. A consumer names `CHECK` and its `build_valid`, and for `JunitWiring` the part that reads the
report and the one arrange step that leaves it unparseable. Each expected line is written from the design's words.
"""

import importlib
import tomllib
from collections.abc import Callable
from pathlib import Path

import pytest

from wise_ci import _runner, _testing
from wise_ci._testing.repo import FixtureRepo, render_toml
from wise_ci.go import environment

CONFIG_FILE = "wise-ci.toml"
NOT_READ_LINE = "not judged: the JUnit report is missing, does not parse or holds no test case"
GO_TOOLS = frozenset({"go", "golangci-lint", "govulncheck"})
NO_SYSTEM_LINE = "not judged: wise-ci.toml states no [tests] system, which this check requires (README § Versioning)"


class Wiring:
    """The valid repository of one check, committed, which each shape's row then changes and launches.

    Attributes:
        CHECK: The check's name.
        build_valid: The check's builder of its valid repository.
    """

    CHECK: str
    build_valid: Callable[[FixtureRepo], None]

    @pytest.fixture(autouse=True)
    def wiring_setup(self, tmp_path: Path) -> None:
        """Build and commit the check's valid repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "wiring")
        type(self).build_valid(self.repo)
        self.repo.commit()

    def rewrite_tests_table(self, **keys: list[str]) -> None:
        """Write `wise-ci.toml` again with the given keys set in its `[tests]` table, every other key kept.

        Args:
            **keys: Each `[tests]` key and its list of strings.
        """
        tables = tomllib.loads((self.repo.root / CONFIG_FILE).read_text(encoding="utf-8"))
        tables["tests"] = {**tables.get("tests", {}), **keys}
        self.repo.write(CONFIG_FILE, render_toml(tables))

    def drop_tests_keys(self, *names: str) -> None:
        """Write `wise-ci.toml` again without the given keys of its `[tests]` table, every other key kept.

        Args:
            *names: The `[tests]` keys to drop.
        """
        tables = tomllib.loads((self.repo.root / CONFIG_FILE).read_text(encoding="utf-8"))
        tables["tests"] = {key: value for key, value in tables.get("tests", {}).items() if key not in names}
        self.repo.write(CONFIG_FILE, render_toml(tables))


class ConfigWiring(Wiring):
    """An invalid `wise-ci.toml` makes the check not judged, with `load`'s line on standard error and no part run."""

    def test_a_wise_ci_toml_that_does_not_parse_is_not_judged_and_no_part_runs(self) -> None:
        """The check ends not judged with one line on standard error under its own name, and prints no part."""
        self.repo.write(CONFIG_FILE, "[tests\n")

        run = self.repo.launch(self.CHECK)

        line = f"{self.CHECK}: wise-ci.toml is not valid; its row in the table names the cause"
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; stderr:\n{run.stderr}"
        assert line in run.stderr.splitlines(), f"standard error was {run.stderr!r}, expected the line {line!r}"
        assert _testing.sections(run.output, self.CHECK) == {}, f"a part ran; output:\n{run.output}"


class MiseWiring(Wiring):
    """With `mise` off the `PATH`, the check is not judged, its first line on standard error naming the cause."""

    def test_no_mise_on_the_path_is_not_judged_naming_the_check_and_the_cause(self, tmp_path: Path) -> None:
        """Run over a `PATH` holding `git` and no `mise`: not judged, the first error line whole.

        Args:
            tmp_path: The case's temporary directory.
        """
        path = _testing.isolated_path(tmp_path / "git-only", ["git"])

        run = self.repo.launch(self.CHECK, PATH=path)

        lines = run.stderr.splitlines()
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[:1] == [f"{self.CHECK}: mise is not on PATH"], f"standard error was {run.stderr!r}"


class ToolchainWiring(Wiring):
    """A root `mise.toml` that is not TOML makes the toolchain part not judged, and every other part still prints.

    Attributes:
        PARTS: The check's parts, in the order its output prints them.
        PRINTED: The sections the run prints, in order, where the check stops early; none for every part.
    """

    PARTS: tuple[str, ...]
    PRINTED: tuple[str, ...] | None = None

    def test_a_mise_file_that_cannot_be_read_makes_the_toolchain_part_not_judged_and_the_others_still_run(self) -> None:
        """A tracked mise file that is not TOML leaves the toolchain section one not-judged line, every part printed."""
        self.repo.write("mise.toml", "[tools\n")

        run = self.repo.launch(self.CHECK)

        found = _testing.sections(run.output, self.CHECK)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged'; output:\n{run.output}"
        assert found["toolchain"].strip() == "not judged: mise.toml: does not parse", (
            f"toolchain: {found['toolchain']!r}"
        )
        expected = list(self.PARTS if self.PRINTED is None else self.PRINTED)
        assert list(found) == expected, f"sections were {list(found)!r}, expected {expected!r}"

    def test_a_recipe_shfmt_cannot_parse_makes_the_toolchain_part_not_judged_naming_the_recipe(self) -> None:
        """A tracked recipe holding a stray `fi` leaves the toolchain section one not-judged line naming its first line."""
        self.repo.write("justfile", "build:\n    echo a\n    fi\n")

        run = self.repo.launch(self.CHECK)

        found = _testing.sections(run.output, self.CHECK)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged'; output:\n{run.output}"
        assert found.get("toolchain", "").strip() == "not judged: justfile:2: does not parse", (
            f"toolchain: {found.get('toolchain')!r}; output:\n{run.output}\n{run.stderr}"
        )


class JunitWiring(Wiring):
    """A report that does not parse makes the part reading it not judged.

    Attributes:
        JUNIT_PART: The part that reads the report.
    """

    JUNIT_PART: str

    def unparseable_report(self) -> None:
        """Arrange the one run whose report holds text that is not XML; the consumer states how."""
        raise NotImplementedError

    def test_a_report_that_does_not_parse_makes_the_part_reading_it_not_judged(self) -> None:
        """The check ends not judged, with the not-read line whole in the section of the part that reads the report."""
        self.unparseable_report()

        run = self.repo.launch(self.CHECK)

        section = _testing.sections(run.output, self.CHECK).get(self.JUNIT_PART, "")
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}"
        assert NOT_READ_LINE in section.splitlines(), f"{self.JUNIT_PART}'s section was {section!r}"


class AbsentLocation(Wiring):
    """A stated system location that does not exist fails `locations`, and no later part runs."""

    def test_an_absent_system_location_fails_locations_naming_it_and_stops_the_check(self) -> None:
        """`locations` fails naming `absent`, and it is the only part printed."""
        self.rewrite_tests_table(system=["absent"])

        run = self.repo.launch(self.CHECK)

        found = _testing.sections(run.output, self.CHECK)
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}"
        assert "absent" in found.get("locations", ""), f"locations' section was {found.get('locations')!r}"
        assert list(found) == ["locations"], f"parts printed were {list(found)!r}, expected only locations"

    def test_a_system_location_outside_the_repository_is_not_judged_naming_it_and_stops_the_check(self) -> None:
        """`locations` is not judged naming `../outside`, and it is the only part printed."""
        self.rewrite_tests_table(system=["../outside"])

        run = self.repo.launch(self.CHECK)

        found = _testing.sections(run.output, self.CHECK)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}"
        assert "../outside" in found.get("locations", ""), f"locations' section was {found.get('locations')!r}"
        assert list(found) == ["locations"], f"parts printed were {list(found)!r}, expected only locations"


class CoverageKeys(Wiring):
    """Without `[tests] system` the check is not judged, in one line; a stale product location fails `locations`."""

    def assert_only_the_no_system_line(self) -> None:
        """Launch the check and assert it ended not judged with `locations` holding exactly the no-system line."""
        run = self.repo.launch(self.CHECK)

        found = _testing.sections(run.output, self.CHECK)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}"
        assert found.get("locations", "").strip("\n").splitlines() == [NO_SYSTEM_LINE], (
            f"locations' section was {found!r}"
        )
        assert list(found) == ["locations"], f"parts printed were {list(found)!r}, expected only locations"

    def test_no_system_key_is_not_judged_naming_it(self) -> None:
        """With no `[tests] system` the check is not judged, and `locations` holds exactly the no-system line."""
        self.drop_tests_keys("system")

        self.assert_only_the_no_system_line()

    def test_no_wise_ci_toml_is_not_judged_naming_it(self) -> None:
        """With no `wise-ci.toml` the check is not judged, and `locations` holds exactly the same line."""
        self.repo.remove(CONFIG_FILE)

        self.assert_only_the_no_system_line()

    def test_an_absent_product_location_fails_locations_naming_it_and_stops_the_check(self) -> None:
        """`[tests] product-code = ["absent"]` fails `locations` naming `absent`, and no later part is printed."""
        self.rewrite_tests_table(**{"product-code": ["absent"]})

        run = self.repo.launch(self.CHECK)

        found = _testing.sections(run.output, self.CHECK)
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}"
        assert "absent" in found.get("locations", ""), f"locations' section was {found.get('locations')!r}"
        assert list(found) == ["locations"], f"parts printed were {list(found)!r}, expected only locations"


class UntouchedTree(Wiring):
    """A run leaves the repository as it found it: no cache, data file or report is written into it."""

    def test_a_run_changes_nothing_in_the_tree(self) -> None:
        """`git status --porcelain --ignored` is the same before and after the check ran."""
        before = self.repo.run("git", "status", "--porcelain", "--ignored")

        self.repo.launch(self.CHECK)

        after = self.repo.run("git", "status", "--porcelain", "--ignored")
        assert after == before, f"the run changed the tree:\n{before}\n--->\n{after}"


class NothingToJudge:
    """A repository holding only a README is nothing to judge: exit 0, no part section and the check's one line.

    Attributes:
        CHECK: The check's name.
        NOTHING_LINE: The one line the check prints on standard output, or None when it prints nothing.
    """

    CHECK: str
    NOTHING_LINE: str | None

    @pytest.fixture(autouse=True)
    def nothing_setup(self, tmp_path: Path) -> None:
        """Build and commit a repository holding only a `README.md`.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.bare = FixtureRepo(tmp_path / "bare" / "repo")
        self.bare.write("README.md", "# A repository with nothing for the check to judge\n")
        self.bare.commit()

    def test_a_repository_with_nothing_for_the_check_is_nothing_to_judge(self) -> None:
        """The check ends `nothing to judge`, printing no part and exactly its one line, or nothing."""
        run = self.bare.launch(self.CHECK)

        assert run.verdict == "nothing to judge", f"verdict was {run.verdict!r}; output:\n{run.output}"
        expected = "" if self.NOTHING_LINE is None else f"{self.NOTHING_LINE}\n"
        assert run.output == expected, f"standard output was {run.output!r}, expected {expected!r}"


class AuditRecordWiring:
    """A record of the check's ecosystem in a repository with no lock of it is stale, so the check fails naming it.

    Attributes:
        CHECK: The check's name.
        ECOSYSTEM: The ecosystem as the file spells it.
    """

    CHECK: str
    ECOSYSTEM: str

    @pytest.fixture(autouse=True)
    def records_setup(self, tmp_path: Path) -> None:
        """Build and commit a repository holding a README and one `[[audit.not-exploitable]]` record.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.records = FixtureRepo(tmp_path / "records" / "repo")
        self.records.write("README.md", "# A repository with no lock of the ecosystem\n")
        self.records.write(
            CONFIG_FILE,
            "[[audit.not-exploitable]]\n"
            f'ecosystem = "{self.ECOSYSTEM}"\n'
            'id = "GHSA-xvch-5gv4-984h"\n'
            'package = "example"\n'
            'reason = "The vulnerable parser is reached only with trusted input from the build."\n',
        )
        self.records.commit()

    def test_a_record_with_no_lock_of_its_ecosystem_fails_naming_the_record_as_stale(self) -> None:
        """The check fails, and prints the record's stale line whole on standard output."""
        run = self.records.launch(self.CHECK)

        line = f"wise-ci.toml: {self.ECOSYSTEM} example GHSA-xvch-5gv4-984h: matches no finding; remove the entry"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert line in run.output.splitlines(), f"output was:\n{run.output}"


class IncompleteAuditWiring:
    """With a lock or module not audited, no record is judged stale: the check is not judged and prints no stale line.

    Attributes:
        CHECK: The check's name.
        ECOSYSTEM: The ecosystem as the file spells it.
    """

    CHECK: str
    ECOSYSTEM: str

    def unaudited(self, repo: FixtureRepo) -> None:
        """Arrange a repository with one lock or module audited and one that cannot be; the consumer states how.

        Args:
            repo: The repository to arrange.
        """
        raise NotImplementedError

    def test_a_record_naming_an_advisory_no_audited_lock_holds_is_not_called_stale(self, tmp_path: Path) -> None:
        """The check is not judged, and no line says the record matches no finding.

        Args:
            tmp_path: The case's temporary directory.
        """
        repo = FixtureRepo(tmp_path / "incomplete" / "repo")
        self.unaudited(repo)
        repo.write(
            CONFIG_FILE,
            "[[audit.not-exploitable]]\n"
            f'ecosystem = "{self.ECOSYSTEM}"\n'
            'id = "GHSA-xvch-5gv4-984h"\n'
            'package = "example"\n'
            'reason = "The vulnerable parser is reached only with trusted input from the build."\n',
        )
        repo.commit()

        run = repo.launch(self.CHECK)

        stale = [line for line in run.output.splitlines() if "matches no finding" in line]
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert stale == [], f"a record was called stale: {stale!r}"


class GoModule(Wiring):
    """Every Go child runs under the one Go environment; a module holding no Go file is not judged, naming it."""

    def test_every_go_child_of_the_valid_tree_runs_under_exactly_the_go_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Run the check in-process over the valid tree with each child recorded and passed through to the real call.

        Args:
            monkeypatch: The case's patcher.
        """
        monkeypatch.chdir(self.repo.root)
        _testing.set_environ(monkeypatch, self.repo.env)
        children = _testing.record_children(monkeypatch, run=True)

        verdict = importlib.import_module(f"{_runner.PACKAGE}.{self.CHECK}.check").main()

        expected = environment.child_env()
        go_children = [child for child in children if Path(child.args[0]).name in GO_TOOLS]
        assert verdict == _runner.Verdict.PASSED, f"verdict was {verdict!r}"
        assert go_children, f"no Go child was recorded among {[child.args[0] for child in children]!r}"
        wrong = [child.args for child in go_children if child.env != expected]
        assert wrong == [], f"these Go children ran under another environment: {wrong!r}"

    @pytest.mark.parametrize(
        ("module", "line"),
        [
            pytest.param("tools/go.mod", "tools/go.mod: module holds no Go file", id="a-nested-module"),
            pytest.param("go.mod", "go.mod: module holds no Go file", id="the-root-module"),
        ],
    )
    def test_a_module_holding_no_go_file_is_not_judged_naming_its_go_mod_and_no_part_runs(
        self, tmp_path: Path, module: str, line: str
    ) -> None:
        """A repository holding one `go.mod` and no Go file: not judged, one line on standard error, no part section.

        Args:
            tmp_path: The case's temporary directory.
            module: The `go.mod` the repository tracks.
            line: What follows the check's name on the one line printed.
        """
        bare = FixtureRepo(tmp_path / "tools-only" / "repo")
        bare.write(module, "module example.com/tools\n\ngo 1.26\n")
        bare.commit()

        run = bare.launch(self.CHECK)

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert run.stderr.splitlines() == [f"{self.CHECK}: {line}"], f"standard error was {run.stderr!r}"
        assert _testing.sections(run.output, self.CHECK) == {}, f"a part ran; output:\n{run.output}"
