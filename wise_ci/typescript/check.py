"""Runs the org TypeScript standard over the tracked TypeScript and Svelte files; each tool's exit status is the verdict."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
GLOBS = ("*.ts", "*.mts", "*.cts", "*.svelte")
CODEQL = {"language": "javascript-typescript", "build-mode": "none"}
file_set = partial(_steps.files, GLOBS)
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
STEPS = (
    Step("stage the shared configuration", _STAGE),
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
    Step("tsc", ("tsc", "--project", "{file}", "--noEmit", *_STRICT), PROJECT, True),
    Step("svelte-check", ("svelte-check", "--fail-on-warnings"), ("*.svelte",)),
    Step("knip", ("knip", "--config", "{pkg}/knip.json", "--include", "exports,nsExports,types,nsTypes"), LOCK),
    Step(
        "npm audit", ("node", "{wheel}/lib/node_modules/npm/bin/npm-cli.js", "audit", "--package-lock-only"), LOCK, True
    ),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, npm=True)
