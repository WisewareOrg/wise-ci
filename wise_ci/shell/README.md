# shell

Runs the org shell standard over every tracked `*.sh` and `*.bash` file: `shellcheck --norc -x` with the optional
checks `require-double-brackets`, `check-extra-masked-returns` and `check-set-e-suppressed`, then `shfmt -d -i 2 -ci -bn`;
and `bats` over every tracked `*.bats` file, which is how a test file is found (a test in a file named otherwise never runs).
[`script-length.sh`](script-length.sh) counts each tracked `*.sh` and `*.bash` file's lines with `grep -c ''`, which
counts an unterminated last line and leading blank lines too: a script of more than 100 lines fails (SH-3). The
shared line-length (LANG-7) and UTF-8 (LANG-10) steps then run over the same files, as defined in
[`../_steps.py`](../_steps.py).
Each tool's exit status is the verdict; its output follows a `shell: <tool>` header, unfiltered. The tools, `rg` included, are
pinned in [`../_tools/mise.toml`](../_tools/mise.toml). A repository tracking none of the three suffixes has nothing to judge.

Not decided by a tool's exit status, and so not run: a script found by its interpreter line alone, the
standard's own predicates over shfmt's syntax tree, complexity (no tool counts shell's branches as the standard does:
lizard reads a `.sh` file with its C-like fallback and counts fewer), the first command of SH-5 and the interpreter line
of SH-11 (each is judged for an executable file or a non-library, which no pathspec selects), and `just` recipes and
workflow steps (`actionlint` runs ShellCheck over workflow steps, see [`../workflow_audit`](../workflow_audit/README.md)).

```sh
uv run --locked wise-ci shell
```
