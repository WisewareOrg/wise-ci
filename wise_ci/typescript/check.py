"""Runs the org TypeScript standard over the tracked TypeScript and Svelte files; a tool's exit status is its verdict."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
GLOBS = ("*.ts", "*.mts", "*.cts", "*.svelte")
CODEQL = {"language": "javascript-typescript", "build-mode": "none"}
file_set = partial(_steps.files, GLOBS)
# ESLint resolves its plugins from the config's own directory, so the shipped config is copied beside `node_modules`.
_STAGE = ("cp", "-t", "{npm}", "{pkg}/eslint.config.mjs")
_STRICT = (
    "--strict",
    "--noUncheckedIndexedAccess",
    "--exactOptionalPropertyTypes",
    "--noImplicitReturns",
    "--noFallthroughCasesInSwitch",
    "--noImplicitOverride",
    "--noPropertyAccessFromIndexSignature",
    "--noUnusedLocals",
    "--noUnusedParameters",
    "--allowUnreachableCode",
    "false",
    "--allowUnusedLabels",
    "false",
)
PROJECT = (":(glob)**/tsconfig.json",)
LOCK = (":(glob)**/package-lock.json",)
VITEST = (":(glob)**/vitest.config.*", ":(glob)**/vite.config.*")
_NPM = ("node", "{wheel}/lib/node_modules/npm/bin/npm-cli.js")
_COVERAGE = (
    "--coverage.enabled",
    "--coverage.provider=istanbul",
    "--coverage.thresholds.lines=100",
    "--coverage.thresholds.branches=100",
)
_VITEST = (
    'if [ -x node_modules/.bin/vitest ]; then exec node_modules/.bin/vitest run "$@";'
    " else echo 'vitest is not installed here'; fi"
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
    Step("tsc", ("tsc", "--project", "{file}", "--noEmit", *_STRICT), PROJECT, each=True),
    Step("svelte-check", ("svelte-check", "--fail-on-warnings"), ("*.svelte",)),
    Step("knip", ("knip", "--config", "{pkg}/knip.json", "--include", "exports,nsExports,types,nsTypes"), LOCK),
    Step("vitest", ("bash", "-c", _VITEST, "_", *_COVERAGE), VITEST, each=True),
    Step("npm audit", (*_NPM, "audit", "--package-lock-only"), LOCK, each=True),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, npm=True)
