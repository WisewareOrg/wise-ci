"""Runs zizmor and actionlint over the tracked workflow files; each tool's exit status is the verdict."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
GLOBS = (".github/workflows/*.yml", ".github/workflows/*.yaml")
TOOLS = ("aqua:zizmorcore/zizmor", "aqua:rhysd/actionlint", "aqua:koalaman/shellcheck")
STEPS = (
    Step("zizmor", ("zizmor", "--offline", "--no-config", "--strict-collection", "--persona=pedantic", "{files}")),
    Step("actionlint", ("actionlint", "{files}")),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS)
