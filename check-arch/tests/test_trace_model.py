"""Specifies the boundary between LikeC4's `export json` and `check_arch_trace.read_model`, and the
trace stage `check_arch_trace.main` (check-arch/README.md), against the real LikeC4.

The boundary case exports one model carrying a tag on each of the four subject kinds, a tag on a
view, and a tag declared and used nowhere, then reads it with the real reader.
"""

import json
import re
import shutil
from pathlib import Path

import arch_repo
import pytest

from check_arch import check_arch_trace as trace
from check_arch import likec4
from sandbox import Sandbox

RICH_MODEL = """\
specification {
  element system
  deploymentNode host
  tag SYS001
  tag SRS001
  tag SYS003
  tag SRS003
  tag SYS099
  tag SYS777
  tag SYS002
  tag SRS002
}
model {
  a = system 'A' {
    #SYS001 #SYS002
    link ./in-element
    link https://example.com/a
  }
  b = system 'B'
  a -> b 'uses' {
    #SRS001
    link ../out-relation
  }
  b -> a {
    #SRS002
  }
}
deployment {
  prod = host 'Prod' {
    #SYS003
    link ./in-node
  }
  dr = host 'DR'
  prod -> dr 'replicates' {
    #SRS003
    link ./in-replicates
  }
}
views {
  view index {
    title 'Overview'
    link ./in-view
    #SYS777
    include *
  }
}
"""


class TestReadModel:
    def test_the_real_export_reads_into_the_expected_model(self, in_sandbox: Sandbox, tmp_path: Path):
        model_dir = tmp_path / "model"
        model_dir.mkdir()
        (model_dir / "model.likec4").write_text(RICH_MODEL)
        export = tmp_path / "export.json"
        likec4.run("export", "json", str(model_dir), "-o", str(export))

        model = trace.read_model(json.loads(export.read_text()))

        assert model.element_count == 2, f"element_count {model.element_count}"
        assert model.declared == frozenset({"SYS001", "SYS002", "SRS001", "SRS002", "SYS003", "SRS003", "SYS099", "SYS777"}), (
            f"declared {set(model.declared)!r}"
        )
        untitled = model.applied["SRS002"]
        assert len(untitled) == 1 and re.fullmatch(r"relationship '.+'", untitled[0]), (
            f"an untitled relationship was named {untitled!r}, want its key"
        )
        assert {tag: names for tag, names in model.applied.items() if tag != "SRS002"} == {
            "SYS001": ["element 'A'"],
            "SYS002": ["element 'A'"],
            "SRS001": ["relationship 'uses'"],
            "SYS003": ["deployment element 'Prod'"],
            "SRS003": ["deployment relationship 'replicates'"],
        }, f"applied {model.applied!r}"
        assert model.subject_count == 7, f"subject_count {model.subject_count}"
        assert model.tagged_subject_count == 5, f"tagged_subject_count {model.tagged_subject_count}"
        assert model.links == (
            trace.Link("element 'A'", "./in-element", "in-element"),
            trace.Link("relationship 'uses'", "../out-relation", (tmp_path / "out-relation").as_uri()),
            trace.Link("deployment element 'Prod'", "./in-node", "in-node"),
            trace.Link("deployment relationship 'replicates'", "./in-replicates", "in-replicates"),
            trace.Link("view 'Overview'", "./in-view", "in-view"),
        ), f"links {model.links!r}"


class TestTraceStage:
    """Runs the stage in-process under the sandbox, on a fresh copy of the clean fixture."""

    @pytest.fixture(autouse=True)
    def setup(self, repo: Path, capfd: pytest.CaptureFixture[str]):
        self.root = repo
        self.capfd = capfd

    def test_an_empty_model_directory_fails_at_the_no_element_guard(self):
        shutil.rmtree(self.root / "docs/architecture/model")
        (self.root / "docs/architecture/model").mkdir()

        code = trace.main(self.root)

        assert code == 1, f"the stage returned {code} on an empty model directory"
        err = self.capfd.readouterr().err
        assert "check-arch: the export names no element, so nothing here judged the model\n" in err, (
            f"stderr carried no guard line: {err!r}"
        )

    def test_a_clean_repository_passes_with_its_three_success_lines(self):
        code = trace.main(self.root)

        assert code == 0, f"the stage returned {code} on a clean repository"
        out = self.capfd.readouterr().out
        assert [line for line in out.splitlines() if line.startswith("check-arch: ")] == [
            (
                "check-arch: architecture → requirements holds: 2 tag application(s) on 2 of 3 "
                "element(s) and relationship(s), naming 2 accepted item(s)."
            ),
            (
                "check-arch: requirements → architecture holds: all 2 accepted, active item(s) in an "
                "obliging tier are tagged, of 3 item(s) in the tree — 0 proposed, 0 retired and 1 "
                "verification item(s) are outside the population."
            ),
            "check-arch: architecture links hold: 2 path link(s) resolve inside the repository.",
        ], f"stdout {out!r}"

    def test_a_model_that_does_not_validate_prints_the_validate_line_and_no_tag_noise(
        self,
    ):
        model = self.root / arch_repo.MODEL_FILE
        model.write_text(model.read_text().replace("a -> b", "a -> missing"))

        code = trace.main(self.root)

        assert code == 1, f"the stage returned {code} on a model with an undefined target"
        captured = self.capfd.readouterr()
        assert "check-arch: the model does not validate (likec4 exit 1)\n" in captured.err, (
            f"stderr carried no validate failure line: {captured.err!r}"
        )
        assert "tag(s)" not in captured.err + captured.out, f"a broken model was judged: {captured.err!r}"
        assert "holds" not in captured.out, f"stdout carried a success line: {captured.out!r}"
