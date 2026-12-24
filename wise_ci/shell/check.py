"""Runs the org shell standard over the tracked `.sh` and `.bash` files; each tool's exit status is the verdict."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
GLOBS = ("*.sh", "*.bash", "*.bats")
SCRIPTS = ("*.sh", "*.bash")
TOOLS = (
    "aqua:koalaman/shellcheck",
    "aqua:mvdan/sh",
    "aqua:bats-core/bats-core",
    "aqua:ast-grep/ast-grep",
    "aqua:BurntSushi/ripgrep",
)
_OPTIONAL = "require-double-brackets,check-extra-masked-returns,check-set-e-suppressed"
STEPS = (
    Step("shellcheck", ("shellcheck", "--norc", "-x", f"--enable={_OPTIONAL}", "{files}"), SCRIPTS),
    Step("shfmt", ("shfmt", "-d", "-i", "2", "-ci", "-bn", "{files}"), SCRIPTS),
    Step("bats", ("bats", "{files}"), ("*.bats",)),
    Step("ast-grep, script length", ("ast-grep", "scan", "--config", "{pkg}/sgconfig.yml", "{files}"), SCRIPTS),
    _steps.LINE_LENGTH,
    _steps.UTF8,
)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS)
