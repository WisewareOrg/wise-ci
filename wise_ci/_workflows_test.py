"""Specifies the one population and loader of GitHub Actions files: which tracked files, how read, which steps."""

from pathlib import Path

import pytest

from wise_ci import _workflows
from wise_ci._testing.repo import FixtureRepo, Untracked

TRACKED = "name: x\non: push\njobs: {}\n"


class TestPopulations:
    """`workflows` and `step_files` over a fixture repository of tracked and untracked files."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Create the fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    def test_a_tracked_workflow_at_the_top_of_the_workflows_directory_is_listed(self) -> None:
        """`a.yml` and `b.yaml` under `.github/workflows/` are the workflows."""
        self.repo.seed({".github/workflows/a.yml": TRACKED, ".github/workflows/b.yaml": TRACKED})

        found = _workflows.workflows(self.repo.root)

        assert sorted(found) == [".github/workflows/a.yml", ".github/workflows/b.yaml"], f"workflows was {found}"

    @pytest.mark.parametrize(
        ("path", "untracked"),
        [
            pytest.param(".github/workflows/sub/c.yml", False, id="a-subdirectory"),
            pytest.param(".github/workflows/d.yml", True, id="untracked"),
            pytest.param(".github/workflows/README.md", False, id="not-yaml"),
        ],
    )
    def test_a_file_that_is_not_a_tracked_top_level_workflow_is_not_listed(self, path: str, untracked: bool) -> None:
        """Only a tracked `.yml` or `.yaml` directly under `.github/workflows/` is a workflow.

        Args:
            path: The file's path.
            untracked: Whether the file is left untracked.
        """
        self.repo.seed({".github/workflows/a.yml": TRACKED, path: Untracked(TRACKED) if untracked else TRACKED})

        found = _workflows.workflows(self.repo.root)

        assert found == (".github/workflows/a.yml",), f"workflows was {found}"

    def test_the_step_files_hold_the_workflows_and_the_workflow_templates(self) -> None:
        """The workflows, and `workflow-templates/*.yml` and `*.yaml`."""
        listed = [".github/workflows/a.yml", "workflow-templates/x.yml", "workflow-templates/y.yaml"]
        self.repo.seed({path: TRACKED for path in listed})

        found = _workflows.step_files(self.repo.root)

        assert sorted(found) == sorted(listed), f"step_files was {found}"

    def test_the_step_files_hold_every_tracked_action_file_at_any_depth(self) -> None:
        """`action.yml` and `action.yaml`, at the root and below."""
        listed = ["action.yml", "a/action.yaml", "a/b/action.yml"]
        self.repo.seed({path: TRACKED for path in listed})

        found = _workflows.step_files(self.repo.root)

        assert sorted(found) == sorted(listed), f"step_files was {found}"

    def test_a_workflow_template_properties_file_is_not_a_step_file(self) -> None:
        """`workflow-templates/x.properties.json` holds no steps."""
        self.repo.seed({"workflow-templates/x.properties.json": "{}\n", "action.yml": TRACKED})

        found = _workflows.step_files(self.repo.root)

        assert found == ("action.yml",), f"step_files was {found}"


class TestLoad:
    """`load` over one tracked file's bytes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Create the fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    def test_a_mapping_is_returned(self) -> None:
        """A file holding a YAML mapping loads as that mapping."""
        self.repo.seed({"a.yml": "name: x\njobs:\n  b: {}\n"})

        loaded = _workflows.load(self.repo.root, "a.yml")

        assert loaded == {"name": "x", "jobs": {"b": {}}}, f"load was {loaded}"

    @pytest.mark.parametrize(
        "content",
        [
            pytest.param(b"\xff\xfe not utf-8", id="does-not-decode"),
            pytest.param("a: [unclosed\n", id="does-not-parse"),
            pytest.param("- a\n- b\n", id="a-list"),
        ],
    )
    def test_a_file_that_does_not_decode_parse_or_hold_a_mapping_loads_as_none(self, content: str | bytes) -> None:
        """Bytes that are not UTF-8, text that is not YAML and a YAML list each give `None`.

        Args:
            content: The file's content.
        """
        self.repo.seed({"a.yml": content})

        loaded = _workflows.load(self.repo.root, "a.yml")

        assert loaded is None, f"load was {loaded}"

    @pytest.mark.parametrize(
        ("scalar", "text", "line"),
        [
            pytest.param("x", "x", 5, id="plain-scalar-the-key-line"),
            pytest.param("|\n          x", "x\n", 6, id="block-scalar-the-line-after-the-indicator"),
        ],
    )
    def test_a_run_scalar_is_a_string_equal_to_its_text_that_knows_its_line(
        self, scalar: str, text: str, line: int
    ) -> None:
        """The `run:` value equals its text and its `line` is where the text starts.

        Args:
            scalar: The `run:` value as written in the file.
            text: The string the scalar holds.
            line: The 1-based line the text starts on.
        """
        self.repo.seed({"a.yml": f"on: push\njobs:\n  a:\n    steps:\n      - run: {scalar}\n"})
        document = _workflows.load(self.repo.root, "a.yml")
        assert document is not None, "the arranged file did not load"

        value = _workflows.steps(document)[0]["run"]

        assert isinstance(value, _workflows.Text), f"run was {type(value)}"
        assert value == text, f"run was {value!r}"
        assert value.line == line, f"run's line was {value.line}, expected {line}"


class TestSteps:
    """`steps` over documents the case constructs."""

    def test_the_steps_of_every_job_come_in_order(self) -> None:
        """The mappings under `jobs.*.steps`, job by job, in document order."""
        document = {"jobs": {"a": {"steps": [{"run": "one"}, {"run": "two"}]}, "b": {"steps": [{"run": "three"}]}}}

        found = _workflows.steps(document)

        assert found == ({"run": "one"}, {"run": "two"}, {"run": "three"}), f"steps was {found}"

    def test_the_steps_of_a_composite_action_are_under_runs(self) -> None:
        """The mappings under `runs.steps`."""
        document = {"runs": {"using": "composite", "steps": [{"run": "one"}]}}

        found = _workflows.steps(document)

        assert found == ({"run": "one"},), f"steps was {found}"

    def test_a_job_calling_a_reusable_workflow_has_no_steps(self) -> None:
        """A job with `uses:` and no `steps` gives none."""
        document = {"jobs": {"a": {"uses": "./.github/workflows/b.yml"}}}

        found = _workflows.steps(document)

        assert found == (), f"steps was {found}"

    def test_an_entry_that_is_not_a_mapping_is_left_out(self) -> None:
        """A string under `steps` is no step."""
        document = {"jobs": {"a": {"steps": ["stray", {"run": "one"}]}}}

        found = _workflows.steps(document)

        assert found == ({"run": "one"},), f"steps was {found}"
