# shell

Runs the org shell standard against the repository at the working directory: twelve parts, in the order `toolchain`,
`floor`, `format`, `lint`, `length`, `set line`, `line length`, `utf-8`, `interpreter`, `guide`, `complexity`, `inline`,
every part every run, each under a `shell: <name>` header. The verdict is not judged if any part was not judged, else
failed if any part failed. The tools, ShellCheck and shfmt, are pinned in this package, so CI and a local run use the
same versions. The check reads text and never runs the repository's code; its tests are run by
[`shell_tests`](../shell_tests/README.md).

The **file set** (`wise_ci/shell/file_set.py`) is each tracked `*.sh`, `*.bash` and `*.bats` file and each tracked file
with no suffix whose shebang names a shell. A file's dialect, `bash` or `sh`, comes from a `# shellcheck shell=`
directive, else its shebang, else its suffix. A `.bats` file is a test file: `length` and `set line` do not apply to it.
A repository tracking no shell file and no recipe or step body has nothing to judge, and prints the one line `shell: no
shell — no tracked shell file and no recipe or step body.`. With a body and no file, `inline` runs alone and every other
part prints that it did not run.

## The parts

- **`toolchain`** (LANG-3): bash is named once, at an exact `X.Y.Z` as `bash` or `conda:bash`, in one tracked root mise
  file; any second pin of bash fails, naming the file.
- **`floor`**: the root `.editorconfig` resolved for each shell file holds the properties shfmt is run with (`indent_style
  = space`, `indent_size = 2`, `switch_case_indent = true`, `binary_next_line = true`) and no `ignore = true`; a missing
  property fails, naming the line to write.
- **`format`**: `shfmt -d -i 2 -ci -bn` over each file named singly, the dialect chosen by `-ln auto`. A diff, and a
  file that does not parse, fail.
- **`lint`**: ShellCheck at its default checks and severity, `--norc -x -P SCRIPTDIR`, with `SHELLCHECK_OPTS` removed. A
  `# shellcheck disable=` must name its codes and carry a reason after a second `#`, `disable=all` fails, and a disable
  that suppresses no finding of a code it names fails.
- **`length`** (SH-3): more than 100 lines fails, `<path>: <N> lines, over 100 (SH-3)`.
- **`set line`** (SH-5): the first command of a bash file is `set -euo pipefail`, of a POSIX `sh` file `set -eu`, read
  through shfmt's syntax tree. A library, a file git records as not executable, is exempt unless a tracked command runs it.
- **`line length`** (LANG-7) and **`utf-8`** (LANG-10): the shared count, and a file whose bytes are not UTF-8 fails.
- **`interpreter`** (SH-2, SH-11): a file's shebang names `bash` or `sh` alone, and an executable bash file's first line is
  exactly `#!/usr/bin/env bash`.
- **`guide`** (SH-1): the Google shell guide's checkable rules over each file's syntax tree: function names, `main` as the
  last function and called as `main "$@"`, no `eval` or `alias`, a header comment, constants in upper case and read-only,
  no statement between functions, and `TODO(<identifier>):`.
- **`complexity`** (LANG-6): a function with more than 15 decisions fails, naming the function and its count.
- **`inline`** (SH-7): the shell in a recipe, a step's `run:` and a Dockerfile `RUN` is a plain command or an `&&` chain of
  them: no variable, pipe, condition, loop or second command on a line, and a recipe with a shebang is a script. A body
  that does not parse is not judged, `not judged: <path>:<line>: does not parse`.

A file shfmt cannot parse is reported by `format` alone, and the parts that read the syntax tree skip it. How a test starts
a script (SH-8's second sentence), SH-10's judgement half and SH-3's "straightforward" stay with review. No shell file is
measured for coverage.
