"""Specifies `check_arch_model.main`, the model stage, against the real LikeC4 and the real git
(check-arch/README.md): validate, regenerate `generated/` from a cleared directory, splice, then
fail on any difference from `HEAD` under docs/architecture/ and docs/ARCHITECTURE.md.

Each case runs in its own copy of the clean fixture repository (conftest.arch_baseline): a failing
run leaves `--intent-to-add` entries in the index, so a copy is never reused.
"""

import re
from pathlib import Path
from typing import NamedTuple

import arch_repo
import pytest

from check_arch import check_arch_model
from sandbox import Sandbox


class IndexState(NamedTuple):
    staged: str
    names: str


class TestModelStage:
    """Runs the stage in-process under the sandbox, on a fresh copy of the baseline."""

    @pytest.fixture(autouse=True)
    def setup(self, repo: Path, capfd: pytest.CaptureFixture[str]):
        self.root = repo
        self.capfd = capfd

    def index_state(self) -> IndexState:
        return IndexState(
            staged=arch_repo.git(self.root, "ls-files", "-s"),
            names=arch_repo.git(self.root, "diff", "--cached", "--name-only"),
        )

    def generated_snapshot(self) -> dict[str, bytes]:
        generated = self.root / "docs" / "architecture" / "generated"
        return {path.name: path.read_bytes() for path in sorted(generated.iterdir())}

    def test_a_clean_repository_passes_and_leaves_the_index_unchanged(self):
        before = self.index_state()

        code = check_arch_model.main(self.root)

        assert code == 0, f"the stage returned {code} on a clean repository"
        assert self.index_state() == before, "a passing run must leave the index as it found it"

    @pytest.mark.parametrize(
        ("seed", "diffed_path"),
        [
            ("stale-artifact", "docs/architecture/generated/index.mmd"),
            ("uncommitted-artifact", "docs/architecture/generated/index.mmd"),
            ("orphan", "docs/architecture/generated/stale.mmd"),
            ("stale-doc", "docs/ARCHITECTURE.md"),
        ],
    )
    def test_a_seeded_defect_fails_the_stage_with_a_diff_of_its_path(
        self, seed: str, diffed_path: str
    ):
        arch_repo.SEEDS[seed](self.root)

        code = check_arch_model.main(self.root)

        assert code == 1, f"the stage returned {code} on the {seed} defect, expected 1"
        out = self.capfd.readouterr().out
        assert f"diff --git a/{diffed_path} b/{diffed_path}" in out, (
            f"stdout carried no diff of {diffed_path} for the {seed} defect: {out!r}"
        )

    def test_a_stale_artifact_is_reported_as_a_diff_of_the_generated_file(self):
        arch_repo.SEEDS["stale-artifact"](self.root)

        check_arch_model.main(self.root)

        out = self.capfd.readouterr().out
        assert "diff --git a/docs/architecture/generated/" in out, (
            f"stdout carried no diff of the generated file: {out!r}"
        )

    def test_a_model_that_does_not_validate_fails_before_generated_is_touched(self):
        model = self.root / arch_repo.MODEL_FILE
        model.write_text(model.read_text().replace("a -> b", "a -> missing"))
        (self.root / "docs/architecture/generated/keep.mmd").write_text("kept\n")
        before = self.generated_snapshot()

        code = check_arch_model.main(self.root)

        assert code == 1, f"the stage returned {code} on a model with an undefined target"
        err = self.capfd.readouterr().err
        assert re.search(r"^check-arch: the model does not validate \(likec4 exit \d+\)$", err, re.M), (
            f"stderr carried no validate failure line: {err!r}"
        )
        assert self.generated_snapshot() == before, "validate must fail before generated/ is cleared"

    def test_a_document_without_markers_fails_at_the_splice(self):
        (self.root / arch_repo.DOCUMENT).write_text("# Architecture\n\nno markers\n")

        code = check_arch_model.main(self.root)

        assert code == 1, f"the stage returned {code} on a document with no markers"
        err = self.capfd.readouterr().err
        assert "check-arch: no arch-export markers found in docs/ARCHITECTURE.md\n" in err, (
            f"stderr carried no splice failure line: {err!r}"
        )
