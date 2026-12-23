"""Specifies `arch` run whole: the model stage and then the trace stage, every stage every run.

Each stage runs under an `arch: <stage>` header, and the check fails if either failed. The check reads the fixed
`docs/architecture/model/` and has nothing to judge when no file under it is tracked.

Each case starts from its own copy of the valid repository, built once per worker (`conftest.py`), seeds its defects
over it, and launches the check as the runner does, against the real LikeC4 and git.
"""

from collections.abc import Callable
from pathlib import Path

import pytest

from wise_ci import _runner, _testing
from wise_ci._runner import Verdict
from wise_ci._testing.repo import FixtureRepo, Untracked
from wise_ci.arch import fixtures

CHECK = "arch"
PASSED = _runner.words(Verdict.PASSED)
FAILED = _runner.words(Verdict.FAILED)
NOTHING_TO_JUDGE = _runner.words(Verdict.NOTHING_TO_JUDGE)
NOT_JUDGED = _runner.words(1)

STDOUT = "stdout"
STDERR = "stderr"
DIFF_OF_AN_ARTIFACT = (STDOUT, "diff --git a/docs/architecture/generated/")
UNRESOLVED_TAG = (STDERR, "no such item in the requirements tree")
LINK_BLOCK = (STDERR, "link(s) do not resolve")

WHOLE_RUN_FAILURES = [
    pytest.param(("stale-artifact",), [DIFF_OF_AN_ARTIFACT], id="P46 stale-artifact"),
    pytest.param(
        ("stale-artifact", "trace", "link"),
        [DIFF_OF_AN_ARTIFACT, UNRESOLVED_TAG, LINK_BLOCK],
        id="P47 the workflow seeds, every stage runs",
    ),
    pytest.param(("trace",), [UNRESOLVED_TAG], id="trace stage alone"),
]


def leave_the_model_untracked(repo: FixtureRepo) -> None:
    """Track no file under the model directory, leaving one on disk.

    Args:
        repo: The copy of the valid repository.
    """
    repo.run("git", "rm", "-r", "-q", "-f", "--", fixtures.MODEL_DIR)
    repo.commit()
    repo.seed({fixtures.MODEL_FILE: Untracked(fixtures.MINIMAL_MODEL)})
    assert repo.run("git", "ls-files", "--", fixtures.MODEL_DIR) == "", "git still lists a model file"
    assert (repo.root / fixtures.MODEL_FILE).is_file(), "the untracked model file is not on disk"


NOTHING_TRACKED = [
    pytest.param(leave_the_model_untracked, NOTHING_TO_JUDGE, id="only an untracked file under the model"),
    pytest.param(FixtureRepo.leave_git, NOT_JUDGED, id="outside a git working copy"),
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
        """P45: the check passes, and each stage reports under its own header, the model stage first."""
        run = self.repo.launch(CHECK)

        headers = [line for line in run.output.splitlines() if line.startswith(f"{CHECK}: check_arch_")]
        assert run.verdict == PASSED, f"verdict was {run.verdict!r}, expected 'passed': {run.stderr!r}"
        assert headers == ["arch: check_arch_model", "arch: check_arch_trace"], f"standard output {run.output!r}"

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

    @pytest.mark.parametrize(("arrange", "expected"), NOTHING_TRACKED)
    def test_the_trigger_reads_tracked_files_and_a_failed_read_is_not_judged(
        self, arrange: Callable[[FixtureRepo], None], expected: str
    ) -> None:
        """The trigger reads tracked files, not the disk, and a read that cannot run is never nothing to judge.

        Args:
            arrange: Leaves no model file tracked, or no repository.
            expected: The verdict words.
        """
        arrange(self.repo)

        run = self.repo.launch(CHECK)

        assert run.verdict == expected, f"verdict was {run.verdict!r}, expected {expected!r}: {run.stderr!r}"

    def test_the_tool_runs_from_its_own_install_when_the_callers_node_fails(self) -> None:
        """A `node` that exits 1 first on `PATH` is never run: the tool runs from the check's own install."""
        path = _testing.decoy_path(self.tmp_path / "decoy")

        run = self.repo.launch(CHECK, PATH=path)

        assert run.verdict == PASSED, f"verdict was {run.verdict!r}, expected 'passed': {run.stderr!r}"
