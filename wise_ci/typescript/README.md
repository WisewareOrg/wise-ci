# typescript

Runs the org TypeScript and Svelte standard against the repository at the working directory: the `toolchain`, `floor`,
`install`, `format`, `lint`, `types`, `svelte`, `line length`, `utf-8` and `exports` parts, in that order, each under a
`typescript: <name>` header. A tool's own text is printed as it wrote it, its standard error merged into its standard
output, above the line wise-ci prints for it. The verdict is not judged if any part was not judged, else failed if any
part failed. A repository tracking no `*.ts`, `*.mts`, `*.cts` or `*.svelte` file has nothing to judge.

A **project** is the directory of the nearest tracked `package.json` above a file of the set, when that directory holds a
tracked `tsconfig.json`; the search ends at that `package.json`, so a file whose nearest one has no `tsconfig.json` is an
orphan. Every tool runs once per project, from the project's directory. Each shipped tool is the entry file of its
package in the shipped [`package.json`](package.json) and [`package-lock.json`](package-lock.json), installed by `npm ci`
into the check's cache and run under the Node wheel `wise-ci` ships, so the repository's own Node is needed only by
`install`. `typescript` 6.0.3 runs the linter and the Svelte checker, and `@typescript/native` (TypeScript 7.1.2) checks
the types, each by its package path, since both provide a `tsc` bin (TS-9).

## The parts

- **`toolchain`** (LANG-3): Node is named once, at an exact `X.Y.Z`, as `node` or `core:node` in one tracked root mise
  file. Any second pin fails, naming the file: another mise file, a `.nvmrc`, a `.node-version`, a `.tool-versions`, a
  `FROM node:` line or an image named `node`, an `actions/setup-node` step with `node-version` or `node-version-file`, a
  devcontainer `node` feature, a `volta.node` or `volta.extends`, and a `.prototools` naming node. `engines`, `devEngines`
  and `packageManager` constrain and do not select.
- **`floor`** (TS-2): the repository holds exactly one Prettier configuration, a root `.prettierrc.json` equal as JSON
  data to the shipped [`prettier-floor.json`](prettier-floor.json). Any other form fails: `.prettierrc`,
  `.prettierrc.*`, `prettier.config.*` and a `prettier` key of a `package.json`.
- **`install`**: each project's own `npm ci`, from the project's directory, under the caller's environment without
  `GITHUB_TOKEN`, install scripts on. npm's output prints under the header. No `npm` on `PATH`, or `npm ci` failing, is
  not judged and ends the check: no later part prints. `typescript_coverage` installs separately, so a run installs each
  project twice; a check reusing the other's `node_modules` would make its verdict depend on which ran first.
- **`format`** (TS-2): `prettier --check` over the project's files with a configuration written from the floor, the
  plugin named by the absolute path of its entry file, `--no-editorconfig` and an empty `--ignore-path`, so neither an
  `.editorconfig` nor a `.gitignore` or `.prettierignore` changes what is checked. Exit 1 is a finding. Exit 2 fails when
  Prettier names a file of the set it cannot read, `[error] <file>:`, and is otherwise `not judged: <dir>: prettier
  exited <N>`.
- **`lint`** (TS-1, TS-4 to TS-6, COD-3, LANG-5, LANG-6, LANG-11): ESLint with `--no-config-lookup -c` the shipped
  [`eslint.config.mjs`](eslint.config.mjs) and `--max-warnings 0`, so a repository's own ESLint configuration governs
  nothing. The shipped configuration, and the two rules of its own in [`eslint-rules`](eslint-rules), are the rows of the
  standard's table. A file under no project fails, `<path>: not in a TypeScript project`. Exit 1 is a finding, any other
  non-zero exit is `not judged: <dir>: eslint exited <N>`.
- **`types`** (TS-3, TS-11): `tsc --noEmit -p` a temporary `tsconfig.json`, outside the project, that extends the
  project's and sets every option TS-3 names, each member of `strict`, `declaration` and `isolatedDeclarations`. A TS9xxx
  diagnostic in a `*.config.ts`, `*.config.mts` or `*.config.cts` file is discarded. Exit 2 is a finding, any other
  non-zero exit is `not judged: <dir>: tsc exited <N>`.
- **`svelte`** (TS-4): for each project holding a `.svelte` file, `svelte-check --tsconfig` the same temporary file
  `--fail-on-warnings --output machine-verbose`. svelte-check exits 1 for findings and for a broken run alike, so the
  part reads its output: an error or warning line is a finding, printed as svelte-check wrote it, a TS9xxx one in a
  configuration file excepted; no `COMPLETED` line is `not judged: <dir>: svelte-check printed no COMPLETED line`.
- **`line length`** (LANG-7) and **`utf-8`** (LANG-10): over every file of the set, the count `wise-ci` shares.
- **`exports`** (TS-1): knip with `--include exports,nsExports,types,nsTypes` under the shipped [`knip.json`](knip.json),
  which holds only its schema, so knip's framework plugins find each project's entry points from its own
  `package.json` and a repository's own `knip.json` is never read. An export or type in a tracked file that no other
  module uses fails, `<file>:<line>: <name> is exported and no other module uses it`; a finding in an untracked file,
  such as a generated module, is not counted. Exit 0 or 1 with a report that parses is a verdict; any other status is
  `not judged: <dir>: knip exited <N>`, and a report that does not parse is `not judged: <dir>: knip printed a report that
  does not parse`.

The repository's tests are run by [`typescript_coverage`](../typescript_coverage/README.md) and its locks by
[`typescript_audit`](../typescript_audit/README.md).

## CodeQL

`typescript` declares the CodeQL analysis of the `javascript-typescript` leg with `build-mode: none`, over the tracked
`*.ts`, `*.mts`, `*.cts` and `*.svelte` files.
