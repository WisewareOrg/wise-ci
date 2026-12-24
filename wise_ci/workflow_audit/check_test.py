"""Specifies `workflow_audit`: four parts judge every tracked GitHub Actions workflow.

The parts run in the order `zizmor`, `actionlint`, `shell declaration`, `records`, each under a
`workflow_audit: <part>` header; every part runs though an earlier one failed. A tool's own text is printed under its
part, so a row asserts the audit or message of its seed there; every line the check words itself is asserted whole.

Every seed is one workflow file of the seed tree of `TestSeedTree`, built once beside the valid repository of
`fixtures.build_valid` and launched once; a row asserts its own marker in its own part's section and in no other. Every
seed meets every rule but its own: SHA-pinned actions, `permissions: {}` with commented grants, a checkout that keeps
no credentials and a workflow-level `defaults: run: shell: bash`. A row that edits a root or shared file, the tracked
set or the environment keeps its own launch. Nothing defective is committed to this repository.
"""

import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple, cast

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import proxy, wiring, workflow_project
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.workflow_audit import check, fixtures

CHECK = "workflow_audit"
PARTS = ("zizmor", "actionlint", "shell declaration", "records")
DIRECTORY = ".github/workflows"
DEFAULTS = "defaults:\n  run:\n    shell: bash\n"
RUN_HI = "      - run: echo hi\n"
STEPS = f"    permissions: {{}}\n    steps:\n{RUN_HI}"
PINNED = workflow_project.CHECKOUT
UNPINNED = "actions/checkout@v7"
NO_CREDENTIALS = "        with:\n          persist-credentials: false\n"
SHELLCHECK_OPTS = "-e SC2086"
OWN_PARTS = ("shell declaration", "records")
NOT_JUDGED_ZIZMOR = (9, 15, 1, 2)
FAILED_ZIZMOR = (10, 14)


class Seed(NamedTuple):
    """One seeded defect: the requirement it holds, its file and text, and where its marker appears.

    Attributes:
        rule: The requirement the seed holds.
        path: The seed's workflow file.
        text: The seed's text.
        part: The part whose section holds the marker, or None for a file no part reports.
        marker: A text only that part's section holds for this seed; a whole line when `whole`.
        whole: Whether the marker is a line the check words itself.
    """

    rule: str
    path: str
    text: str
    part: str | None
    marker: str
    whole: bool = False


def workflow(job: str, *, top: str = "permissions: {}\n", defaults: str | None = DEFAULTS) -> str:
    """Write a workflow of one job, valid but for what the caller changes.

    Args:
        job: The job's lines under `seed:` after `runs-on`, indented four spaces.
        top: The workflow-level `permissions` block.
        defaults: The workflow-level `defaults` block, none when None.

    Returns:
        The workflow's text.
    """
    return (
        "name: seed\n\non:\n  push:\n    branches: [main]\n\n"
        f"{top}\n"
        "concurrency:\n  group: seed-${{ github.sha }}\n  cancel-in-progress: false\n\n"
        f"{defaults + chr(10) if defaults else ''}"
        "jobs:\n  seed:\n    name: seed\n    runs-on: ubuntu-latest\n"
        f"{job}"
    )


def seed_path(name: str) -> str:
    """Place a seed's file under the workflows directory.

    Args:
        name: The file's name.

    Returns:
        Its repository path.
    """
    return f"{DIRECTORY}/{name}"


def lines_of(run: Run, part: str) -> list[str]:
    """Read the lines of one part's section.

    Args:
        run: The run.
        part: The part.

    Returns:
        The section's non-empty lines.
    """
    return [line for line in _testing.sections(run.output, CHECK).get(part, "").splitlines() if line]


def holds(section: str, seed: Seed) -> bool:
    """Say whether a section holds a seed's marker, as a whole line when the check words it.

    Args:
        section: One part's section.
        seed: The seed.

    Returns:
        True when the marker is there.
    """
    return seed.marker in section.splitlines() if seed.whole else seed.marker in section


def line_of(text: str, needle: str) -> int:
    """Find the 1-based line of the first line holding some text.

    Args:
        text: The file's text.
        needle: What the line holds.

    Returns:
        The line's number.
    """
    return next(number for number, line in enumerate(text.split("\n"), start=1) if needle in line)


def reports(sections: Mapping[str, str], path: str) -> list[str]:
    """List the parts whose section reports a finding in a file.

    The tools' sections name a finding as `<path>:<line>` in either tool's location form, and the check's own parts
    name the file; zizmor also prints a line saying it completed each file it read, which is no finding.

    Args:
        sections: Each part's section.
        path: The file's repository path.

    Returns:
        The parts, in order.
    """
    return [
        part
        for part, section in sections.items()
        if re.search(rf"{re.escape(path)}:\d+", section) or (part in OWN_PARTS and path in section)
    ]


UNDOCUMENTED = workflow(f"    permissions:\n      contents: write\n    steps:\n{RUN_HI}")
EXCESSIVE = workflow(STEPS, top="permissions:\n  contents: write # publishes a release\n")
TAGGED = workflow(f"    permissions: {{}}\n    steps:\n      - uses: {UNPINNED}\n{NO_CREDENTIALS}")
UNDEFINED = workflow(
    f"    permissions: {{}}\n    steps:\n{RUN_HI}        env:\n          X: ${{{{ nothere.value }}}}\n"
)
UNQUOTED = workflow("    permissions: {}\n    steps:\n      - run: echo $HOME\n")
BARE_IGNORE = workflow(
    f"    permissions:\n      contents: read # the checkout reads the repository\n    steps:\n"
    f"      - uses: {UNPINNED} # zizmor: ignore[unpinned-uses]\n{NO_CREDENTIALS}"
)
STALE_IGNORE = workflow(
    f"    permissions:\n      contents: read # the checkout reads the repository\n    steps:\n"
    f"      - uses: {PINNED} # zizmor: ignore[unpinned-uses] -- nothing here is unpinned\n{NO_CREDENTIALS}"
)
SHELL_FREE = workflow(STEPS, defaults=None)
JOB_SH = workflow(f"    defaults:\n      run:\n        shell: sh\n{STEPS}")
STEP_SH = workflow("    permissions: {}\n    steps:\n      - run: echo hi\n        shell: sh\n")
STEP_BASH_E = workflow("    permissions: {}\n    steps:\n      - run: echo hi\n        shell: bash -e {0}\n")
STEP_BASH_ALONE = workflow(
    "    permissions: {}\n    steps:\n      - run: echo hi\n        shell: bash\n", defaults=None
)
PWSH_AND_BASH = workflow(
    f"    defaults:\n      run:\n        shell: bash\n{STEPS}", defaults="defaults:\n  run:\n    shell: pwsh\n"
)


def shell_seed(name: str, text: str, finding: str) -> Seed:
    """Write a seed of the shell declaration: the line it reports is the `run:` step's, whole.

    Args:
        name: The seed's file name.
        text: The seed's text.
        finding: What follows the line's `<path>:<line>: `, without the rule.

    Returns:
        The seed.
    """
    path = seed_path(name)
    return Seed("SH-12", path, text, "shell declaration", f"{path}:{line_of(text, '- run:')}: {finding} (SH-12)", True)


TREE = (
    Seed("SEC-1", seed_path("undocumented.yml"), UNDOCUMENTED, "zizmor", "undocumented-permissions"),
    Seed("SEC-1", seed_path("excessive.yml"), EXCESSIVE, "zizmor", "excessive-permissions"),
    Seed("workflow audit", seed_path("tagged.yml"), TAGGED, "zizmor", "unpinned-uses"),
    Seed("workflow audit", seed_path("undefined.yml"), UNDEFINED, "actionlint", 'undefined variable "nothere"'),
    Seed("SH-6", seed_path("unquoted.yml"), UNQUOTED, "actionlint", "SC2086"),
    shell_seed("undeclared.yml", SHELL_FREE, "no shell is declared"),
    shell_seed("job_sh.yml", JOB_SH, "shell sh is not bash"),
    shell_seed("step_sh.yml", STEP_SH, "shell sh is not bash"),
    shell_seed("step_bash_e.yml", STEP_BASH_E, "shell bash -e {0} is not bash"),
    shell_seed("undeclared_yaml.yaml", SHELL_FREE, "no shell is declared"),
    Seed("SH-12", seed_path("step_bash_alone.yml"), STEP_BASH_ALONE, None, seed_path("step_bash_alone.yml")),
    Seed("SH-12", seed_path("pwsh_and_bash.yml"), PWSH_AND_BASH, None, seed_path("pwsh_and_bash.yml")),
    Seed("COD-3", seed_path("bare_ignore.yml"), BARE_IGNORE, "records", seed_path("bare_ignore.yml")),
    Seed("COD-3", seed_path("stale_ignore.yml"), STALE_IGNORE, "records", seed_path("stale_ignore.yml")),
)


@pytest.fixture(scope="class")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """Build and commit the valid repository with every seed, and launch the check once.

    Args:
        tmp_path_factory: The session's temporary directory factory.

    Returns:
        The one launch.
    """
    repo = FixtureRepo(tmp_path_factory.mktemp("seed-tree") / "repo")
    fixtures.build_valid(repo)
    repo.seed({seed.path: seed.text for seed in TREE})
    repo.commit()
    return repo.launch(CHECK)


class TestSeedTree:
    """`workflow_audit` launched once over the valid repository and every seed of `TREE`."""

    def test_the_tree_fails_with_every_part_printed_in_order(self, tree: Run) -> None:
        """Every part reports under its own header, in order, though earlier parts failed.

        Args:
            tree: The one launch.
        """
        found = list(_testing.sections(tree.output, CHECK))

        assert tree.verdict == "failed", f"verdict was {tree.verdict!r}; output:\n{tree.output}\n{tree.stderr}"
        assert found == list(PARTS), f"sections were {found!r}, expected {list(PARTS)!r}"

    @pytest.mark.parametrize(
        "seed",
        [seed for seed in TREE if seed.part is not None and seed.part != "records"],
        ids=lambda seed: f"{seed.rule}-{seed.part}-{Path(seed.path).name}",
    )
    def test_a_seed_is_reported_in_its_own_section_alone(self, tree: Run, seed: Seed) -> None:
        """A seed's marker is in its part's section, and in no other part's section.

        Args:
            tree: The one launch.
            seed: The row.
        """
        found = _testing.sections(tree.output, CHECK)

        assert holds(found[seed.part or ""], seed), f"{seed.part}'s section lacks {seed.marker!r}: {found!r}"
        for part in PARTS:
            assert part == seed.part or not holds(found[part], seed), f"{part}'s section holds {seed.marker!r}"

    @pytest.mark.parametrize(
        "seed", [seed for seed in TREE if seed.part is None], ids=lambda seed: Path(seed.path).name
    )
    def test_a_declaration_the_rule_allows_has_no_finding_in_its_own_file(self, tree: Run, seed: Seed) -> None:
        """A valid declaration's file is reported by no part.

        Args:
            tree: The one launch.
            seed: The row.
        """
        reported = reports(_testing.sections(tree.output, CHECK), seed.path)

        assert not reported, f"{seed.path} was reported by {reported}; output:\n{tree.output}"

    def test_the_valid_workflow_is_in_no_finding_and_its_recorded_finding_is_not_stale(self, tree: Run) -> None:
        """The valid workflow's one recorded finding is live, so no part names the file.

        Args:
            tree: The one launch.
        """
        path = workflow_project.PATH

        reported = reports(_testing.sections(tree.output, CHECK), path)

        assert not reported, f"{path} was reported by {reported}; output:\n{tree.output}"

    def test_an_ignore_with_no_reason_fails_records_naming_its_line(self, tree: Run) -> None:
        """The bare `# zizmor: ignore[unpinned-uses]` is reported by `records` at its line, and by no other part.

        Args:
            tree: The one launch.
        """
        path = seed_path("bare_ignore.yml")
        line = line_of(BARE_IGNORE, "zizmor: ignore")

        records = lines_of(tree, "records")

        assert f"{path}:{line}: # zizmor: ignore has no reason" in records, f"records' section was {records!r}"
        for part in PARTS[:-1]:
            assert path not in lines_of(tree, part), f"{part}'s section names {path}"

    def test_an_ignore_that_suppresses_no_finding_fails_records_naming_its_audit(self, tree: Run) -> None:
        """An ignore of `unpinned-uses` on a pinned step is stale: one whole line, `<path>:<line>: <audit> ...`.

        Args:
            tree: The one launch.
        """
        path = seed_path("stale_ignore.yml")
        line = line_of(STALE_IGNORE, "zizmor: ignore")

        records = lines_of(tree, "records")

        assert f"{path}:{line}: unpinned-uses suppresses no finding" in records, f"records' section was {records!r}"


class TestOwnLaunches:
    """`workflow_audit` launched over the valid repository, plus the files and environment a case gives it."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        self.repo.commit()

    def test_the_valid_repository_passes_with_every_part_in_order(self) -> None:
        """Every part prints under its own header, in order, and the verdict is passed."""
        run = self.repo.launch(CHECK)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"output:\n{run.output}"

    def test_a_token_in_the_environment_and_no_network_still_passes_because_zizmor_runs_offline(self) -> None:
        """`GITHUB_TOKEN` set and the proxy a closed port: zizmor's online audits are off, so the part passes."""
        closed = f"http://127.0.0.1:{proxy.closed_port()}"
        self.repo.env["HTTPS_PROXY"] = closed
        self.repo.env["https_proxy"] = closed

        token = {"GITHUB_TOKEN": "a-value-no-service-accepts"}

        run = self.repo.launch(CHECK, **token)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_steps_that_are_not_a_list_make_zizmor_not_judged_while_actionlint_fails_the_file(self) -> None:
        """Zizmor cannot load the workflow, so its part is not judged with its text; actionlint reports the file."""
        path = seed_path("steps.yml")
        self.repo.write(path, workflow("    permissions: {}\n    steps: nope\n"))
        self.repo.commit()

        run = self.repo.launch(CHECK)

        found = _testing.sections(run.output, CHECK)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert "not judged: zizmor exited 1" in lines_of(run, "zizmor"), f"zizmor's section was {found['zizmor']!r}"
        assert f"{path}:" in found["actionlint"], f"actionlint's section was {found['actionlint']!r}"

    def test_a_repositorys_zizmor_configuration_does_not_disable_an_audit(self) -> None:
        """A tracked `zizmor.yml` disabling `unpinned-uses` leaves the tagged action reported."""
        self.repo.write(seed_path("tagged.yml"), TAGGED)
        self.repo.write("zizmor.yml", "rules:\n  unpinned-uses:\n    disable: true\n")
        self.repo.commit()

        run = self.repo.launch(CHECK)

        assert "unpinned-uses" in _testing.sections(run.output, CHECK)["zizmor"], f"output:\n{run.output}"

    def test_a_repositorys_actionlint_configuration_does_not_ignore_a_finding(self) -> None:
        """A tracked `.github/actionlint.yaml` ignoring SC2086 for the seed leaves it reported."""
        self.repo.write(seed_path("unquoted.yml"), UNQUOTED)
        self.repo.write(
            ".github/actionlint.yaml",
            f"paths:\n  {DIRECTORY}/unquoted.yml:\n    ignore:\n      - 'shellcheck reported issue.+'\n",
        )
        self.repo.commit()

        run = self.repo.launch(CHECK)

        assert "SC2086" in _testing.sections(run.output, CHECK)["actionlint"], f"output:\n{run.output}"

    def test_a_callers_shellcheck_opts_does_not_hide_a_finding(self) -> None:
        """`SHELLCHECK_OPTS=-e SC2086` in the caller's environment leaves SC2086 reported: the check removes it."""
        self.repo.write(seed_path("unquoted.yml"), UNQUOTED)
        self.repo.commit()

        run = self.repo.launch(CHECK, SHELLCHECK_OPTS=SHELLCHECK_OPTS)

        assert "SC2086" in _testing.sections(run.output, CHECK)["actionlint"], f"output:\n{run.output}"

    def test_a_file_that_is_not_yaml_is_not_judged_by_shell_declaration_naming_it(self) -> None:
        """A workflow that does not parse is not judged for its shell; the part names the file."""
        path = seed_path("broken.yml")
        self.repo.write(path, "on: [\n")
        self.repo.commit()

        run = self.repo.launch(CHECK)

        section = _testing.sections(run.output, CHECK)["shell declaration"]
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert f"not judged: {path}: does not load as a YAML mapping" in section.splitlines(), (
            f"shell declaration's section was {section!r}"
        )

    def test_a_workflow_that_is_not_tracked_is_nothing_to_judge(self, tmp_path: Path) -> None:
        """A repository whose only workflow is untracked holds nothing to judge.

        Args:
            tmp_path: The case's temporary directory.
        """
        bare = FixtureRepo(tmp_path / "bare" / "repo")
        bare.write("README.md", "# A repository whose workflow is not committed\n")
        bare.write(workflow_project.PATH, workflow_project.TEXT, tracked=False)
        bare.commit()

        run = bare.launch(CHECK)

        assert run.verdict == "nothing to judge", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert _testing.sections(run.output, CHECK) == {}, f"a part ran; output:\n{run.output}"


class TestStatusTable:
    """A tool's error status is not judged, with no repository change: the tool answers one status, the rest run."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Build and commit the valid repository, and make it the working directory.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        repo.commit()
        monkeypatch.chdir(repo.root)

    def answer(self, monkeypatch: pytest.MonkeyPatch, tool: str, status: int, *, rerun: bool = False) -> None:
        """Make the first call of a tool, or its `--no-ignores` rerun, exit with a status; every other call runs.

        Args:
            monkeypatch: The case's patcher.
            tool: The tool's name.
            status: The exit status.
            rerun: Whether the call that answers is zizmor's rerun with `--no-ignores`.
        """
        seen = {"answered": False}

        def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Answer the chosen call, and pass every other through.

            Args:
                args: The command.
                **kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            words = [str(word) for word in args]
            if (
                not seen["answered"]
                and any(Path(word).name == tool for word in words[:3])
                and (("--no-ignores" in words) == rerun)
            ):
                seen["answered"] = True
                return subprocess.CompletedProcess(args, status, stdout="", stderr="")
            return real(args, **cast(dict[str, Any], kwargs))

        real = subprocess.run
        monkeypatch.setattr(subprocess, "run", run)

    @pytest.mark.parametrize(
        ("tool", "part", "status", "verdict"),
        [
            *(
                pytest.param("zizmor", "zizmor", status, Verdict.NOT_JUDGED, id=f"zizmor-{status}")
                for status in NOT_JUDGED_ZIZMOR
            ),
            *(
                pytest.param("zizmor", "zizmor", status, Verdict.FAILED, id=f"zizmor-{status}")
                for status in FAILED_ZIZMOR
            ),
            pytest.param("actionlint", "actionlint", 2, Verdict.NOT_JUDGED, id="actionlint-2"),
            pytest.param("actionlint", "actionlint", 3, Verdict.NOT_JUDGED, id="actionlint-3"),
        ],
    )
    def test_a_status_decides_the_verdict_and_an_error_status_names_the_tool(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        tool: str,
        part: str,
        status: int,
        verdict: Verdict,
    ) -> None:
        """Zizmor's 10 to 14 fail by severity; its 9, 15, 1 and 2 and actionlint's 2 and 3 are not judged, naming it.

        Args:
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since mise streams its installs to standard error.
            tool: The tool that answers.
            part: The part that runs it.
            status: The status it exits with.
            verdict: The verdict the part has.
        """
        self.answer(monkeypatch, tool, status)

        found_verdict = check.main()

        found = _testing.sections(capfd.readouterr().out, CHECK)
        assert found_verdict == verdict, f"verdict was {found_verdict!r}, expected {verdict!r}"
        if verdict == Verdict.NOT_JUDGED:
            assert f"not judged: {tool} exited {status}" in found[part].splitlines(), (
                f"{part}'s section was {found[part]!r}"
            )

    def test_a_rerun_without_ignores_that_exits_not_judged_makes_records_not_judged(
        self, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        """The second zizmor run, over the files holding an ignore, exiting 15 makes `records` not judged.

        Args:
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since mise streams its installs to standard error.
        """
        self.answer(monkeypatch, "zizmor", 15, rerun=True)

        verdict = check.main()

        found = _testing.sections(capfd.readouterr().out, CHECK)
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}, expected NOT_JUDGED"
        assert "not judged: zizmor exited 15 over the rerun without ignores" in found["records"].splitlines(), (
            f"records' section was {found['records']!r}"
        )


class TestWiring(wiring.MiseWiring, wiring.NothingToJudge):
    """The shapes every static check carries, instantiated for `workflow_audit`.

    Attributes:
        CHECK: The check's name.
        NOTHING_LINE: The line printed with nothing to judge.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    NOTHING_LINE = None
    build_valid = staticmethod(fixtures.build_valid)
