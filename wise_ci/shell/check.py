"""Runs the org shell standard over the tracked `.sh` and `.bash` files; each tool's exit status is the verdict."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
GLOBS = ("*.sh", "*.bash")
TOOLS = ("aqua:koalaman/shellcheck", "aqua:mvdan/sh")
_OPTIONAL = "require-double-brackets,check-extra-masked-returns,check-set-e-suppressed"
STEPS = (
    Step("shellcheck", ("shellcheck", "--norc", "-x", f"--enable={_OPTIONAL}", "{files}")),
    Step("shfmt", ("shfmt", "-d", "-i", "2", "-ci", "-bn", "{files}")),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS)
