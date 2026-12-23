"""Specifies `arch` run whole: the model stage and then the trace stage, every stage every run.

Each stage runs under an `arch: <stage>` header, and the check fails if either failed. The check reads the fixed
`docs/architecture/model/` and has nothing to judge when no file under it is tracked.

Each case starts from its own copy of the valid repository, built once per worker (`conftest.py`), seeds its defects
over it, and launches the check as the runner does, against the real LikeC4 and git.
"""

from pathlib import Path

import pytest

from wise_checks import _testing
from wise_checks._testing.repo import FixtureRepo
from wise_checks.arch import fixtures

CHECK = "arch"
PASSED = "passed"
FAILED = "failed"
NOTHING_TO_JUDGE = "nothing to judge"

STDOUT = "stdout"
STDERR = "stderr"
DIFF_OF_AN_ARTIFACT = (STDOUT, "diff --git a/docs/architecture/generated/")
UNRESOLVED_TAG = (STDERR, "no such item in the requirements tree")
LINK_BLOCK = (STDERR, "link(s) do not resolve")
DANGLING_LINK = (
    STDERR,
    "  element 'A': link ./missing does not exist (docs/architecture/model/missing)\n",
)

WHOLE_RUN_FAILURES = [
    pytest.param(("stale-artifact",), [DIFF_OF_AN_ARTIFACT], id="P46 stale-artifact"),
    pytest.param(
        ("stale-artifact", "trace", "link"),
        [DIFF_OF_AN_ARTIFACT, UNRESOLVED_TAG, LINK_BLOCK, DANGLING_LINK],
        id="P47 the workflow seeds, every stage runs",
    ),
]


class TestArch:
    """`arch` launched over a copy of the valid repository, plus the seeds of the case."""

    @pytest.fixture(autouse=True)
    def setup(self, baseline: FixtureRepo, tmp_path: Path) -> None:
        """Copy the valid repository, so this case shares nothing with another.

        Args:
            baseline: The session's valid repository.
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = baseline.copy(tmp_path)

    def test_a_valid_repository_passes_and_reports_both_stages_in_order(self) -> None:
        """P45: both headers in order, the splice already current, the three success lines."""
        run = self.repo.launch(CHECK)

        reported = [line for line in run.output.splitlines() if line.startswith(f"{CHECK}: ")]
        assert run.verdict == PASSED, f"verdict was {run.verdict!r}, expected 'passed': {run.stderr!r}"
        assert reported == [
            "arch: check_arch_model",
            "arch: Spliced 1 generated diagram(s) into docs/ARCHITECTURE.md (already current).",
            "arch: check_arch_trace",
            "arch: architecture → requirements holds: 2 tag application(s) on 2 of 3 "
            "element(s) and relationship(s), naming 2 accepted item(s).",
            "arch: requirements → architecture holds: all 2 accepted, active item(s) in an "
            "obliging tier are tagged, of 3 item(s) in the tree — 0 proposed, 0 retired and 1 "
            "verification item(s) are outside the population.",
            "arch: architecture links hold: 2 path link(s) resolve inside the repository.",
        ], f"standard output {run.output!r}"

    @pytest.mark.parametrize(("seeds", "markers"), WHOLE_RUN_FAILURES)
    def test_a_seeded_repository_fails_and_every_stage_reports(
        self, seeds: tuple[str, ...], markers: list[tuple[str, str]]
    ) -> None:
        """A seeded repository fails and every stage reports.

        Args:
            seeds: The names of the defects to seed, in order.
            markers: The (stream, text) pairs the run must show.
        """
        for name in seeds:
            fixtures.SEEDS[name](self.repo)

        run = self.repo.launch(CHECK)

        streams = {STDOUT: run.output, STDERR: run.stderr}
        assert run.verdict == FAILED, f"verdict was {run.verdict!r}, expected 'failed': {run.output!r}"
        for stream, text in markers:
            assert text in streams[stream], f"{stream} lacks {text!r}: {streams[stream]!r}"

    def test_only_an_untracked_file_under_the_model_is_nothing_to_judge(self) -> None:
        """The trigger reads tracked files, not the disk: an untracked file under the model directory is no subject."""
        self.repo.run("git", "rm", "-r", "-q", "-f", "--", fixtures.MODEL_DIR)
        self.repo.commit()
        self.repo.write(fixtures.MODEL_FILE, fixtures.MINIMAL_MODEL, tracked=False)
        assert self.repo.run("git", "ls-files", "--", fixtures.MODEL_DIR) == "", "git still lists a model file"
        assert (self.repo.root / fixtures.MODEL_FILE).is_file(), "the untracked model file is not on disk"

        run = self.repo.launch(CHECK)

        assert run.verdict == NOTHING_TO_JUDGE, f"verdict was {run.verdict!r}, expected 'nothing to judge'"

    def test_the_tool_runs_from_its_own_install_when_the_callers_node_fails(self) -> None:
        """A `node` that exits 1 first on `PATH` is never run: the tool runs from the check's own install."""
        path = _testing.decoy_path(self.tmp_path / "decoy")

        run = self.repo.launch(CHECK, PATH=path)

        assert run.verdict == PASSED, f"verdict was {run.verdict!r}, expected 'passed': {run.stderr!r}"
