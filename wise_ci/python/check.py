"""Runs the org Python standard over the tracked `.py` files; each tool's exit status is the verdict."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
GLOBS = ("*.py",)
CODEQL = {"language": "python", "build-mode": "none"}
file_set = partial(_steps.files, GLOBS)

_AUDIT = (
    "set -o pipefail; uv export --locked --no-emit-project --no-hashes -q"
    " | pip-audit -r /dev/stdin -s pypi --no-deps --disable-pip"
)
LOCK = (":(glob)**/uv.lock",)
STEPS = (
    Step("ruff check", ("ruff", "check", "--config", "{pkg}/ruff.toml", "{files}")),
    Step("ruff format", ("ruff", "format", "--check", "--config", "{pkg}/ruff.toml", "{files}")),
    Step("interrogate", ("interrogate", "--config", "{pkg}/docstrings.toml", "-vv", "--omit-covered-files", "{files}")),
    Step("pydoclint", ("pydoclint", "--config={pkg}/docstrings.toml", "{files}")),
    Step(
        "pytest", ("uv", "run", "--locked", "pytest", "--cov", "--cov-branch", "--cov-fail-under=100"), LOCK, each=True
    ),
    # After pytest, whose `uv run --locked` syncs the environment ty reads.
    Step("ty", ("ty", "check", "--config-file", "{pkg}/ty.toml", "--python", ".venv")),
    Step("uv lock", ("uv", "lock", "--check"), LOCK, each=True),
    Step("pip-audit", ("bash", "-c", _AUDIT), LOCK, each=True),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, anchor="uv.lock")
