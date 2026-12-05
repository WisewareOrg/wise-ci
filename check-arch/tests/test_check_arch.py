"""Specifies the `check-arch` console script: it runs the model stage and then the trace stage,
each under a `check-arch: <stage>` header, every run, and exits 1 if either failed
(check-arch/README.md).

Runs the installed script as a subprocess against the real LikeC4 and git, in a copy of the clean
fixture repository (conftest.arch_baseline).
"""

import shutil
from pathlib import Path

import arch_repo
import pytest

from sandbox import Sandbox


class TestCheckArchScript:
    @pytest.fixture(autouse=True)
    def setup(self, sandbox: Sandbox, arch_baseline: Path, tmp_path: Path):
        self.sandbox = sandbox
        self.root = tmp_path / "repo"
        shutil.copytree(arch_baseline, self.root, symlinks=True)

    def test_a_clean_repository_exits_zero_with_the_stage_header_and_already_current(self):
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
        assert lines.index("check-arch: check_arch_model") < lines.index(
            "check-arch: check_arch_trace"
        ), f"stage headers out of order: {result.stdout!r}"
        assert (
            "check-arch: architecture → requirements holds: 2 tag application(s) on 2 of 3 "
            "element(s) and relationship(s), naming 2 accepted item(s)."
        ) in lines, f"no first success line: {result.stdout!r}"
        assert (
            "check-arch: requirements → architecture holds: all 2 accepted, active item(s) "
            "in an obliging tier are tagged, of 3 item(s) in the tree — 0 proposed, 0 retired "
            "and 1 verification item(s) are outside the population."
        ) in lines, f"no second success line: {result.stdout!r}"

    def test_the_workflow_seeds_fail_the_run_and_each_stage_still_reports(self):
        arch_repo.SEEDS["stale-artifact"](self.root)
        arch_repo.SEEDS["trace"](self.root)

        result = self.sandbox.run_check_arch(self.root, **arch_repo.GIT_ENV)

        assert result.returncode == 1, f"exit {result.returncode}; stdout: {result.stdout}"
        assert "diff --git a/docs/architecture/generated/" in result.stdout, (
            f"no model-stage marker: {result.stdout!r}"
        )
        assert "no such item in the requirements tree" in result.stderr, (
            f"no trace-stage marker: {result.stderr!r}"
        )

