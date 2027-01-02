# typescript

Runs the org TypeScript standard over every tracked `*.ts`, `*.mts`, `*.cts` and `*.svelte` file: `eslint
--max-warnings 0` with [`eslint.config.mjs`](eslint.config.mjs) (the TypeScript parser reads `*.svelte`, `*.svelte.ts` and `*.svelte.js` files, as eslint-plugin-svelte's user guide gives), `prettier --check` with
[`prettier.json`](prettier.json), `tsc` and `svelte-check --fail-on-warnings` per tracked `tsconfig.json` through [`project.sh`](project.sh), each reading a
temporary configuration that extends the repository's and then [`strict.json`](strict.json), the standard's compiler options, so the options reach a Svelte
component's script too; a second `tsc` run adds `declaration` and `isolatedDeclarations` and leaves out the `*.config.ts`,
`*.config.mts` and `*.config.cts` files, the three globs added to the `exclude` that `tsc --showConfig` gives for the
repository's own,
`knip` with [`knip.json`](knip.json) per tracked `package-lock.json`, in that lock's directory (its `ignoreExportsUsedInFile` for `interface` and `type` passes an exported type used in its own file, as TS-1 requires a type an exported declaration names to be exported; it passes any such use, not only one in a signature; an unused type and any function, class or variable no module imports still fail),
the tests of Vitest and Playwright, judged by one coverage figure (below), and `npm audit` per tracked `package-lock.json`, then a line-length search and a UTF-8 decode over the tracked files (below).
Each tool's exit status is the
verdict. The tools are the exact versions in [`package.json`](package.json) and its lock, installed once per user by
`npm ci`; the repository's own dependencies are installed by `npm ci --ignore-scripts` per tracked `package-lock.json`,
before eslint, svelte-check, knip and the tests, and its `tsconfig.json` supplies the paths and libraries.
knip sees one lock's packages at a time, so an export used only by a package under another lock fails as unused; one
root workspace joins them. A `package.json` with no lock beside it, in no workspace of a tracked lock, is read by no knip
run and passes (#210 "typescript: a package no tracked lock covers passes without being read").
A repository tracking none of the suffixes has nothing to judge, and a file under no `tsconfig.json` is reported not judged.

## Type annotations

Two typescript-eslint rules are off for one reason: each rejects annotations that TS-11 requires on an exported declaration and the
`isolatedDeclarations` run enforces.

- `no-unnecessary-type-annotations`, of the `strict-type-checked` set, rejects `export const EPOCH: Date = new Date(0)`. It skips
  module-level declarations when the tsconfig it lints sets `isolatedDeclarations`, but the repository's tsconfig does not: only the
  check's second `tsc` run sets it. The rule also rejects annotations on local variables, which the Google TypeScript Style Guide
  leaves to the reviewer.
- `no-inferrable-types`, of the `stylistic-type-checked` set, rejects an exported `string` constant set to an interpolated template
  literal, the guide's own example of a required annotation. Its options, `ignoreParameters` and `ignoreProperties`, do not except an
  exported constant.

Review therefore holds the guide's rule that an unexported variable or a parameter initialized to a string, number or boolean
literal carries no annotation.

## Tests and coverage

[`product_coverage.py`](product_coverage.py) runs once per directory tracking a `vitest.config.*` or `vite.config.*`. A line or
branch of product code there that neither tool's tests reach fails, and so does a failing test.

1. Where the directory tracks a `playwright.config.*` too, Playwright runs first, with `--forbid-only`, over every tracked
   `*.spec.ts`, `*.spec.mts` and `*.spec.cts` file whose nearest directory at or above it tracking both configurations
   is this one, and no other directory runs it; with no such file it does not run. A nested package whose Playwright
   tests are to be measured in its own run needs its own `playwright.config.*`: without one, the outer directory runs
   them, and the run in the nested package, which never sees their coverage, fails what only they test. A
   configuration under another name, such as `playwright.policy.config.ts`, is not run.
2. Vitest runs next, with thresholds of 100 for each file. [`coverage-reporter.mjs`](coverage-reporter.mjs), loaded as a second
   reporter, hands it what Playwright's tests left, so Vitest maps, adds, prints and judges both
   ([ADR 0004 rev 1](../../docs/decisions/0004-vitest-joins-playwright-coverage.md)). `--passWithNoTests` is given only
   where no `*.test.*` file belongs to the directory, so a test file that holds no test fails.

**What a repository with Playwright tests provides.** `vite-plugin-istanbul` in its Vite configuration, and a fixture that
writes the page's `__coverage__` as JSON, in any number of files, to the folder `ISTANBUL_TEMP_DIR` names. The check sets that
variable, and `VITE_COVERAGE=true`, which the plugin reads, for the Playwright run. Playwright tests that leave no coverage,
or only empty records, fail.

**What counts.** Every tracked `*.ts`, `*.mts`, `*.cts` and `*.svelte` file, whether a test loads it and whatever the
repository's Vitest configuration says; a file no test loads is at 0%. A file is counted by the nearest directory at or above
it that tracks a Vitest or Vite configuration, and by no other. Not counted: test code
(LANG-17), `*.spec.*` files (TS-8), `*.d.ts` declaration files and `*.config.ts` files, the last two as in TS-1 and TS-11, a file
under a stated system location, and any untracked file. Under Vitest 4, a file outside Vitest's configured `root` fails with `Unknown Error` and is not
named, whether no test loads it or it holds only types. Where no file counts, Vitest runs without coverage.

**A Svelte file counts only in the form a browser runs.** Vitest in Node compiles a `.svelte` or `.svelte.ts` file for a server,
which leaves out event handlers and effects, so a test there counts for nothing toward that file. It still runs, and still fails
when it is wrong. `// @vitest-environment jsdom` at the top of the test file makes Vitest compile for a browser, as its browser
mode does; `jsdom` is then a development package of the repository. The cost is in ADR 0004 rev 1.

**The browser.** `playwright install chromium` runs in each directory tracking a `playwright.config.*`, at the version the
repository's locked Playwright names. A repository whose tests need another browser, or that uses Vitest's browser mode with no
`playwright.config.*`, installs its browser itself.

**Not judged**, which fails the run:

- `vitest` is not installed: the one that runs is the first `node_modules/.bin/vitest` from the directory upwards, never above
  the repository root. The same holds for `playwright` where a `playwright.config.*` is tracked.
- A `*.spec.ts`, `*.spec.mts` or `*.spec.cts` file outside the stated system locations has no directory at or above it that tracks both a Playwright
  configuration and a Vitest or Vite one, so nothing runs it. A test that a configuration's own `testMatch` or `include` leaves
  out is not noticed.

The step reads the three `[tests]` lists of the `wise-ci.toml` at the repository root. What each key means, and the entries that
fail, are in the [`python`](../python/README.md) README. For this check:

| `wise-ci.toml` key | What a file under it does here |
|---|---|
| `[tests] product-code` | Counts whatever its name, a `*.config.ts` or `*.spec.ts` included. A `*.spec.ts` stated here is not run as a test. |
| `[tests] test-code` | Is not counted, such as a build plugin. |
| `[tests] system` | Is not counted, and is run by neither tool. The repository's own job runs these tests. |

## What is not run

Not decided by a tool's exit status, and so not run: the exported-declaration rules (TS-5 export lists, the
type-in-signature rule), the TS-11 diagnostics of a `*.config.*` file other than the default export TS-1 excepts, the
`package-lock.json` at each workspace root and the install commands (TS-7), a test file not named `*.test.ts` (Vitest's
own `include` is the repository's), and the toolchain pin.

## Shared steps

The line-length (LANG-7) and UTF-8 (LANG-10) steps are the shared ones in [`../_steps.py`](../_steps.py); `rg` is
pinned in [`../_tools/mise.toml`](../_tools/mise.toml).

```sh
uv run --locked wise-ci typescript
```
