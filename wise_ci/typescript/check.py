"""Runs the org TypeScript standard over the tracked TypeScript and Svelte files; a tool's exit status decides."""

import re
from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step
from wise_ci._test_code import is_test_code

NAME = __name__.split(".")[1]
GLOBS = ("*.ts", "*.mts", "*.cts", "*.svelte")
CODEQL = {"language": "javascript-typescript", "build-mode": "none"}
file_set = partial(_steps.files, GLOBS)
# ESLint resolves its plugins from the config's own directory, so the shipped config is copied beside `node_modules`.
_STAGE = ("cp", "-t", "{npm}", "{pkg}/eslint.config.mjs")


def _in_project(tool: str) -> tuple[str, ...]:
    """Build the step command that runs a tool over a `tsconfig.json` and the shipped options.

    Args:
        tool: What `project.sh` runs: `tsc`, `declarations` or `svelte-check`.

    Returns:
        The command, for an `each` step over the tracked `tsconfig.json` files.
    """
    return ("bash", "{pkg}/project.sh", "{pkg}/strict.json", "{file}", tool)


PROJECT = (":(glob)**/tsconfig.json",)
TOOLS = ("aqua:BurntSushi/ripgrep",)
LOCK = (":(glob)**/package-lock.json",)
VITEST = (":(glob)**/vitest.config.*", ":(glob)**/vite.config.*")
_NPM = ("node", "{wheel}/lib/node_modules/npm/bin/npm-cli.js")
# Not shipped, so not product code: a declaration file (TS-11), a configuration file (TS-1) and a `*.spec.*` test (TS-8).
_NOT_PRODUCT = re.compile(r"\.(d\.[mc]?ts|config\.[mc]?ts|spec\.[mc]?ts)$")


def _is_product(path: str) -> bool:
    """Say whether a tracked path is product code, which the coverage run counts whether a test imports it or not.

    Args:
        path: The tracked path from the repository root.

    Returns:
        False for test code by the words of LANG-17, a declaration file, a `*.config.*` file and a `*.spec.*` file.
    """
    return not (_NOT_PRODUCT.search(path) or is_test_code(path, (), ()))


_COVERAGE = (
    "--coverage.enabled",
    "--coverage.provider=istanbul",
    "--coverage.include={counted}",
    "--coverage.exclude=",
    "--coverage.thresholds.lines=100",
    "--coverage.thresholds.branches=100",
)
STEPS = (
    Step("stage the shared configuration", _STAGE),
    Step("npm ci", (*_NPM, "ci", "--ignore-scripts"), LOCK, each=True),
    Step("eslint", ("eslint", "--config", "{npm}/eslint.config.mjs", "--max-warnings", "0", "{files}")),
    Step(
        "prettier",
        (
            "prettier",
            "--check",
            "--no-editorconfig",
            "--ignore-path",
            "/dev/null",
            "--config",
            "{pkg}/prettier.json",
            "--plugin",
            "{npm}/node_modules/prettier-plugin-svelte/plugin.js",
            "{files}",
        ),
    ),
    Step("tsc", _in_project("tsc"), PROJECT, each=True),
    Step("tsc declarations", _in_project("declarations"), PROJECT, each=True),
    Step("svelte-check", _in_project("svelte-check"), PROJECT, each=True),
    Step(
        "knip", ("knip", "--config", "{pkg}/knip.json", "--include", "exports,nsExports,types,nsTypes"), LOCK, each=True
    ),
    Step("vitest", ("node_modules/.bin/vitest", "run", *_COVERAGE), VITEST, each=True, counted=_is_product),
    Step("npm audit", (*_NPM, "audit", "--package-lock-only"), LOCK, each=True),
    _steps.LINE_LENGTH,
    _steps.UTF8,
)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS, npm=True, anchor="tsconfig.json")
