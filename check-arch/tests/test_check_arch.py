"""Specifies the `check-arch` console script: it runs the model stage and then the trace stage,
each under a `check-arch: <stage>` header, every run, and exits 1 if either failed
(check-arch/README.md).

Runs the installed script as a subprocess against the real LikeC4 and git, in a copy of the clean
fixture repository (conftest.arch_baseline).
"""

from pathlib import Path

import arch_repo
import pytest

from sandbox import Sandbox


class TestCheckArchScript:
    @pytest.fixture(autouse=True)
    def setup(self, sandbox: Sandbox, repo: Path):
        self.sandbox = sandbox
        self.root = repo

    def test_a_clean_repository_exits_zero_with_the_stage_header_and_already_current(
        self,
    ):
        result = self.sandbox.run_check_arch(self.root, **arch_repo.GIT_ENV)

        assert result.returncode == 0, f"exit {result.returncode}; stderr: {result.stderr}"
        assert "check-arch: check_arch_model" in result.stdout.splitlines(), (
            f"stdout carried no stage header line: {result.stdout!r}"
        )
        assert "already current" in result.stdout, (
            f"stdout did not report the splice as already current: {result.stdout!r}"
        )

    def test_a_stale_artifact_exits_one(self):
        arch_repo.SEEDS["stale-artifact"](self.root)

        result = self.sandbox.run_check_arch(self.root, **arch_repo.GIT_ENV)

        assert result.returncode == 1, f"exit {result.returncode}; stdout: {result.stdout}"

    def test_a_clean_repository_runs_the_trace_stage_after_the_model_stage_and_prints_its_lines(
        self,
    ):
        result = self.sandbox.run_check_arch(self.root, **arch_repo.GIT_ENV)

        assert result.returncode == 0, f"exit {result.returncode}; stderr: {result.stderr}"
        lines = result.stdout.splitlines()
        assert "check-arch: check_arch_trace" in lines, f"no trace header: {result.stdout!r}"
        assert lines.index("check-arch: check_arch_model") < lines.index("check-arch: check_arch_trace"), (
            f"stage headers out of order: {result.stdout!r}"
        )
        for direction in ("architecture → requirements", "requirements → architecture"):
            assert any(line.startswith(f"check-arch: {direction} holds") for line in lines), (
                f"no '{direction} holds' success line: {result.stdout!r}"
            )
        assert "check-arch: architecture links hold: 2 path link(s) resolve inside the repository." in lines, (
            f"no links success line: {result.stdout!r}"
        )

    @pytest.mark.parametrize(
        ("seeds", "model_stage_reports"),
        [
            pytest.param(("trace",), False, id="trace defect alone"),
            pytest.param(("stale-artifact", "trace"), True, id="model and trace defects"),
        ],
    )
    def test_the_workflow_seeds_fail_the_run_and_each_stage_still_reports(
        self, seeds: tuple[str, ...], model_stage_reports: bool
    ):
        for seed in seeds:
            arch_repo.SEEDS[seed](self.root)

        result = self.sandbox.run_check_arch(self.root, **arch_repo.GIT_ENV)

        assert result.returncode == 1, f"exit {result.returncode}; stdout: {result.stdout}"
        assert "no such item in the requirements tree" in result.stderr, f"no trace-stage marker: {result.stderr!r}"
        reported = "diff --git a/docs/architecture/generated/" in result.stdout
        assert reported == model_stage_reports, (
            f"model-stage marker present={reported}, expected {model_stage_reports}: {result.stdout!r}"
        )

    def test_every_seed_together_fails_the_run_and_the_links_marker_is_in_the_output(self):
        for seed in arch_repo.SEEDS:
            arch_repo.SEEDS[seed](self.root)

        result = self.sandbox.run_check_arch(self.root, **arch_repo.GIT_ENV)

        assert result.returncode == 1, f"exit {result.returncode}; stdout: {result.stdout}"
        assert "link(s) do not resolve" in result.stderr, f"no links marker: {result.stderr!r}"
        assert "  element 'A': link ./missing does not exist (docs/architecture/model/missing)\n" in (
            result.stderr
        ), f"no dangling-link line: {result.stderr!r}"
