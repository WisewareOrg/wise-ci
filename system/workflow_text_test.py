"""Specifies the workflow text a repository copies and the Renovate rule that keeps its tools current."""

import json
import re
from pathlib import Path

import pytest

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
