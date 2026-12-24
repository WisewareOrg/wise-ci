"""Runs gitleaks over every commit of the repository; its exit status is the verdict."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
GLOBS = ("*",)
TOOLS = ("aqua:gitleaks/gitleaks",)
STEPS = (Step("gitleaks", ("gitleaks", "git", "--no-banner", "--redact", "--config", "{pkg}/gitleaks.toml", ".")),)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS)
