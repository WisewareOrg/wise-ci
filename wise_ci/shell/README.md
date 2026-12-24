# shell

Runs the org shell standard over every tracked `*.sh` and `*.bash` file: `shellcheck --norc -x` with the optional
checks `require-double-brackets`, `check-extra-masked-returns` and `check-set-e-suppressed`, then `shfmt -d -i 2 -ci -bn`;
and `bats` over every tracked `*.bats` file, which is how a test file is found (a test in a file named otherwise never runs).
`ast-grep scan` with [`sgconfig.yml`](sgconfig.yml) runs the rule in [`rules/script-length.yml`](rules/script-length.yml) over the
`*.sh` and `*.bash` files: a script of more than 100 lines, every line counted, fails (SH-3). The line-length search
(LANG-7) is `rg -nHP '^(?!.{0,120}$)(?!.{0,120}[^ \t]+$)'`, which counts code points and reads a line as fine when it
is at most 120 or ends in one item holding no space or tab with at most 120 before it; a match or a search error fails
the step. A UTF-8 decode (LANG-10) runs `iconv -f UTF-8 -t UTF-8` on each file and names a file it rejects.
Each tool's exit status is the verdict; its output follows a `shell: <tool>` header, unfiltered. The tools, `ast-grep` and `rg` included, are pinned in
[`../_tools/mise.toml`](../_tools/mise.toml). A repository tracking none of the three suffixes has nothing to judge.

Not decided by a tool's exit status, and so not run: a script found by its interpreter line alone, the
standard's own predicates over shfmt's syntax tree, complexity (no tool counts shell's branches as the standard does:
lizard reads a `.sh` file with its C-like fallback and counts fewer), the first command of SH-5 and the interpreter line
of SH-11 (each is judged for an executable file or a non-library, which no pathspec selects), and `just` recipes and
workflow steps (`actionlint` runs ShellCheck over workflow steps, see [`../workflow_audit`](../workflow_audit/README.md)).

```sh
uv run --locked wise-ci shell
```
