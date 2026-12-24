# typescript

Runs the org TypeScript standard over every tracked `*.ts`, `*.mts`, `*.cts` and `*.svelte` file: `eslint
--max-warnings 0` with [`eslint.config.mjs`](eslint.config.mjs), `prettier --check` with
[`prettier.json`](prettier.json), `tsc --noEmit` per tracked `tsconfig.json` with the standard's compiler options on
the command line, `svelte-check --fail-on-warnings`, `knip` with [`knip.json`](knip.json) and `npm audit` per tracked
`package-lock.json`. Each tool's exit status is the verdict. The tools are the exact versions in
[`package.json`](package.json) and its lock, installed once per user by `npm ci`; the repository's own
`tsconfig.json` supplies the paths and libraries, and its dependencies must be installed for knip and svelte-check.
A repository tracking none of the suffixes has nothing to judge.

Not decided by a tool's exit status, and so not run: the exported-declaration rules (TS-5 export lists, TS-11
`isolatedDeclarations`, the type-in-signature rule), the tests and their coverage, the line-length count and the
toolchain pin.

```sh
uv run --locked wise-ci typescript
```
