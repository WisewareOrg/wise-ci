"""Specifies the `check-arch` console script: it runs the model stage under a
`check-arch: <stage>` header and exits 1 if the stage failed (check-arch/README.md).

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
