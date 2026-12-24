"""Specifies `go_audit`: every Go module has a committed, current `go.sum`, and none holds an unrecorded advisory.

The parts run in the order `committed`, `current`, `advisories`, each under a `go_audit: <name>` header. A clean part
prints nothing. A module is named by its `go.mod`'s path. The modules the rows need are the proxy directory's
(`_testing/go_proxy/`, served as `GOPROXY=file://...`), and govulncheck's database is the session's snapshot
(`_testing/advisories/`).
"""

import stat
from pathlib import Path

import pytest

from wise_ci import _mise, _testing
from wise_ci._runner import Verdict
from wise_ci._testing import advisories, go_project, go_proxy, proxy, wiring
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.go_audit import check, fixtures

CHECK = "go_audit"
PARTS = ("committed", "current", "advisories")
CONFIG_FILE = "wise-ci.toml"
REASON = "The vulnerable parser is reached only with trusted input from the build."
MODULE = go_project.GO_MOD
DEPENDENCY = "example.com/dep v1.0.0"
USED_DEPENDENCY = (
    '// Package main uses the dependency.\npackage main\n\nimport "example.com/dep"\n\n// main greets.\nfunc main() {\n'
    '\t_ = dep.Greet("x")\n}\n'
)
UNUSED_DEPENDENCY = "// Package main uses nothing.\npackage main\n\n// main does nothing.\nfunc main() {}\n"


def section_lines(run: Run, part: str) -> list[str]:
    """Read one part's lines.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        The lines the part printed, none for a part that printed nothing or has no header.
    """
    return _testing.sections(run.output, CHECK).get(part, "").strip("\n").splitlines()


def record(vulnerability: advisories.Vulnerability, ecosystem: str = "Go") -> str:
    """Write the `wise-ci.toml` record of one advisory.

    Args:
        vulnerability: The advisory.
        ecosystem: The ecosystem the record names.

    Returns:
        The file's text.
    """
    return (
        "[[audit.not-exploitable]]\n"
        f'ecosystem = "{ecosystem}"\n'
        f'id = "{vulnerability.id}"\n'
        f'package = "{vulnerability.package}"\n'
        f'reason = "{REASON}"\n'
    )


class TestAudit:
    """`go_audit` over a repository of minimal Go modules, committed and launched through the runner's child."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the repository, empty but for its git.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")

    def module(self, directory: str, source: str, require: str = "", tracked_sum: bool | None = None) -> None:
        """Write a Go module of one `main` package, requiring the proxy directory's dependency when asked.

        Args:
            directory: The module's directory under the root.
            source: The text of the module's one Go file.
            require: The `require` the module holds, or empty for none.
            tracked_sum: Whether to write a tracked `go.sum` (True), an untracked one (False) or none (None).
        """
        prefix = f"{directory}/"
        text = f"module example.com/{directory.replace('/', '-')}\n\ngo {go_project.pin(go_project.GO_PIN)}\n"
        self.repo.write(f"{prefix}go.mod", text + (f"\nrequire {require}\n" if require else ""))
        self.repo.write(f"{prefix}main.go", source)
        sums = go_proxy.go_sum(go_proxy.DEPENDENCY)
        if tracked_sum is True:
            self.repo.write(f"{prefix}go.sum", sums)
        elif tracked_sum is False:
            self.repo.write(f"{prefix}go.sum", sums, tracked=False)

    def offline(self) -> None:
        """Point both spellings of `HTTPS_PROXY` at a local port nothing listens on, for every later call."""
        closed = f"http://127.0.0.1:{proxy.closed_port()}"
        self.repo.env["HTTPS_PROXY"] = closed
        self.repo.env["https_proxy"] = closed

    def launch(self, **env: str) -> Run:
        """Commit the repository and launch the check with the proxy directory as `GOPROXY`.

        Args:
            **env: Variables set over the repository's environment.

        Returns:
            The run.
        """
        self.repo.commit()
        return self.repo.launch(CHECK, **{"GOPROXY": go_proxy.URL, **env})

    def test_the_valid_module_passes_and_every_part_prints_nothing(self) -> None:
        """The shared module requires nothing, so every part is clean."""
        fixtures.build_valid(self.repo)
        go_project.assert_toolchain()

        run = self.launch()

        found = _testing.sections(run.output, CHECK)
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(found) == list(PARTS), f"parts printed were {list(found)!r}"
        assert all(not text.strip() for text in found.values()), f"a part printed:\n{run.output}"

    @pytest.mark.parametrize("tracked_sum", [None, False], ids=["no-go-sum", "an-untracked-go-sum"])
    def test_a_require_with_no_tracked_go_sum_fails_committed_naming_the_module_and_the_file_to_add(
        self, tracked_sum: bool | None
    ) -> None:
        """A module whose `go.mod` lists a `require` needs a tracked `go.sum` beside it.

        Args:
            tracked_sum: Whether the module's `go.sum` is absent (None) or untracked (False).
        """
        self.module("gosrc", UNUSED_DEPENDENCY, DEPENDENCY, tracked_sum)

        run = self.launch()

        assert section_lines(run, "committed") == ["gosrc/go.mod: gosrc/go.sum is not tracked"], (
            f"committed was {section_lines(run, 'committed')!r}"
        )

    def test_a_go_mod_that_go_cannot_read_is_not_judged_in_committed_naming_the_module(self) -> None:
        """`go mod edit -json` exits non-zero over it: the part prints the not-judged line and the tool's own text."""
        self.repo.write("broken/go.mod", "this is not a go.mod {\n")
        self.repo.write("broken/main.go", UNUSED_DEPENDENCY)

        run = self.launch()

        lines = section_lines(run, "committed")
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == "not judged: broken/go.mod: go mod edit exited 1", f"committed was {lines!r}"
        assert len(lines) >= 2, f"go's own text did not follow the line: {lines!r}"

    def test_an_unused_require_fails_current_with_the_diff_when_govulncheck_reaches_its_database(self) -> None:
        """`go mod tidy -diff` exits 1 and prints the removal; govulncheck reached its database, so the verdict is failed."""
        self.module("gosrc", UNUSED_DEPENDENCY, DEPENDENCY, True)

        run = self.launch()

        lines = section_lines(run, "current")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == "gosrc/go.mod: go mod tidy -diff exited 1", f"current was {lines!r}"
        assert len(lines) >= 2, f"the diff did not follow the line: {lines!r}"

    def test_a_proxy_that_cannot_be_reached_for_a_module_absent_from_the_cache_is_not_judged_never_failed(
        self,
    ) -> None:
        """The used dependency cannot be fetched: tidy exits 1, govulncheck exits 1, and nothing says `failed`."""
        self.module("gosrc", USED_DEPENDENCY, DEPENDENCY, True)
        closed = f"http://127.0.0.1:{proxy.closed_port()}"

        run = self.launch(GOPROXY=closed, GOMODCACHE=str(self.tmp_path / "empty-module-cache"))

        lines = section_lines(run, "current")
        expected = (
            "not judged: gosrc/go.mod: go mod tidy -diff exited 1 and govulncheck's database was not reached "
            "for this module"
        )
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == expected, f"current was {lines!r}"
        assert "gosrc/go.mod: go mod tidy -diff exited 1" not in run.output.splitlines(), (
            f"the output held the failed line:\n{run.output}"
        )

    def test_a_module_with_an_advisory_fails_advisories_naming_the_module_the_package_and_the_advisory(self) -> None:
        """The vulnerable function is called, so the unrecorded finding prints `<mod>: <package> <id>: not recorded`."""
        vulnerability = advisories.go_module(self.repo, "vuln")

        run = self.launch()

        line = f"vuln/go.mod: {vulnerability.package} {vulnerability.id}: not recorded"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_record_naming_the_package_the_id_and_a_reason_passes_and_the_finding_is_printed_as_skipped(self) -> None:
        """The recorded finding is skipped with its reason, printed on every run."""
        vulnerability = advisories.go_module(self.repo, "vuln")
        self.repo.write(CONFIG_FILE, record(vulnerability))

        run = self.launch()

        line = f"vuln/go.mod: {vulnerability.package} {vulnerability.id}: recorded, skipped: {REASON}"
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_an_advisory_recorded_for_one_module_passes_beside_a_clean_module(self) -> None:
        """One `match` runs over every module, so the record is used by the module holding the finding."""
        vulnerability = advisories.go_module(self.repo, "vuln")
        self.module("clean", UNUSED_DEPENDENCY)
        self.repo.write(CONFIG_FILE, record(vulnerability))

        run = self.launch()

        line = f"vuln/go.mod: {vulnerability.package} {vulnerability.id}: recorded, skipped: {REASON}"
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_pypi_record_of_the_same_advisory_does_not_record_the_finding_and_is_not_called_stale(self) -> None:
        """A record of another ecosystem is this check's neither: the finding stays `not recorded`."""
        vulnerability = advisories.go_module(self.repo, "vuln")
        self.repo.write(CONFIG_FILE, record(vulnerability, "PyPI"))

        run = self.launch()

        line = f"vuln/go.mod: {vulnerability.package} {vulnerability.id}: not recorded"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_pypi_record_beside_a_clean_module_passes(self) -> None:
        """A record of another ecosystem is never stale here, so a clean module with one still passes."""
        fixtures.build_valid(self.repo)
        vulnerability = advisories.Vulnerability(
            advisories.GO_PACKAGE, advisories.GO_VERSION, advisories.GO_ADVISORY, frozenset()
        )
        self.repo.write(CONFIG_FILE, record(vulnerability, "PyPI"))

        run = self.launch()

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_clean_module_is_not_judged_in_advisories_with_the_network_shut(self) -> None:
        """Without a network govulncheck cannot reach its database: the not-judged line names the module and the status, then its text."""
        fixtures.build_valid(self.repo)
        self.offline()

        run = self.launch()

        lines = section_lines(run, "advisories")
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == f"not judged: {MODULE}: govulncheck exited 1", f"advisories was {lines!r}"
        assert len(lines) >= 2, f"govulncheck's own text did not follow the line: {lines!r}"


class TestNoConfigObject:
    """A govulncheck that exits 0 and prints no `config` object is not judged, never read as no findings."""

    def test_a_stream_with_no_config_object_is_not_judged_naming_the_module(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        """The pinned govulncheck is replaced by a mock that exits 0 and prints nothing.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capsys: Captures what the check prints.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        go_project.assert_toolchain()
        repo.commit()
        mock = tmp_path / "govulncheck"
        mock.write_text("#!/bin/sh\nexit 0\n")
        mock.chmod(mock.stat().st_mode | stat.S_IXUSR)
        real = _mise.executable

        def executable(check_name: str, *, tool: str, binary: str) -> Path:
            """Answer the mock for govulncheck and the real executable for every other tool.

            Args:
                check_name: The check asking.
                tool: The tool's key.
                binary: The executable's name.

            Returns:
                The executable's path.
            """
            return mock if binary == "govulncheck" else real(check_name, tool=tool, binary=binary)

        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        monkeypatch.setattr(_mise, "executable", executable)

        verdict = check.main()

        printed = capsys.readouterr().out.splitlines()
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}; output:\n{printed}"
        assert f"not judged: {MODULE}: govulncheck printed no config object" in printed, f"output was {printed}"


class TestWiring(
    wiring.ConfigWiring,
    wiring.NothingToJudge,
    wiring.MiseWiring,
    wiring.GoModule,
    wiring.AuditRecordWiring,
    wiring.IncompleteAuditWiring,
):
    """The shapes every audit check carries, instantiated for `go_audit`.

    Attributes:
        CHECK: The check's name.
        ECOSYSTEM: The ecosystem as `wise-ci.toml` spells it.
        NOTHING_LINE: The line printed with nothing to judge, none for this check.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    ECOSYSTEM = "Go"
    NOTHING_LINE = None
    build_valid = staticmethod(fixtures.build_valid)

    def unaudited(self, repo: FixtureRepo) -> None:
        """Arrange the valid module and a second whose `go.mod` Go cannot read, so `committed` is not judged over it.

        Args:
            repo: The repository to arrange.
        """
        fixtures.build_valid(repo)
        repo.write("broken/go.mod", "this is not a go.mod {\n")
        repo.write("broken/main.go", UNUSED_DEPENDENCY)
