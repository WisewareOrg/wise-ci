"""Runs the org TypeScript standard over the tracked TypeScript and Svelte files; a tool's exit status decides."""

import sys
from functools import partial

from wise_ci import _steps
from wise_ci._runner import Verdict
from wise_ci._steps import Step
from wise_ci.typescript.product_coverage import GLOBS, PLAYWRIGHT_CONFIGS, VITEST_CONFIGS, unrun_specs

NAME = __name__.split(".")[1]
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
PLAYWRIGHT = tuple(f":(glob)**/{name}" for name in PLAYWRIGHT_CONFIGS)
VITEST = tuple(f":(glob)**/{name}" for name in VITEST_CONFIGS)
_NPM = ("node", "{wheel}/lib/node_modules/npm/bin/npm-cli.js")
_COVERAGE = "import sys; from wise_ci.typescript.product_coverage import main; sys.exit(main())"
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
    Step("chromium", ("node_modules/.bin/playwright", "install", "chromium"), PLAYWRIGHT, each=True),
    Step("coverage", (sys.executable, "-c", _COVERAGE), VITEST, each=True, needs="node_modules/.bin/vitest"),
    Step("npm audit", (*_NPM, "audit", "--package-lock-only"), LOCK, each=True),
    _steps.LINE_LENGTH,
    _steps.UTF8,
)


def main() -> Verdict:
    """Run the steps, and name the Playwright tests none of them ran.

    Returns:
        The steps' verdict, a pass becoming NOT_JUDGED when a tracked `*.spec.*` file is run by no step.
    """
    verdict = _steps.run(NAME, GLOBS, STEPS, TOOLS, npm=True, anchor="tsconfig.json")
    unrun = unrun_specs()
    for path in unrun:
        print(f"{NAME}: not judged, no playwright.config.* beside a Vitest or Vite configuration at or above {path}")
    return Verdict.NOT_JUDGED if unrun and verdict is Verdict.PASSED else verdict
