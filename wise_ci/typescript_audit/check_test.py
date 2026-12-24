"""Specifies `typescript_audit`: every npm project has a committed, current lock, installs by `npm ci`, has no advisory.

The parts run in the order `committed`, `current`, `advisories`, `installs`, each under a `typescript_audit: <name>`
header, and a clean part prints nothing. A lock is named by its path. Every npm child runs from a temporary copy of the
lock and the `package.json` files of its workspace, so no `.npmrc` reaches it. The registry's advisory answer is the
session's snapshot (`_testing/advisories/`), which names `minimist` and no package of the shared project's lock.
"""

import json
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import advisories, proxy, wiring
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.typescript_audit import check, fixtures

CHECK = "typescript_audit"
PARTS = ("committed", "current", "advisories", "installs")
CONFIG_FILE = "wise-ci.toml"
WORKFLOW = ".github/workflows/ci.yml"
REASON = "The vulnerable parser is reached only with trusted input from the build."
LEFT_PAD = "left-pad"
LEFT_PAD_ENTRY = {
    "version": "1.3.0",
    "resolved": "https://registry.npmjs.org/left-pad/-/left-pad-1.3.0.tgz",
    "integrity": "sha512-XI5MPzVNApjAyhQzphX8BkmKsKUxD4LdyK24iZeQGinBN9yTQT3bFlCBy/aVx2HrNcqQGsdot8ghrjyrvMCoEA==",
}
CLEAN_LOCK = {"lockfileVersion": 3, "requires": True}


def section_lines(run: Run, part: str) -> list[str]:
    """Read one part's lines.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        The lines the part printed, none for a part that printed nothing or has no header.
    """
    return _testing.sections(run.output, CHECK).get(part, "").strip("\n").splitlines()


def at(text: str, needle: str) -> int:
    """Find the line of a text that holds a needle.

    Args:
        text: The file's text.
        needle: What the line holds.

    Returns:
        The line's 1-based number.
    """
    return next(number for number, line in enumerate(text.splitlines(), start=1) if needle in line)


def package(
    name: str,
    dependencies: dict[str, str] | None = None,
    workspaces: list[str] | None = None,
    *,
    section: str = "devDependencies",
) -> str:
    """Write a `package.json`.

    Args:
        name: The package's name.
        dependencies: The dependencies it declares, by name and version; an empty map is written under its section.
        workspaces: The workspace members it names, if any.
        section: The dependency map the dependencies go in.

    Returns:
        The file's text.
    """
    data: dict[str, object] = {"name": name, "version": "0.0.0", "private": True}
    if dependencies is not None:
        data[section] = dependencies
    if workspaces:
        data["workspaces"] = workspaces
    return json.dumps(data, indent=2) + "\n"


def lock(
    name: str, dependencies: dict[str, str] | None = None, entries: dict[str, dict[str, object]] | None = None
) -> str:
    """Write a `package-lock.json`.

    Args:
        name: The package's name.
        dependencies: The development dependencies its root entry declares.
        entries: The other entries of the lock, by their `node_modules/...` key.

    Returns:
        The file's text.
    """
    root: dict[str, object] = {"name": name, "version": "0.0.0"}
    if dependencies:
        root["devDependencies"] = dependencies
    data = {"name": name, "version": "0.0.0", **CLEAN_LOCK, "packages": {"": root, **(entries or {})}}
    return json.dumps(data, indent=2) + "\n"


def record(vulnerability: advisories.Vulnerability) -> str:
    """Write the `wise-ci.toml` record of one advisory.

    Args:
        vulnerability: The advisory.

    Returns:
        The file's text.
    """
    return (
        "[[audit.not-exploitable]]\n"
        'ecosystem = "npm"\n'
        f'id = "{vulnerability.id}"\n'
        f'package = "{vulnerability.package}"\n'
        f'reason = "{REASON}"\n'
    )


COMMITTED_FILES: dict[str, str | None] = {
    "nolock/package.json": package("nolock", {LEFT_PAD: "1.3.0"}),
    "ws/package.json": package("ws", workspaces=["member"]),
    "ws/package-lock.json": lock("ws"),
    "ws/member/package.json": package("member", {LEFT_PAD: "1.3.0"}),
    "orphanlock/package-lock.json": lock("orphanlock"),
    "yarn/yarn.lock": "# yarn lockfile v1\n",
    "pnpm/pnpm-lock.yaml": "lockfileVersion: '9.0'\n",
    "bun/bun.lockb": "binary\n",
    "shrinkwrap/npm-shrinkwrap.json": lock("shrinkwrap"),
    "noversion/package.json": package("noversion", {"x": "1.0.0"}),
    "noversion/package-lock.json": lock("noversion", {"x": "1.0.0"}, {"node_modules/x": {"license": "MIT"}}),
    "linked/package.json": package("linked", {"y": "file:../y"}),
    "linked/package-lock.json": lock("linked", {"y": "file:../y"}, {"node_modules/y": {"link": True}}),
    "nodeps/package.json": package("nodeps"),
    "prod/package.json": package("prod", {LEFT_PAD: "1.3.0"}, section="dependencies"),
    "optional/package.json": package("optional", {LEFT_PAD: "1.3.0"}, section="optionalDependencies"),
    "peer/package.json": package("peer", {LEFT_PAD: "1.3.0"}, section="peerDependencies"),
    "emptymap/package.json": package("emptymap", {}, section="dependencies"),
    "dotws/package.json": package("dotws", workspaces=["./member"]),
    "dotws/package-lock.json": lock("dotws"),
    "dotws/member/package.json": package("member", {LEFT_PAD: "1.3.0"}),
    "globws/package.json": package("globws", workspaces=["packages/*"]),
    "globws/package-lock.json": lock("globws"),
    "globws/packages/a/package.json": package("a", {LEFT_PAD: "1.3.0"}),
    "globws/x/packages/b/package.json": package("b", {LEFT_PAD: "1.3.0"}),
}
COMMITTED_LINES = {
    "nolock": "nolock/package.json: nolock/package-lock.json is not tracked",
    "orphanlock": "orphanlock/package-lock.json: belongs to no npm project",
    "yarn": "yarn/yarn.lock: a lock other than package-lock.json",
    "pnpm": "pnpm/pnpm-lock.yaml: a lock other than package-lock.json",
    "bun": "bun/bun.lockb: a lock other than package-lock.json",
    "shrinkwrap": "shrinkwrap/npm-shrinkwrap.json: a lock other than package-lock.json",
    "noversion": "noversion/package-lock.json: node_modules/x: has neither version nor resolved",
    "prod": "prod/package.json: prod/package-lock.json is not tracked",
    "optional": "optional/package.json: optional/package-lock.json is not tracked",
    "peer": "peer/package.json: peer/package-lock.json is not tracked",
    "globws/x/packages/b": "globws/x/packages/b/package.json: globws/x/packages/b/package-lock.json is not tracked",
}
COMMITTED_PASSING = ("ws/member", "linked", "nodeps", "emptymap", "dotws/member", "globws/packages/a")


class TestCommittedTree:
    """One launch over a directory per seed: each row reads the `committed` lines of its own directory."""

    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory: pytest.TempPathFactory) -> Run:
        """Commit one directory per seed and launch `typescript_audit` once, the registry unreachable.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("typescript-audit-committed") / "repo")
        repo.seed(COMMITTED_FILES)
        repo.commit()
        closed = f"http://127.0.0.1:{proxy.closed_port()}"
        return repo.launch(CHECK, HTTPS_PROXY=closed, https_proxy=closed)

    @pytest.mark.parametrize(("directory", "line"), COMMITTED_LINES.items(), ids=list(COMMITTED_LINES))
    def test_a_failing_seed_prints_its_one_line_whole(self, run: Run, directory: str, line: str) -> None:
        """A seed that breaks the rule prints its line under `committed`, and no other line names its directory.

        Args:
            run: The run.
            directory: The seed's directory.
            line: The one line it prints.
        """
        lines = section_lines(run, "committed")
        named = [text for text in lines if text.startswith(f"{directory}/")]

        assert named == [line], f"committed was {lines!r}"

    @pytest.mark.parametrize("directory", COMMITTED_PASSING)
    def test_a_passing_seed_prints_no_line_naming_its_directory(self, run: Run, directory: str) -> None:
        """A workspace member under its root's lock, a link entry and a project with nothing to lock pass.

        Args:
            run: The run.
            directory: The seed's directory.
        """
        lines = section_lines(run, "committed")
        named = [text for text in lines if text.startswith(f"{directory}/")]

        assert named == [], f"committed was {lines!r}"

    def test_the_part_prints_no_line_beyond_the_failing_seeds(self, run: Run) -> None:
        """Every line of `committed` is one of the failing seeds' lines, and each is printed once.

        Args:
            run: The run.
        """
        assert sorted(section_lines(run, "committed")) == sorted(COMMITTED_LINES.values()), (
            f"committed was {run.output!r}"
        )


@pytest.mark.usefixtures("mise_tools")
class TestAudit:
    """`typescript_audit` over a repository of minimal npm projects, committed and launched through the runner."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the repository, empty but for its git.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")

    def launch(self, **env: str) -> Run:
        """Commit the repository and launch the check.

        Args:
            **env: Variables set over the repository's environment.

        Returns:
            The run.
        """
        self.repo.commit()
        return self.repo.launch(CHECK, **env)

    def test_the_shared_projects_lock_passes_and_every_part_prints_nothing(self) -> None:
        """Vitest's whole tree: the snapshot's answer names none of its packages, so every part is clean."""
        fixtures.build_valid(self.repo)

        run = self.launch()

        found = _testing.sections(run.output, CHECK)
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(found) == list(PARTS), f"parts printed were {list(found)!r}"
        assert all(not text.strip() for text in found.values()), f"a part printed:\n{run.output}"

    def test_a_dependency_the_lock_lacks_fails_current_with_npms_status_and_text_under_no_network(self) -> None:
        """`npm ci --dry-run` exits 1 for a `package.json` the lock does not hold, which needs no registry."""
        self.repo.write("lacking/package.json", package("lacking", {LEFT_PAD: "1.3.0"}))
        self.repo.write("lacking/package-lock.json", lock("lacking"))
        self.repo.offline()

        run = self.launch()

        lines = section_lines(run, "current")
        assert lines, f"current printed nothing; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == "lacking/package-lock.json: npm ci --dry-run exited 1", f"current was {lines!r}"
        assert len(lines) >= 2, f"npm's own text did not follow the line: {lines!r}"

    @pytest.mark.parametrize("broken", ["package.json", "package-lock.json"])
    def test_a_package_json_or_lock_that_is_not_valid_json_is_not_judged_naming_the_file(self, broken: str) -> None:
        """A manifest or a lock that does not parse ends `committed` not judged on the file's own line.

        Args:
            broken: The file written as text that is not JSON.
        """
        files = {"proj/package.json": package("proj", {LEFT_PAD: "1.3.0"}), "proj/package-lock.json": lock("proj")}
        files[f"proj/{broken}"] = "this is not json {\n"
        self.repo.seed(files)

        run = self.launch()

        lines = section_lines(run, "committed")
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert f"not judged: proj/{broken}: not valid JSON" in lines, f"committed was {lines!r}"

    def test_an_extraneous_lock_entry_fails_current_naming_the_package(self) -> None:
        """A package the lock holds and `package.json` no longer declares, which `npm ci --dry-run` passes."""
        self.repo.write("extra/package.json", package("extra"))
        self.repo.write(
            "extra/package-lock.json",
            lock("extra", None, {f"node_modules/{LEFT_PAD}": {**LEFT_PAD_ENTRY, "extraneous": True}}),
        )
        self.repo.offline()

        run = self.launch()

        assert section_lines(run, "current") == [
            f"extra/package-lock.json: {LEFT_PAD}: in the lock and not declared"
        ], f"current was {section_lines(run, 'current')!r}"

    def test_a_workflow_steps_npm_install_fails_installs_naming_its_file_line_and_command(self) -> None:
        """`_commands` reads, `installs.fails` judges: `<path>:<line>: <command>: installs without npm ci`."""
        fixtures.build_valid(self.repo)
        text = "name: ci\non: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: npm install\n"
        self.repo.write(WORKFLOW, text)

        run = self.launch()

        expected = f"{WORKFLOW}:{at(text, 'npm install')}: npm install: installs without npm ci (TS-7)"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "installs") == [expected], f"installs was {section_lines(run, 'installs')!r}"

    def test_a_step_body_shfmt_cannot_parse_makes_installs_not_judged_naming_it(self) -> None:
        """An `Unparsed` body prints `not judged: <path>:<line>: does not parse`, and no later judgement is passed."""
        fixtures.build_valid(self.repo)
        text = "name: ci\non: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo (\n"
        self.repo.write(WORKFLOW, text)

        run = self.launch()

        expected = f"not judged: {WORKFLOW}:{at(text, 'echo (')}: does not parse"
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert expected in section_lines(run, "installs"), f"installs was {section_lines(run, 'installs')!r}"

    def test_a_vulnerable_lock_of_a_typescript_project_fails_advisories_naming_the_lock_the_package_and_the_id(
        self,
    ) -> None:
        """The snapshot's `minimist` 1.2.5 advisory is unrecorded: `<lock>: <package> <id>: not recorded`, whole."""
        vulnerability = advisories.npm_lock(self.repo, "vuln")
        self.repo.write("vuln/tsconfig.json", "{}\n")
        self.repo.write("vuln/src/a.ts", "export const a = 1;\n")

        run = self.launch()

        line = f"vuln/package-lock.json: {vulnerability.package} {vulnerability.id}: not recorded"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_lock_in_a_directory_holding_no_typescript_is_judged(self) -> None:
        """SEC-2 covers every dependency: a lock beside no TypeScript file is audited like any other."""
        vulnerability = advisories.npm_lock(self.repo, "docs")

        run = self.launch()

        line = f"docs/package-lock.json: {vulnerability.package} {vulnerability.id}: not recorded"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_record_naming_the_package_the_id_and_a_reason_passes_and_the_finding_is_printed_as_skipped(self) -> None:
        """The recorded finding is skipped with its reason, printed on every run."""
        vulnerability = advisories.npm_lock(self.repo, "vuln")
        self.repo.write(CONFIG_FILE, record(vulnerability))

        run = self.launch()

        line = f"vuln/package-lock.json: {vulnerability.package} {vulnerability.id}: recorded, skipped: {REASON}"
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_record_for_the_vulnerable_lock_passes_beside_a_clean_lock(self) -> None:
        """One `match` runs over every lock, so the record is used by the lock holding the finding."""
        vulnerability = advisories.npm_lock(self.repo, "vuln")
        self.repo.write("clean/package.json", package("clean"))
        self.repo.write("clean/package-lock.json", lock("clean"))
        self.repo.write(CONFIG_FILE, record(vulnerability))

        run = self.launch()

        line = f"vuln/package-lock.json: {vulnerability.package} {vulnerability.id}: recorded, skipped: {REASON}"
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_registry_that_cannot_be_reached_is_not_judged_in_advisories_naming_the_lock(self) -> None:
        """No advisory answer is no judgement: the line names the lock, and npm's own text follows it."""
        fixtures.build_valid(self.repo)
        self.repo.offline()

        run = self.launch()

        lines = section_lines(run, "advisories")
        expected = "not judged: tssrc/package-lock.json: npm audit printed no vulnerabilities report"
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines, f"advisories printed nothing; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == expected, f"advisories was {lines!r}"
        assert len(lines) >= 2, f"npm's own text did not follow the line: {lines!r}"

    def test_a_project_npmrc_holding_omit_dev_leaves_a_dev_dependencys_finding_reported(self) -> None:
        """The children run over a temporary copy, so the project's own `.npmrc` never reaches them."""
        vulnerability = advisories.npm_lock(self.repo, "vuln")
        self.repo.write("vuln/.npmrc", "omit=dev\n")

        run = self.launch()

        line = f"vuln/package-lock.json: {vulnerability.package} {vulnerability.id}: not recorded"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_user_npmrc_holding_omit_dev_leaves_a_dev_dependencys_finding_reported(self) -> None:
        """`--userconfig` an empty file: the `.npmrc` under the caller's `HOME` never reaches the children."""
        vulnerability = advisories.npm_lock(self.repo, "vuln")
        home = self.tmp_path / "home"
        home.mkdir()
        (home / ".npmrc").write_text("omit=dev\n", encoding="utf-8")

        run = self.launch(HOME=str(home))

        line = f"vuln/package-lock.json: {vulnerability.package} {vulnerability.id}: not recorded"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_path_with_no_node_still_judges_by_the_wheels_npm(self) -> None:
        """A repository's Node is not needed to judge a lock: over a `PATH` of `git` and `mise` alone it passes."""
        fixtures.build_valid(self.repo)
        path = _testing.isolated_path(self.tmp_path / "no-node", ["git", "mise"])

        run = self.launch(PATH=path)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"


class TestStatusTable:
    """An `npm ci --dry-run` that exits with a status other than 0 fails `current`, whatever the status: its answer is mocked."""

    @pytest.mark.parametrize("status", [1, 2])
    def test_an_npm_ci_dry_run_that_exits_non_zero_fails_current_naming_the_lock_and_the_status(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], status: int
    ) -> None:
        """The one `npm ci --dry-run` over the valid project answers the status and writes nothing: `current` holds one line.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor.
            status: The status the call exits with.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        repo.commit()
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        real = cast("Callable[..., subprocess.CompletedProcess[str]]", subprocess.run)

        def answer(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Answer the status with no text for the one `npm ci --dry-run` call; pass every other call through.

            Args:
                args: The command.
                **kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            if "ci" in args and "--dry-run" in args:
                return subprocess.CompletedProcess(args, status, "", "")
            return real(args, **kwargs)

        monkeypatch.setattr(subprocess, "run", answer)

        verdict = check.main()

        found = _testing.sections(capfd.readouterr().out, CHECK)
        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}; sections were {found!r}"
        assert found["current"].strip("\n").splitlines() == [
            f"tssrc/package-lock.json: npm ci --dry-run exited {status}"
        ], f"current was {found['current']!r}"


class TestWiring(
    wiring.ConfigWiring,
    wiring.NothingToJudge,
    wiring.MiseWiring,
    wiring.AuditRecordWiring,
    wiring.IncompleteAuditWiring,
):
    """The shapes every audit check carries, instantiated for `typescript_audit`.

    Attributes:
        CHECK: The check's name.
        NOTHING_LINE: The line printed with nothing to judge; the check prints none.
        ECOSYSTEM: The ecosystem as `wise-ci.toml` spells it.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    NOTHING_LINE = None
    ECOSYSTEM = "npm"
    build_valid = staticmethod(fixtures.build_valid)

    def unaudited(self, repo: FixtureRepo) -> None:
        """Arrange the valid project and a lock that is not JSON, so `committed` and the audit are not judged over it.

        Args:
            repo: The repository to arrange.
        """
        fixtures.build_valid(repo)
        repo.write("broken/package.json", package("broken", {LEFT_PAD: "1.3.0"}))
        repo.write("broken/package-lock.json", "this is not a lock {\n")
