"""Specifies the workflow text a repository copies and the Renovate rule that keeps its tools current."""

import json
import re
from pathlib import Path

import pytest
import yaml

from wise_ci import _runner

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = sorted([*(ROOT / ".github" / "workflows").glob("*.yml"), *(ROOT / ".github" / "workflows").glob("*.yaml")])
MISE_STEP = "uses: jdx/mise-action@"
MISE_DEPENDENCY = "jdx/mise"


class TestRenovateReadsMise:
    """Ticket 170: Renovate reads the mise version of each workflow step."""

    @pytest.fixture(autouse=True)
    def renovate_rule(self) -> None:
        """Load the one custom manager that reads the mise version, as Renovate reads it."""
        managers = json.loads((ROOT / "renovate.json").read_text())["customManagers"]
        mise_managers = [manager for manager in managers if manager.get("depNameTemplate") == MISE_DEPENDENCY]
        assert len(mise_managers) == 1, f"expected one custom manager for {MISE_DEPENDENCY}, found {len(mise_managers)}"
        manager = mise_managers[0]
        self.pattern = re.compile(manager["matchStrings"][0].replace("(?<", "(?P<"), re.MULTILINE)
        self.file_pattern = re.compile(manager["managerFilePatterns"][0].strip("/"))

    @pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda path: path.name)
    def test_the_pattern_reads_every_mise_step_of_the_workflow(self, workflow: Path) -> None:
        """Every mise-action step of a workflow is matched by the pattern, in a file the manager reaches.

        Args:
            workflow: A workflow file under `.github/workflows`.
        """
        text = workflow.read_text()
        steps = text.count(MISE_STEP)
        relative = workflow.relative_to(ROOT).as_posix()

        matches = len(self.pattern.findall(text))

        assert matches == steps, (
            f"{relative} has {steps} mise-action steps and the Renovate pattern reads {matches}: "
            "a mise-action step the Renovate pattern does not read keeps its mise version forever"
        )
        assert steps == 0 or self.file_pattern.search(relative), (
            f"{relative} has mise-action steps but its path is outside the manager's managerFilePatterns, "
            "so Renovate never opens it"
        )

    def test_the_shipped_workflow_installs_its_tools_with_mise(self) -> None:
        """The shipped `wise-ci.yml` holds at least one mise-action step, so the pattern check is not vacuous."""
        text = (ROOT / ".github" / "workflows" / "wise-ci.yml").read_text()

        steps = text.count(MISE_STEP)

        assert steps >= 1, "wise-ci.yml has no mise-action step, so no repository's tools come from mise"


class TestShippedWorkflow:
    """Ticket 169: the shipped `wise-ci.yml` agrees with the runner on the SARIF directory and guards a cancel."""

    @pytest.fixture(autouse=True)
    def workflow(self) -> None:
        """Read the shipped `wise-ci.yml` as YAML."""
        self.jobs = yaml.safe_load((ROOT / ".github" / "workflows" / "wise-ci.yml").read_text())["jobs"]

    def with_values(self, action: str, key: str) -> list[str]:
        """Collect one `with:` value of every step, in any job, that uses an action.

        Args:
            action: The action's name, without its version.
            key: The `with:` key.

        Returns:
            The values, in job and step order.
        """
        steps = (step for job in self.jobs.values() for step in job["steps"])
        return [step.get("with", {}).get(key) for step in steps if str(step.get("uses", "")).startswith(f"{action}@")]

    @pytest.mark.parametrize(
        ("action", "key"),
        [
            pytest.param("github/codeql-action/analyze", "output", id="the-analyze-output"),
            pytest.param("actions/upload-artifact", "path", id="the-uploaded-path"),
        ],
    )
    def test_the_sarif_directory_is_the_runners(self, action: str, key: str) -> None:
        """The analyze step's `output:` and the upload step's `path:` each name the directory the runner reads.

        Args:
            action: The action whose step is read.
            key: The `with:` key naming the directory.
        """
        values = self.with_values(action, key)

        assert values, f"no step uses {action}, so nothing names the SARIF directory"
        assert set(values) == {f"${{{{ runner.temp }}}}/{_runner.SARIF_DIRECTORY}"}, f"{action} {key} values: {values}"

    def test_the_wise_ci_job_runs_after_the_legs_and_guards_a_cancelled_run(self) -> None:
        """The `wise-ci` job runs whatever its needs concluded, and its last step fails a cancelled run."""
        job = self.jobs["wise-ci"]

        assert job.get("if") == "${{ always() }}", f"the wise-ci job's if was {job.get('if')!r}"
        last = job["steps"][-1]
        assert (last.get("if"), last.get("run")) == ("${{ cancelled() }}", "exit 1"), f"the last step was {last}"
