# typescript

Runs the org TypeScript standard over every tracked `*.ts`, `*.mts`, `*.cts` and `*.svelte` file: `eslint
--max-warnings 0` with [`eslint.config.mjs`](eslint.config.mjs) (the TypeScript parser reads `*.svelte`, `*.svelte.ts` and `*.svelte.js` files, as eslint-plugin-svelte's user guide gives), `prettier --check` with
[`prettier.json`](prettier.json), `tsc` and `svelte-check --fail-on-warnings` per tracked `tsconfig.json` through [`project.sh`](project.sh), each reading a
temporary configuration that extends the repository's and then [`strict.json`](strict.json), the standard's compiler options, so the options reach a Svelte
component's script too; a second `tsc` run adds `declaration` and `isolatedDeclarations` and leaves out the `*.config.ts`,
`*.config.mts` and `*.config.cts` files, the three globs added to the `exclude` that `tsc --showConfig` gives for the
repository's own,
`knip` with [`knip.json`](knip.json) per tracked `package-lock.json`, in that lock's directory (its `ignoreExportsUsedInFile` for `interface` and `type` passes an exported type used in its own file, as TS-1 requires a type an exported declaration names to be exported; it passes any such use, not only one in a signature; an unused type and any function, class or variable no module imports still fail),
`vitest run` with Istanbul
coverage at 100% of lines and branches per directory tracking a `vitest.config.*` or `vite.config.*` (the `vitest` that runs is the first `node_modules/.bin/vitest` found from that directory upwards, never above the repository root; a directory with none is not judged). The run counts every tracked `*.ts`, `*.mts`, `*.cts` and `*.svelte` file under that directory, named to Vitest one by one with its glob characters escaped (a `[job]` folder is matched literally), whether a test imports it and whatever the repository's `coverage.include` and `coverage.exclude` say; a file no test imports counts as 0%. Not counted: test code (`mock`, `mocks`, `test`, `tests`, `testing`, `fixture` or `fixtures` as a word of the path, LANG-17), `*.spec.*` files (TS-8), `*.d.ts` declaration files and `*.config.ts` files, the last two as in TS-1 and TS-11, and any untracked file, and `npm audit` per tracked `package-lock.json`, then a line-length search and a UTF-8 decode over the tracked files (below).
Each tool's exit status is the
verdict. The tools are the exact versions in [`package.json`](package.json) and its lock, installed once per user by
`npm ci`; the repository's own dependencies are installed by `npm ci --ignore-scripts` per tracked `package-lock.json`,
before eslint, svelte-check, knip and vitest, and its `tsconfig.json` supplies the paths and libraries.
knip sees one lock's packages at a time, so an export used only by a package under another lock fails as unused; one
root workspace joins them. A `package.json` with no lock beside it, in no workspace of a tracked lock, is read by no knip
run and passes (#210 "typescript: a package no tracked lock covers passes without being read").
A repository tracking none of the suffixes has nothing to judge, and a file under no `tsconfig.json` is reported not judged.

Not decided by a tool's exit status, and so not run: the exported-declaration rules (TS-5 export lists, the
type-in-signature rule), the TS-11 diagnostics of a `*.config.*` file other than the default export TS-1 excepts, the
`package-lock.json` at each workspace root and the install commands (TS-7), a test file not named `*.test.ts` (Vitest's
own `include` is the repository's), and the toolchain pin.

The line-length (LANG-7) and UTF-8 (LANG-10) steps are the shared ones in [`../_steps.py`](../_steps.py); `rg` is
pinned in [`../_tools/mise.toml`](../_tools/mise.toml).

```sh
uv run --locked wise-ci typescript
```
