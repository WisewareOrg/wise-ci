"""Specifies `check_arch_model.splice`: it rewrites each `arch-export` marker pair of
docs/ARCHITECTURE.md from the generated artifact the pair names (check-arch/README.md).

Needs no node and no git: `splice(root)` reads and writes files under `root` only.
"""

import os
from pathlib import Path
from typing import NamedTuple

import pytest

from check_arch.check_arch_model import splice

ESCAPES = "escapes docs/architecture/"


class Result(NamedTuple):
    code: int
    out: str
    err: str


def begin(name: str) -> str:
    return f"<!-- arch-export:begin {name} -->"


def end(name: str) -> str:
    return f"<!-- arch-export:end {name} -->"


def region(name: str, content: str = "") -> str:
    return f"{begin(name)}{content}{end(name)}"


class TestSplice:
    """Each case builds its own document and artifacts under a tmp `root`."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]):
        self.root = tmp_path
        self.document = tmp_path / "docs" / "ARCHITECTURE.md"
        self.artifacts = tmp_path / "docs" / "architecture"
        self.document.parent.mkdir(parents=True)
        self.capsys = capsys

    def write_document(self, text: str) -> str:
        self.document.write_text(text, encoding="utf-8")
        return text

    def write_artifact(self, name: str, body: str) -> Path:
        path = self.artifacts / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        return path

    def run_splice(self) -> Result:
        code = splice(self.root)
        captured = self.capsys.readouterr()
        return Result(code, captured.out, captured.err)

    def assert_fails_with(self, result: Result, message: str, document_before: str) -> None:
        assert result.code == 1, f"splice returned {result.code}, expected 1 for: {message}"
        assert result.err == f"check-arch: {message}\n", (
            f"stderr was {result.err!r}, expected exactly the failure line for: {message}"
        )
        assert result.out == "", f"stdout was {result.out!r}, expected nothing on a failure"
        assert self.document.read_text(encoding="utf-8") == document_before, (
            "a failing splice must leave the document untouched"
        )

    def test_a_missing_document_fails_naming_it(self):
        result = self.run_splice()

        assert result.code == 1, f"splice returned {result.code}, expected 1 for a missing document"
        assert result.err == "check-arch: docs/ARCHITECTURE.md not found\n", (
            f"stderr was {result.err!r}, expected the not-found line"
        )
        assert result.out == "", f"stdout was {result.out!r}, expected nothing on a failure"

    def test_f1_a_document_with_no_markers_fails(self):
        before = self.write_document("# Architecture\n\nno markers here\n")

        result = self.run_splice()

        self.assert_fails_with(
            result, "no arch-export markers found in docs/ARCHITECTURE.md", before
        )

    def test_f2_an_odd_number_of_markers_fails(self):
        self.write_artifact("generated/a.mmd", "graph TB\n")
        before = self.write_document(f"{begin('generated/a.mmd')}\n")

        result = self.run_splice()

        self.assert_fails_with(
            result, "odd number of arch-export markers — an unpaired begin or end", before
        )

    def test_f3_an_end_marker_before_its_begin_fails(self):
        self.write_artifact("generated/a.mmd", "graph TB\n")
        before = self.write_document(f"{end('generated/a.mmd')}\n{begin('generated/a.mmd')}\n")

        result = self.run_splice()

        self.assert_fails_with(
            result,
            "malformed marker pair: 'end generated/a.mmd' followed by 'begin generated/a.mmd'",
            before,
        )

    def test_f3_a_pair_naming_two_artifacts_fails(self):
        self.write_artifact("generated/a.mmd", "graph TB\n")
        self.write_artifact("generated/b.mmd", "graph TB\n")
        before = self.write_document(f"{begin('generated/a.mmd')}\n{end('generated/b.mmd')}\n")

        result = self.run_splice()

        self.assert_fails_with(
            result,
            "malformed marker pair: 'begin generated/a.mmd' followed by 'end generated/b.mmd'",
            before,
        )

    def test_f4_a_marker_naming_a_path_above_the_artifact_root_fails(self):
        (self.root / "docs" / "outside.mmd").write_text("graph TB\n")
        before = self.write_document(region("../outside.mmd", "\n"))

        result = self.run_splice()

        self.assert_fails_with(result, f"../outside.mmd: {ESCAPES}", before)

    def test_f5_a_marker_naming_an_artifact_that_does_not_exist_fails(self):
        before = self.write_document(region("generated/missing.mmd", "\n"))

        result = self.run_splice()

        self.assert_fails_with(
            result,
            "generated/missing.mmd: no such generated artifact under docs/architecture/",
            before,
        )

    def test_f6_an_artifact_that_is_a_symlink_out_of_the_root_fails(self):
        outside = self.root / "outside.mmd"
        outside.write_text("graph TB\n")
        link = self.artifacts / "generated" / "link.mmd"
        link.parent.mkdir(parents=True)
        link.symlink_to(outside)
        before = self.write_document(region("generated/link.mmd", "\n"))

        result = self.run_splice()

        self.assert_fails_with(
            result,
            "generated/link.mmd: resolves outside docs/architecture/ through a symlink",
            before,
        )

    def test_f7_an_artifact_that_is_a_directory_fails(self):
        (self.artifacts / "generated" / "dir.mmd").mkdir(parents=True)
        before = self.write_document(region("generated/dir.mmd", "\n"))

        result = self.run_splice()

        self.assert_fails_with(result, "generated/dir.mmd: is not a regular file", before)

    @pytest.mark.parametrize("fence", ["```", "  ```"], ids=["column-0", "indented"])
    def test_f8_an_artifact_holding_a_fence_marker_fails(self, fence: str):
        self.write_artifact("generated/fenced.mmd", f"graph TB\n{fence}\nnot a diagram\n")
        before = self.write_document(region("generated/fenced.mmd", "\n"))

        result = self.run_splice()

        self.assert_fails_with(
            result,
            "generated/fenced.mmd: contains a ``` fence marker, which would break the generated fence",
            before,
        )

    def test_a_well_formed_pair_is_rewritten_from_its_artifact(self):
        self.write_artifact("generated/a.mmd", "graph TB\n  A --> B")
        self.write_document(
            f"# Title\n\n{begin('generated/a.mmd')}\nhand-edited stale body\n"
            f"{end('generated/a.mmd')}\n\ntail\n"
        )

        result = self.run_splice()

        assert result.code == 0, f"splice returned {result.code}; stderr: {result.err!r}"
        assert self.document.read_text(encoding="utf-8") == (
            f"# Title\n\n{begin('generated/a.mmd')}\n\n```mermaid\ngraph TB\n  A --> B\n```\n\n"
            f"{end('generated/a.mmd')}\n\ntail\n"
        ), "the region between the markers must hold the artifact in a mermaid fence"
        line = result.out.splitlines()[0]
        assert line.startswith(
            "check-arch: Spliced 1 generated diagram(s) into docs/ARCHITECTURE.md"
        ), f"the count line was {line!r}, expected 1 diagram"
        assert "already current" not in line, "a splice that changed the document is not current"

    def test_two_pairs_are_both_rewritten_and_counted(self):
        self.write_artifact("generated/a.mmd", "graph TB\n  A\n")
        self.write_artifact("generated/b.mmd", "graph LR\n  B\n")
        self.write_document(
            f"{region('generated/a.mmd', chr(10))}\nbetween\n{region('generated/b.mmd', chr(10))}\n"
        )

        result = self.run_splice()

        assert result.code == 0, f"splice returned {result.code}; stderr: {result.err!r}"
        assert self.document.read_text(encoding="utf-8") == (
            f"{begin('generated/a.mmd')}\n\n```mermaid\ngraph TB\n  A\n```\n\n{end('generated/a.mmd')}"
            f"\nbetween\n"
            f"{begin('generated/b.mmd')}\n\n```mermaid\ngraph LR\n  B\n```\n\n{end('generated/b.mmd')}\n"
                ), "both regions must be rewritten and the text between them kept"
        assert result.out.splitlines()[0].startswith(
            "check-arch: Spliced 2 generated diagram(s) into docs/ARCHITECTURE.md"
        ), f"the count line was {result.out.splitlines()[0]!r}, expected 2 diagrams"

    def test_an_artifact_in_a_subdirectory_is_spliced(self):
        self.write_artifact("generated/sub/deep.mmd", "graph TB\n  Deep\n")
        self.write_document(region("generated/sub/deep.mmd", "\n"))

        result = self.run_splice()

        assert result.code == 0, f"splice returned {result.code}; stderr: {result.err!r}"
        assert "graph TB\n  Deep\n" in self.document.read_text(encoding="utf-8"), (
            "the subdirectory artifact must appear in the document"
        )

    def test_a_second_run_reports_already_current_and_does_not_write(self):
        self.write_artifact("generated/a.mmd", "graph TB\n  A\n")
        self.write_document(region("generated/a.mmd", "\n"))
        self.run_splice()
        os.utime(self.document, ns=(1, 1))
        spliced = self.document.read_bytes()

        result = self.run_splice()

        assert result.code == 0, f"splice returned {result.code}; stderr: {result.err!r}"
        assert "already current" in result.out.splitlines()[0], (
            f"the second run's line was {result.out.splitlines()[0]!r}, expected already current"
        )
        assert self.document.read_bytes() == spliced, "the second run must not change the document"
        assert self.document.stat().st_mtime_ns == 1, "an unchanged document must not be rewritten"

    def test_backticks_in_the_middle_of_a_line_are_not_a_fence_marker(self):
        self.write_artifact("generated/a.mmd", "graph TB\n  A[\"uses ```code``` here\"]\n")
        self.write_document(region("generated/a.mmd", "\n"))

        result = self.run_splice()

        assert result.code == 0, f"splice returned {result.code}; stderr: {result.err!r}"
        assert 'A["uses ```code``` here"]' in self.document.read_text(encoding="utf-8"), (
            "mid-line backticks must reach the document"
        )
