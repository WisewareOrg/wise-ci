"""Specifies `check_arch_trace.resolve_links`, the link-target check (check-arch/README.md): a path
link resolves when its target exists and its realpath lies inside the repository.

Pure: temporary directories only, no node and no git. `Link.relative` is the form the real export
carries (test_trace_model.py proves it): a model-directory-relative path, or a `file://` URL.
"""

import os
from pathlib import Path

import pytest

from check_arch import check_arch_trace as trace


class TestResolveLinks:
    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path):
        self.root = tmp_path.resolve() / "repo"
        self.model_dir = self.root / "docs" / "architecture" / "model"
        self.model_dir.mkdir(parents=True)

    def test_workspace_relative_links_to_an_existing_file_and_directory_resolve(self):
        (self.model_dir / "sub").mkdir()
        (self.model_dir / "sub" / "file.txt").write_text("x")
        links = [
            trace.Link("element 'A'", "./sub/file.txt", "sub/file.txt"),
            trace.Link("element 'B'", "./sub", "sub"),
        ]

        problems = trace.resolve_links(links, self.model_dir, self.root)

        assert problems == [], f"problems {problems!r}"

    def test_a_file_url_link_to_an_existing_path_inside_the_repository_resolves(self):
        target = self.root / "src" / "dir with space"
        target.mkdir(parents=True)
        link = trace.Link("relationship 'uses'", "../../../src/dir%20with%20space", target.as_uri())

        problems = trace.resolve_links([link], self.model_dir, self.root)

        assert problems == [], f"problems {problems!r}"

    def test_dangling_links_each_get_one_problem_in_input_order(self):
        (self.model_dir / "real").mkdir()
        links = [
            trace.Link("element 'Z'", "./zzz", "zzz"),
            trace.Link("element 'R'", "./real", "real"),
            trace.Link("view 'Overview'", "./aaa/b", "aaa/b"),
            trace.Link("deployment element 'D'", "../../../gone", (self.root / "gone").as_uri()),
        ]

        problems = trace.resolve_links(links, self.model_dir, self.root)

        assert problems == [
            "element 'Z': link ./zzz does not exist (docs/architecture/model/zzz)",
            "view 'Overview': link ./aaa/b does not exist (docs/architecture/model/aaa/b)",
            "deployment element 'D': link ../../../gone does not exist (gone)",
        ], f"problems {problems!r}"

    def test_a_symlink_leaving_the_repository_is_reported_with_its_realpath(self):
        outside = self.root.parent / "outside"
        outside.mkdir()
        os.symlink(outside, self.model_dir / "escape")
        link = trace.Link("element 'A'", "./escape", "escape")

        problems = trace.resolve_links([link], self.model_dir, self.root)

        assert problems == [f"element 'A': link ./escape resolves outside the repository ({outside})"], (
            f"problems {problems!r}"
        )

    def test_no_links_resolve_to_no_problems(self):
        problems = trace.resolve_links([], self.model_dir, self.root)

        assert problems == [], f"problems {problems!r}"
