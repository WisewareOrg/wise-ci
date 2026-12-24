"""Specifies `cpp_audit`: no git clone or vendored copy of a C or C++ dependency holds an unrecorded advisory.

The one part, `advisories`, prints under a `cpp_audit: advisories` header. A finding is named by the directory of the
clone or the vendored copy, relative to the root. The advisory service is the session's snapshot
(`_testing/advisories/api.osv.dev/`), which holds zlib v1.2.11's commit and its six advisories, and zlib's bytes are the
tracked bundle (`_testing/osv/`), so no case reads a live service.
"""

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import advisories, wiring
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.cpp_audit import check, fixtures

CHECK = "cpp_audit"
PART = "advisories"
CONFIG_FILE = "wise-ci.toml"
REASON = "The vulnerable code is not reached by the flight build."
CLONE = "lib/zlib"
VENDORED = "third_party/zlib"
HEADER = f"{CHECK}: {PART}"
EXTRACTOR_ERROR = "Error running vcs/gitrepo extractor: "
ENRICHER_ERROR = "Error running vulnmatch/osvdev enricher: "


def section_lines(run: Run) -> list[str]:
    """Read the part's lines.

    Args:
        run: The run.

    Returns:
        The lines the part printed, none for a part that printed nothing or has no header.
    """
    return _testing.sections(run.output, CHECK).get(PART, "").strip("\n").splitlines()


def not_recorded(vulnerabilities: tuple[advisories.Vulnerability, ...]) -> list[str]:
    """Name the lines unrecorded findings print, in the order of their IDs.

    Args:
        vulnerabilities: The advisories of one directory.

    Returns:
        One line each: `<where>: <package> <id>: not recorded`, the directory being both.
    """
    return sorted(f"{found.package}: {found.package} {found.id}: not recorded" for found in vulnerabilities)


def records(vulnerabilities: tuple[advisories.Vulnerability, ...]) -> str:
    """Write the `wise-ci.toml` records of advisories under the `GIT` ecosystem.

    Args:
        vulnerabilities: The advisories to record, each naming its directory as its package.

    Returns:
        The file's text.
    """
    return "".join(
        "[[audit.not-exploitable]]\n"
        'ecosystem = "GIT"\n'
        f'id = "{found.id}"\n'
        f'package = "{found.package}"\n'
        f'reason = "{REASON}"\n'
        for found in vulnerabilities
    )


class TestSeedTree:
    """One launch over the valid project and one directory per seed: a gitignored clone and a vendored copy of zlib."""

    @pytest.fixture(scope="class")
    def seeds(self, tmp_path_factory: pytest.TempPathFactory) -> tuple[tuple[advisories.Vulnerability, ...], Run]:
        """Build the valid project beside the seeds and launch the check once.

        The clone holds an untracked `requirements.txt` pinning `requests==2.19.1`, whose advisory the snapshot holds.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The advisories zlib's commit carries, and the run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("cpp-audit-seeds") / "repo")
        fixtures.build_valid(repo)
        repo.write(".gitignore", "lib/\n")
        found = advisories.zlib_at(repo, CLONE, git=True)
        advisories.zlib_at(repo, VENDORED, git=False)
        repo.commit()
        repo.write(f"{CLONE}/requirements.txt", "requests==2.19.1\n", tracked=False)
        return found, repo.launch(CHECK)

    def test_a_gitignored_clone_fails_naming_its_directory_and_each_advisory(
        self, seeds: tuple[tuple[advisories.Vulnerability, ...], Run]
    ) -> None:
        """The clone's commit carries six advisories; `vcs/gitrepo` reads it although git ignores it (`--no-ignore`).

        Args:
            seeds: The advisories and the run.
        """
        found, run = seeds

        lines = sorted(line for line in section_lines(run) if line.startswith(f"{CLONE}:"))
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines == not_recorded(found), f"lines were {lines!r}"

    def test_the_same_tree_vendored_without_its_git_fails_naming_its_directory_and_each_advisory(
        self, seeds: tuple[tuple[advisories.Vulnerability, ...], Run]
    ) -> None:
        """`filesystem/vendored` hashes the copy under `third_party/zlib` and the service names the same commit.

        Args:
            seeds: The advisories and the run.
        """
        found, run = seeds

        lines = sorted(line for line in section_lines(run) if line.startswith(f"{VENDORED}:"))
        expected = not_recorded(tuple(each._replace(package=VENDORED) for each in found))
        assert lines == expected, f"lines were {lines!r}"

    def test_a_requirements_txt_in_the_clone_gives_no_finding_beside_the_two_directories(
        self, seeds: tuple[tuple[advisories.Vulnerability, ...], Run]
    ) -> None:
        """The default plugins are off, so the PyPI pin is no one's finding and the run is not made not judged by it.

        Args:
            seeds: The advisories and the run.
        """
        _, run = seeds

        lines = section_lines(run)
        others = [line for line in lines if not line.startswith((f"{CLONE}:", f"{VENDORED}:"))]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert others == [], f"the part held lines beside the two directories: {others!r}"


@pytest.mark.usefixtures("mise_tools")
class TestOwnLaunches:
    """The check's own launches: the records, the service out of reach, a clone git cannot be read over."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build a repository of one C source and an ignore of `lib/`, which a row puts a clone of zlib under.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.write("main.c", "int main(void) { return 0; }\n")
        self.repo.write(".gitignore", "lib/\n")

    def test_the_valid_project_passes_and_the_part_prints_nothing(self) -> None:
        """The builder's repository, its own root commit scanned under `--include-git-root`, holds no finding."""
        valid = FixtureRepo(self.tmp_path / "valid" / "repo")
        fixtures.build_valid(valid)
        valid.commit()

        run = valid.launch(CHECK)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run) == [], f"the part printed {section_lines(run)!r}"

    def test_each_advisory_recorded_under_git_for_the_clone_passes_and_is_printed_as_recorded(self) -> None:
        """A record names the ecosystem `GIT`, the clone's directory as the package, the advisory's ID and a reason."""
        found = advisories.zlib_at(self.repo, CLONE, git=True)
        self.repo.write(CONFIG_FILE, records(found))
        self.repo.commit()

        run = self.repo.launch(CHECK)

        expected = sorted(f"{CLONE}: {CLONE} {each.id}: recorded, skipped: {REASON}" for each in found)
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert sorted(section_lines(run)) == expected, f"the part was {section_lines(run)!r}"

    def test_the_service_out_of_reach_is_not_judged_printing_osv_scanners_last_error_line(self) -> None:
        """Offline matching finds no git commit, so a run that could not ask is not a pass: status 127 and its last line."""
        advisories.zlib_at(self.repo, CLONE, git=True)
        self.repo.commit()
        self.repo.offline()

        run = self.repo.launch(CHECK)

        lines = section_lines(run)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[:1] == ["not judged: osv-scanner exited 127"], f"the part was {lines!r}"
        assert len(lines) == 2, f"the part was {lines!r}"
        assert lines[1].startswith(ENRICHER_ERROR), f"the last line was {lines[1]!r}"

    def test_a_sparse_clone_is_not_judged_printing_osv_scanners_last_error_line(self) -> None:
        """A clone with `extensions.worktreeConfig` is not read by osv-scanner: status 127 and the extractor's own line."""
        advisories.zlib_at(self.repo, CLONE, git=True)
        self.repo.run("git", "-C", CLONE, "sparse-checkout", "init", "--cone")
        self.repo.commit()

        run = self.repo.launch(CHECK)

        lines = section_lines(run)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[:1] == ["not judged: osv-scanner exited 127"], f"the part was {lines!r}"
        assert len(lines) == 2, f"the part was {lines!r}"
        assert lines[1].startswith(EXTRACTOR_ERROR), f"the last line was {lines[1]!r}"
        assert lines[1].endswith("extension: worktreeconfig"), f"the last line was {lines[1]!r}"


class TestStatusTable:
    """osv-scanner's statuses, its answer mocked, everything else real: any but 0 and a readable 1 is not judged."""

    @pytest.mark.parametrize(
        ("status", "report", "line"),
        [
            pytest.param(127, None, "not judged: osv-scanner exited 127", id="status-127"),
            pytest.param(128, None, "not judged: osv-scanner exited 128", id="status-128"),
            pytest.param(2, None, "not judged: osv-scanner exited 2", id="any-other-status"),
            pytest.param(
                1,
                "this is not json",
                "not judged: osv-scanner wrote no readable report",
                id="1-with-an-unparseable-report",
            ),
        ],
    )
    def test_a_status_other_than_0_or_a_readable_1_is_not_judged_naming_the_status_and_the_last_error_line(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        status: int,
        report: str | None,
        line: str,
    ) -> None:
        """The part prints its header, the not-judged line and only osv-scanner's last standard-error line.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since mise streams its installs to standard error.
            status: The status osv-scanner answers.
            report: What it writes to its `--output` file, or None for nothing.
            line: The line the part prints for it.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        repo.commit()
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        real = cast("Callable[..., subprocess.CompletedProcess[str]]", subprocess.run)

        def answer(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Answer the status for the one osv-scanner call; pass every other call through.

            Args:
                args: The command.
                **kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            if Path(args[0]).name != "osv-scanner":
                return real(args, **kwargs)
            if report is not None:
                Path(args[args.index("--output") + 1]).write_text(report, encoding="utf-8")
            return subprocess.CompletedProcess(args, status, "", "an earlier line\nthe last line\n")

        monkeypatch.setattr(subprocess, "run", answer)

        verdict = check.main()

        printed = capfd.readouterr().out.splitlines()
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}; output:\n{printed}"
        assert printed == [HEADER, line, "the last line"], f"standard output was {printed}"


class TestWiring(
    wiring.ConfigWiring,
    wiring.NothingToJudge,
    wiring.MiseWiring,
    wiring.AuditRecordWiring,
):
    """The shapes every audit check carries, instantiated for `cpp_audit`.

    Attributes:
        CHECK: The check's name.
        ECOSYSTEM: The ecosystem as `wise-ci.toml` spells it.
        NOTHING_LINE: The line printed with nothing to judge, none for this check.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    ECOSYSTEM = "GIT"
    NOTHING_LINE = None
    build_valid = staticmethod(fixtures.build_valid)
