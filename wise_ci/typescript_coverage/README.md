# typescript_coverage

Runs each TypeScript project's own Vitest measured and judges that it reaches all of the project's product code. A run is
six parts under a `typescript_coverage: <name>` header, in this order: `locations`, `install`, `tests`, `skips`, `system
tier`, `reach`; a clean part prints nothing but npm's own text under `install`, a stated location that is unusable stops the
check after `locations`, and an install that is not judged stops it after `install`. The verdict is not judged if any part
could not judge, else failed if any part failed. A repository tracking no `*.ts`, `*.mts`, `*.cts` or `*.svelte` file has
nothing to judge. A **project** and the file set are [`typescript`](../typescript/README.md)'s; each project is run from
its own directory.

## The parts

- **`locations`**: `[tests] system` of `wise-ci.toml` names the system-tier files and directories, and `[tests]
  product-code` the files that are product code whatever their names say. Each must hold a tracked file. The check
  requires `[tests] system`, and states `not judged` without it.
- **`install`**: each project's own `npm ci`, from the project's directory, under the caller's environment without
  `GITHUB_TOKEN`, install scripts on, the repository's own Node and npm on `PATH`. No `npm` on `PATH`, or `npm ci`
  failing, is not judged, and so is a project that does not declare `@vitest/coverage-istanbul`, which Vitest resolves from
  the project and must match its version: `not judged: <dir>: @vitest/coverage-istanbul is not installed in the project`.
  `typescript` installs separately, so a run installs each project twice, which keeps a check's verdict from depending on
  which ran first.
- **`tests`** (TS-8): the project's own Vitest, `node node_modules/vitest/vitest.mjs run`, with the coverage settings
  imposed by flags, so the project's own coverage configuration, its provider included, governs nothing:
  `--coverage.provider=istanbul`, `--coverage.include` each file of the product code and of the stated locations, the
  JSON coverage reporter and the JSON test reporter into a temporary directory, an `--exclude` for each file under a
  stated location, and, as positional filters, every tracked `*.test.ts` file of the project outside the stated
  locations. A `*.spec.ts` file is a browser test of the system tier, which Vitest's default `include` would collect and
  the filters keep out. One run measures every tier the project's Vitest configuration declares, a browser project
  included. A failed assertion prints `<file>: <full name>: failed`, a test file that does not load `<file>: failed`. A
  project with no tracked `*.test.ts` file runs no Vitest and prints `no *.test.ts file`; every file of its product code
  then fails `reach` as absent. A Vitest that exits with a status other than 0 or 1 is `not judged: <dir>: vitest exited
  <N>`, and one that leaves no JSON report is `not judged: <dir>: vitest wrote no JSON report`.
- **`skips`** (TST-7): any test Vitest reports skipped, pending or todo fails, `<file>: <full name>: <status>`.
- **`system tier`**: any statement of a file under a stated system location that a measured test reached fails,
  `<path>: a system-tier file ran in the measured run`. A coverage report that is missing or does not parse is `not
  judged: <dir>: vitest wrote no readable coverage report`, and the project adds nothing to `reach`.
- **`reach`** (TS-8, LANG-5): the product files are the project's tracked files of the set outside the stated locations,
  less test code by name (every `*.test.ts` and `*.spec.ts` file, a `vitest.config.*` or `playwright.config.*` file, and
  every file a word of whose path is `mock`, `mocks`, `test`, `tests`, `testing`, `fixture` or `fixtures`, outside the
  `[tests] product-code` locations), and no `.d.ts` file. A statement with count 0 fails, `<path>:<line>: line not
  reached`, a branch location with count 0 fails, `<path>: branch <line>:<n> not taken`, and a product file absent from
  the report fails, `<path>: absent from the coverage report (not built or not loaded in the measured run)`. A file
  that `istanbul ignore file` drops fails as absent; code under another hint vanishes from the report, so `typescript`'s
  `no-warning-comments` rule is the holder of LANG-5 for TypeScript. A `.svelte` file no test imports is absent from
  Vitest's report; an unimported `.ts` file is at 0.

A browser test run by another runner is the system tier, and a lower-tier test run under another runner surfaces as
unreached code, never as a check that reads a second report.
