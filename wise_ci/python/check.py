"""Runs the org Python standard over the tracked `.py` files; each tool's exit status is the verdict."""

import sys
from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
GLOBS = ("*.py",)
CODEQL = {"language": "python", "build-mode": "none"}
file_set = partial(_steps.files, GLOBS)

TOOLS = ("aqua:BurntSushi/ripgrep",)
# `$1` is this interpreter. Each advisory the repository records in `wise-ci.toml` becomes one `--ignore-vuln`; a record
# missing a field ends the step. Word splitting is the point, so globbing is off.
_AUDIT = (
    'set -fo pipefail; recorded=$("$1" -c "import sys; from wise_ci.python.advisories import main; sys.exit(main())")'
    ' || exit 1; ignore=(); for advisory in $recorded; do ignore+=(--ignore-vuln "$advisory"); done;'
    " uv export --locked --no-emit-project --no-hashes -q"
    ' | pip-audit -r /dev/stdin -s pypi --no-deps --disable-pip "${ignore[@]}"'
)
_COVERAGE = "import sys; from wise_ci.python.product_coverage import main; sys.exit(main(sys.argv[1]))"
# mise keeps the lock of a tool it installs from PyPI under `.mise`; it is no project of the repository.
LOCK = (":(glob)**/uv.lock", ":(exclude,glob)**/.mise/**")
STEPS = (
    Step("ruff check", ("ruff", "check", "--config", "{pkg}/ruff.toml", "{files}")),
    Step("ruff format", ("ruff", "format", "--check", "--config", "{pkg}/ruff.toml", "{files}")),
    Step("interrogate", ("interrogate", "--config", "{pkg}/docstrings.toml", "-vv", "--omit-covered-files", "{files}")),
    Step("pydoclint", ("pydoclint", "--config={pkg}/docstrings.toml", "{files}")),
    Step("pytest", (sys.executable, "-c", _COVERAGE, "{pkg}/coverage.toml"), LOCK, each=True),
    # After the tests, whose `uv run --locked` syncs the environment ty reads.
    Step("ty", ("ty", "check", "--config-file", "{pkg}/ty.toml", "--python", ".venv")),
    _steps.LINE_LENGTH,
    _steps.UTF8,
    Step("uv lock", ("uv", "lock", "--check"), LOCK, each=True),
    Step("pip-audit", ("bash", "-c", _AUDIT, "_", sys.executable), LOCK, each=True),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS, anchor="uv.lock")
