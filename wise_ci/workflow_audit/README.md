# workflow_audit

Judges every tracked GitHub Actions workflow, `.github/workflows/*.yml` and `*.yaml`, at the working directory. A run
is four parts under a `workflow_audit: <name>` header, in this order: `zizmor`, `actionlint`, `shell declaration`,
`records`; every part runs though an earlier one failed, and a clean part prints nothing. The verdict is not judged if
any part could not judge, else failed if any part failed. A repository tracking no workflow file has nothing to judge
and the check prints nothing. zizmor comes from the project's one pin, run beside the interpreter, never from `PATH`;
actionlint and ShellCheck come from the shipped tools through `_mise`, so ShellCheck's one pin serves
[`shell`](../shell/README.md) and this check.

## The parts

- **`zizmor`**: `zizmor --offline --strict-collection --no-config --persona=pedantic --format=plain` over the files. A
  token in the environment never turns an online audit on, `--strict-collection` makes a file outside zizmor's workflow
  schema end the run instead of being skipped, and `--no-config` means no repository `zizmor.yml` governs. Status 0
  passes, 10 to 14 fail with zizmor's findings printed, and any other status is `not judged: zizmor exited <N>`
  followed by zizmor's own text.
- **`actionlint`** (SH-6): `actionlint -shellcheck=<the shell check's ShellCheck> -config-file /dev/null` over the
  files, with `SHELLCHECK_OPTS` removed from the environment, so ShellCheck runs over each `run:` step at its default
  checks and no repository `.github/actionlint.yaml` ignores a finding. Status 0 passes, 1 fails with actionlint's findings
  printed, and any other status is `not judged: actionlint exited <N>` followed by its text.
- **`shell declaration`** (SH-12): each step with a `run:` runs under exactly `shell: bash`, taken from the step's
  `shell:`, else its job's `defaults.run.shell`, else the workflow's. A step that fails is
  `<path>:<line>: shell <shell> is not bash (SH-12)` or `<path>:<line>: no shell is declared (SH-12)`, at the line the
  step's `run:` text starts on. A file that does not load as a YAML mapping is `not judged: <path>: does not load as a
  YAML mapping`; the other files are still judged.
- **`records`** (COD-3, LANG-11): an inline `# zizmor: ignore[<audit>]` is a record of one finding where it occurs, and
  it needs its reason, ` -- <reason>` after it: `<path>:<line>: # zizmor: ignore has no reason`. A record that
  suppresses nothing fails too: zizmor runs once more with `--no-ignores` over the files holding an ignore, and each
  audit an ignore names must have a finding of that audit on the ignore's line, else `<path>:<line>: <audit> suppresses
  no finding`. A rerun that exits with a status other than 0 and 10 to 14 is `not judged: zizmor exited <N> over the
  rerun without ignores`, and one whose report is not readable is `not judged: zizmor wrote no readable report over the
  rerun without ignores`. Whether a reason is adequate stays with review.
