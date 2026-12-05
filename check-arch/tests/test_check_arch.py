"""Specifies the `check-arch` console script, which runs the model stage and then the trace stage.

Each stage runs under a `check-arch: <stage>` header, every run, and the script exits 1 if either failed
(check-arch/README.md). Each case's id is its row in the case inventory.

Runs the installed script as a subprocess against the real LikeC4 and git, in a copy of the clean
fixture repository (conftest.arch_baseline).
"""

import pytest
from arch_repo import Sandbox, Workspace

DIFF_OF_AN_ARTIFACT = ("stdout", "diff --git a/docs/architecture/generated/")
UNRESOLVED_TAG = ("stderr", "no such item in the requirements tree")
LINK_BLOCK = ("stderr", "link(s) do not resolve")
DANGLING_LINK = (
    "stderr",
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


class TestCheckArchScript:
    """The installed script run over a copy of the fixture repository."""

    @pytest.fixture(autouse=True)
    def setup(self, sandbox: Sandbox, repo: Workspace):
        """Bind the sandbox and the fixture repository to the test.

        Args:
            sandbox: The sandbox the real LikeC4 runs under.
            repo: A fresh copy of the clean fixture repository.
        """
        self.sandbox = sandbox
        self.repo = repo

    def test_a_clean_repository_passes(self):
        """P45: both headers in order, the splice already current, the three success lines."""
        result = self.sandbox.run_check_arch(self.repo.root)

        reported = [line for line in result.stdout.splitlines() if line.startswith("check-arch: ")]
        assert result.returncode == 0, f"exit {result.returncode}; stderr: {result.stderr}"
        assert reported == [
            "check-arch: check_arch_model",
            "check-arch: Spliced 1 generated diagram(s) into docs/ARCHITECTURE.md (already current).",
            "check-arch: check_arch_trace",
            "check-arch: architecture → requirements holds: 2 tag application(s) on 2 of 3 "
            "element(s) and relationship(s), naming 2 accepted item(s).",
            "check-arch: requirements → architecture holds: all 2 accepted, active item(s) in an "
            "obliging tier are tagged, of 3 item(s) in the tree — 0 proposed, 0 retired and 1 "
            "verification item(s) are outside the population.",
            "check-arch: architecture links hold: 2 path link(s) resolve inside the repository.",
        ], f"stdout {result.stdout!r}"

    @pytest.mark.parametrize(("seeds", "markers"), WHOLE_RUN_FAILURES)
    def test_a_seeded_repository_fails_and_every_stage_reports(
        self, seeds: tuple[str, ...], markers: list[tuple[str, str]]
    ):
        """A seeded repository fails and every stage reports.

        Args:
            seeds: The defects to seed.
            markers: The (stream, text) pairs the run must show.
        """
        for seed in seeds:
            self.repo.seed(seed)

        result = self.sandbox.run_check_arch(self.repo.root)

        streams = {"stdout": result.stdout, "stderr": result.stderr}
        assert result.returncode == 1, f"exit {result.returncode}; stdout: {result.stdout}"
        for stream, text in markers:
            assert text in streams[stream], f"{stream} lacks {text!r}: {streams[stream]!r}"
