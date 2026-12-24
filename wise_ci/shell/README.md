# shell

Runs the org shell standard over every tracked `*.sh` and `*.bash` file: `shellcheck --norc -x` with the optional
checks `require-double-brackets`, `check-extra-masked-returns` and `check-set-e-suppressed`, then `shfmt -d -i 2 -ci -bn`;
and `bats` over every tracked `*.bats` file, which is how a test file is found (a test in a file named otherwise never runs).
Each tool's exit status is the verdict; its output follows a `shell: <tool>` header, unfiltered. The tools are pinned in
[`../_tools/mise.toml`](../_tools/mise.toml). A repository tracking none of the three suffixes has nothing to judge.

Not decided by a tool's exit status, and so not run: a script found by its interpreter line alone, the
standard's own predicates over shfmt's syntax tree, the 100-line, complexity and line-length counts, and `just` recipes and
workflow steps (`actionlint` runs ShellCheck over workflow steps, see [`../workflow_audit`](../workflow_audit/README.md)).

```sh
uv run --locked wise-ci shell
```
