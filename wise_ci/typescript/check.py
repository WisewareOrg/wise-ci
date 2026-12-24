"""Runs the org TypeScript standard over the tracked TypeScript and Svelte files; a tool's exit status decides."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
GLOBS = ("*.ts", "*.mts", "*.cts", "*.svelte")
CODEQL = {"language": "javascript-typescript", "build-mode": "none"}
file_set = partial(_steps.files, GLOBS)
# ESLint resolves its plugins from the config's own directory, so the shipped config is copied beside `node_modules`.
_STAGE = ("cp", "-t", "{npm}", "{pkg}/eslint.config.mjs")
# A tool reads the repository's `tsconfig.json` extended by the shipped options: `$1` is the shipped file, `$2` the
# repository's and `$3` more members of the configuration, which is a temporary file beside it, removed on exit.
_CONFIG = (
    "cfg=$(mktemp -p . wise-ci-XXXXXX.json) || exit 1; trap 'rm -f \"$cfg\"' EXIT\n"
    'printf \'{"extends": ["./%s", "%s"]%s}\' "$2" "$1" "$3" > "$cfg"\n'
)
# TS-11 holds on every file but a `*.config.*` file, whose default export TS-1 excepts.
_DECLARATIONS = (
    ', "compilerOptions": {"declaration": true, "isolatedDeclarations": true}'
    ', "exclude": ["**/*.config.ts", "**/*.config.mts", "**/*.config.cts"]'
)


def _in_project(command: str, more: str = "") -> tuple[str, ...]:
    """Build the step command that runs a tool over a `tsconfig.json` and the shipped options.

    Args:
        command: The shell line, which reads the configuration as `"$cfg"`.
        more: The members of the configuration beyond `extends`, written with a leading comma.

    Returns:
        The command, for an `each` step over the tracked `tsconfig.json` files.
    """
    return ("bash", "-c", _CONFIG + command, "_", "{pkg}/strict.json", "{file}", more)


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
    Step("tsc", _in_project('tsc --project "$cfg"'), PROJECT, each=True),
    Step("tsc declarations", _in_project('tsc --project "$cfg"', _DECLARATIONS), PROJECT, each=True),
    Step("svelte-check", _in_project('svelte-check --tsconfig "$cfg" --fail-on-warnings'), PROJECT, each=True),
    Step("knip", ("knip", "--config", "{pkg}/knip.json", "--include", "exports,nsExports,types,nsTypes"), LOCK),
    Step("vitest", ("./node_modules/.bin/vitest", "run", *_COVERAGE), VITEST, each=True),
    Step("npm audit", (*_NPM, "audit", "--package-lock-only"), LOCK, each=True),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, npm=True, anchor="tsconfig.json")
